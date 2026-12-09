"""M5: Concept screening (coarse FEA / proxy, DFM, should-cost, weighted decision matrix)."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path

from modules.llm_client import query_ollama
from modules.m4_concepts.cadquery_reference import CAE_TAGS
from modules.m4_concepts.dfm_check import DfmCheckResult
from modules.m8_cae_prep.deck_builder import build_calculix_deck
from modules.m8_cae_prep.mesher import mesh_step_for_calculix
from schemas.pipeline import (
    ConceptArtifact,
    ConceptScore,
    DvpLoadCase,
    ScreeningResult,
)


def estimate_piece_cost_inr(
    artifact: ConceptArtifact,
    monthly_volume: int = 80000,
    amort_years: int = 3,
    nesting_util: float = 0.70,
    hsla_inr_per_kg: float = 85.0,
) -> dict[str, float]:
    """Should-cost breakdown (INR/foot) for progressive die + weld nut + e-coat (SRB-CST-002)."""
    net_kg = artifact.mass_g / 1000.0
    gross_kg = net_kg / nesting_util
    scrap_credit = (gross_kg - net_kg) * 28.0
    material_cost = gross_kg * hsla_inr_per_kg - scrap_credit

    # Progressive die complexity by template
    tpl = artifact.screening_family or artifact.parameters.template_name
    die_capex_inr = {
        "hat_with_rib": 2200000.0,
        "u_channel": 2000000.0,
        "gusseted_L": 1700000.0,
        "flanged_L": 1400000.0,
    }.get(tpl, 1800000.0)
    total_amort_parts = monthly_volume * 12 * amort_years
    tooling_amort = die_capex_inr / total_amort_parts

    stamping_conversion = 4.5
    weld_nut_and_welding = 6.2  # M10x1.25 class 10-rated weld nut + projection weld cycle
    ecoat = 4.8                 # Cathodic e-coat >= 15 um (A20)
    overhead_and_margin = 3.0

    total = material_cost + tooling_amort + stamping_conversion + weld_nut_and_welding + ecoat + overhead_and_margin
    return {
        "material_inr": round(material_cost, 2),
        "tooling_amort_inr": round(tooling_amort, 2),
        "conversion_inr": round(stamping_conversion + weld_nut_and_welding + ecoat + overhead_and_margin, 2),
        "total_inr": round(total, 2),
    }


def _analytical_structural_proxy(artifact: ConceptArtifact) -> tuple[float, float, float, str]:
    """Conservative closed-form stiffness/stress/frequency estimate when ccx binary is unavailable."""
    p = artifact.parameters
    family = artifact.screening_family or p.template_name
    t = p.thickness_mm
    h = p.height_mm
    w = p.base_width_mm
    e_mpa = 210000.0

    # Effective load-bearing web count & section modulus proxy
    is_dual_web = family in ("hat_with_rib", "u_channel")
    n_webs = 2.0 if is_dual_web else 1.0
    rib_factor = 1.25 if (family == "hat_with_rib" and p.rib_depth_mm > 0) else 1.0

    # Bending/axial stiffness proxy (kN/mm) at track face
    if is_dual_web:
        stiff_z_kn_mm = max(2.0, (n_webs * e_mpa * t * w * 0.04 / max(h, 1.0)) / 1000.0 * rib_factor)
        stiff_x_kn_mm = max(1.5, (n_webs * e_mpa * t * (w * 0.25) / max(h, 1.0)) / 1000.0 * rib_factor)
        # Dual webs carry 13 kN largely in membrane tension/shear + local pad bending
        area_eff = n_webs * t * w * 0.45 * rib_factor
        local_moment_nmm = 13000.0 * 6.0 / n_webs
        z_sec = (w * t ** 2) / 6.0
        max_vm_mpa = (13000.0 / max(area_eff, 1.0)) + (local_moment_nmm / max(z_sec, 1.0)) * 0.35
    elif family == "gusseted_L":
        # Two vertical +/-Y side gussets bridge the bend corner, carrying bending in-plane
        gh = max(15.0, p.side_flange_height_mm or h * 0.6)
        i_gusset = 2.0 * (t * gh ** 3) / 12.0
        stiff_z_kn_mm = max(1.5, (3.0 * e_mpa * i_gusset / (22.0 ** 3)) / 1000.0 * 0.25)
        stiff_x_kn_mm = max(1.2, (3.0 * e_mpa * i_gusset / (h ** 3)) / 1000.0 * 0.35)
        z_gusset = 2.0 * (t * gh ** 2) / 6.0
        max_vm_mpa = (13000.0 * 0.707 * 18.0) / max(z_gusset, 1.0)
    else:
        # Single-web L/Z bracket sees severe cantilever bending at the 90-deg bend (22 mm arm)
        l_arm = 22.0
        i_sheet = (w * t ** 3) / 12.0
        stiff_z_kn_mm = max(0.3, (3.0 * e_mpa * i_sheet / (l_arm ** 3)) / 1000.0)
        stiff_x_kn_mm = max(0.3, (3.0 * e_mpa * i_sheet / (h ** 3)) / 1000.0)
        z_sec = (w * t ** 2) / 6.0
        max_vm_mpa = (13000.0 * 0.707 * l_arm) / max(z_sec, 1.0)

    # First seat-on-brackets mode (m_quarter = 3.75 kg = 0.00375 tonne)
    k_governing_n_m = min(stiff_z_kn_mm, stiff_x_kn_mm) * 1e6
    first_mode_hz = (1.0 / (2.0 * math.pi)) * math.sqrt(k_governing_n_m / 3.75)

    return round(max_vm_mpa, 1), round(first_mode_hz, 1), round(stiff_z_kn_mm, 2), "analytical_proxy_no_ccx"


def screen_concepts(
    concepts_with_dfm: list[tuple[ConceptArtifact, DfmCheckResult]],
    out_dir: Path,
    run_coarse_mesher: bool = False,
) -> ScreeningResult:
    """Evaluate concepts across DFM, mass, cost, and coarse structural metrics."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ccx_bin = os.environ.get("CCX_BIN") or shutil.which("ccx")

    scores: list[ConceptScore] = []
    for artifact, dfm in concepts_with_dfm:
        cid = artifact.parameters.concept_id
        cost = estimate_piece_cost_inr(artifact)

        # Optional coarse M8 mesh/deck generation (and live ccx solve if ccx binary exists)
        if run_coarse_mesher or ccx_bin:
            cae_tmp = out_dir / "coarse_cae" / cid
            mesh_inp, sets_inp, mesh_rep = mesh_step_for_calculix(
                concept_id=cid,
                step_path=Path(artifact.step_path),
                tagged_regions=artifact.tagged_regions,
                out_dir=cae_tmp,
                coarse=True,
                required_face_sets=CAE_TAGS if artifact.screening_family else None,
            )
            f_belt = 13000.0 / math.sqrt(2.0)
            dvp_lc4 = DvpLoadCase(
                dvp_id=f"M5-COARSE-{cid}",
                load_case_id="LC4_COARSE",
                name="Coarse LC4 screen",
                verification_type="CAE",
                analysis_type="linear_static",
                req_ids=["SRB-SAF-003"],
                fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
                load_target_tag="track_mount_hole",
                force_vector_N=(f_belt, 0.0, f_belt),
                acceptance_criterion="Screening only",
            )
            deck = build_calculix_deck(
                dvp_case=dvp_lc4,
                concept_id=cid,
                mesh_inp_path=mesh_inp,
                sets_inp_path=sets_inp,
                tagged_regions=artifact.tagged_regions,
                mesh_report=mesh_rep,
                out_inp_path=cae_tmp / f"{cid}_LC4_COARSE.inp",
            )
            if ccx_bin:
                subprocess.run([ccx_bin, Path(deck.inp_path).stem], cwd=cae_tmp, check=False)

        vm_mpa, mode_hz, stiff_z, solver_mode = _analytical_structural_proxy(artifact)

        # Weighted decision matrix (0-100)
        dfm_pts = 100.0 if dfm.passed else 0.0
        mass_pts = max(0.0, min(100.0, (300.0 - artifact.mass_g) / 150.0 * 100.0)) if artifact.mass_g <= 300.0 else 0.0
        cost_pts = max(0.0, min(100.0, (50.0 - cost["total_inr"]) / 25.0 * 100.0)) if cost["total_inr"] <= 50.0 else 0.0
        stress_pts = max(0.0, min(100.0, (480.0 / max(vm_mpa, 1.0)) * 60.0))
        stiff_pts = min(100.0, (stiff_z / 5.0) * 50.0) if stiff_z >= 5.0 else (stiff_z / 5.0) * 25.0
        modal_pts = 100.0 if mode_hz >= 20.0 else (mode_hz / 20.0) * 50.0
        struct_pts = 0.50 * stress_pts + 0.25 * stiff_pts + 0.25 * modal_pts

        struct_pass = (vm_mpa <= 480.0) and (stiff_z >= 5.0) and (mode_hz >= 20.0)
        weighted = round(
            0.20 * dfm_pts + 0.25 * mass_pts + 0.20 * cost_pts + 0.35 * struct_pts,
            2,
        )
        if not dfm.passed or not struct_pass:
            weighted = round(weighted * 0.4, 2)  # Hard penalty for DFM or structural gate failure

        rationale = (
            f"Template={artifact.parameters.template_name}, mass={artifact.mass_g:.1f}g (<=300g), "
            f"est_cost=INR {cost['total_inr']:.2f} (<=50), DFM={'PASS' if dfm.passed else 'FAIL'}, "
            f"Kz~{stiff_z} kN/mm, f1~{mode_hz} Hz, peak_VM~{vm_mpa} MPa [{solver_mode}]."
        )
        if artifact.screening_family:
            rationale += f" Cost and structural estimates use the {artifact.screening_family} proxy."
        scores.append(
            ConceptScore(
                concept_id=cid,
                mass_g=artifact.mass_g,
                estimated_cost_inr=cost["total_inr"],
                dfm_pass=dfm.passed,
                dfm_violations=dfm.violations,
                coarse_max_von_mises_MPa=vm_mpa,
                coarse_first_mode_Hz=mode_hz,
                coarse_vertical_stiffness_kN_mm=stiff_z,
                weighted_score=weighted,
                ai_rationale=rationale,
            )
        )

    ranked = sorted(scores, key=lambda s: s.weighted_score, reverse=True)
    rec_id = ranked[0].concept_id if ranked else ""
    summary_lines = [f"{s.concept_id}: score={s.weighted_score}, mass={s.mass_g}g, cost=INR {s.estimated_cost_inr}, DFM={s.dfm_pass}, VM={s.coarse_max_von_mises_MPa} MPa" for s in ranked]
    llm_text, used_llm = query_ollama(
        "Summarize the engineering trade-offs in 2 sentences and explain why the top concept wins:\n"
        + "\n".join(summary_lines),
        timeout_s=5.0,
    )
    sel_rationale = llm_text if (used_llm and llm_text) else (
        f"Recommended {rec_id} as the highest weighted score after applying the screening penalties."
    )
    result = ScreeningResult(
        scores=ranked,
        recommended_concept_id=rec_id,
        selected_concept_id=rec_id,
        selection_rationale=sel_rationale,
    )
    (out_dir / "screening_result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result

