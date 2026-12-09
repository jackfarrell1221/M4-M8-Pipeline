"""Orchestrator running the full M4 -> M5 -> M6 -> M7 -> M8 pipeline with Engineer Gates and AI audit log."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from modules.m4_concepts.cadquery_reference import CAE_TAGS, reference_parameters
from modules.m4_concepts.templates import default_rear_inboard_concepts, generate_concept
from modules.m4_concepts.topo_opt import run_topology_load_path
from modules.m5_screening.screener import screen_concepts
from modules.m6_dfmea.dfmea_generator import generate_dfmea
from modules.m7_dvp.dvp_generator import generate_dvp_from_spec
from modules.m8_cae_prep.deck_builder import build_calculix_deck
from modules.m8_cae_prep.mesher import mesh_step_for_calculix
from schemas.pipeline import AiLogEntry, ConceptParameters, GateApproval


def _append_log(log_path: Path, entry: AiLogEntry) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(entry.model_dump_json() + "\n")


def run_m4_to_m8_pipeline(
    run_dir: Path = Path("runs/full_m4_m8_demo"),
    approver: str = "Lead Engineer (Demo Auto-Gate)",
    *,
    concept_parameters: list[ConceptParameters] | None = None,
    cadquery_source: Path | None = None,
    review_stage: Callable[[str], dict | None] | None = None,
) -> None:
    now = lambda: datetime.now(timezone.utc)
    log_path = run_dir / "ai_log.jsonl"
    if log_path.exists():
        log_path.unlink()
    gates: list[GateApproval] = []

    def record_gate(module_id: str, notes: str, passed: bool = True) -> dict:
        review = review_stage(module_id) if review_stage else None
        gates.append(GateApproval(
            module_id=module_id, approved=passed,
            approver=review["engineer"] if review else approver,
            timestamp=now(), notes=(review or {}).get("notes") or notes,
        ))
        return review or {}

    # --- M4: Requirements -> Parametric CAD Concepts + Topology Opt + DFM ---
    if concept_parameters is not None:
        candidates = concept_parameters
    elif cadquery_source is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        candidates = [reference_parameters(cadquery_source, run_dir)]
    else:
        candidates = default_rear_inboard_concepts()
    print(f"=== [M4] Running topology load-path opt & generating {len(candidates)} parametric concepts + DFM ===")
    m4_dir = run_dir / "m4_concepts"
    load_path_png = run_topology_load_path(m4_dir / "load_path.png")
    print(f"  Topology load-path image saved -> {load_path_png}")
    concepts_with_dfm = []
    m4_summary = []
    for params in candidates:
        artifact, dfm = generate_concept(
            params, out_dir=m4_dir, load_path_image_path=str(load_path_png), cadquery_source=cadquery_source,
        )
        concepts_with_dfm.append((artifact, dfm))
        m4_summary.append({"artifact": artifact.model_dump(), "dfm": dfm.model_dump()})
        print(
            f"  {params.concept_id:20s} | mass={artifact.mass_g:5.1f} g | "
            f"bbox={artifact.bbox_mm} | DFM={'PASS' if dfm.passed else 'FAIL'}"
        )
        if dfm.violations:
            print(f"    violations: {dfm.violations}")
    (m4_dir / "m4_summary.json").write_text(json.dumps(m4_summary, indent=2), encoding="utf-8")

    _append_log(
        log_path,
        AiLogEntry(
            module_id="M4",
            step_name="parametric_concept_generation_and_dfm",
            sources_used=["inputs/srb_req_001.json", str(cadquery_source or "modules/m4_concepts/templates.py")],
            inputs_summary=f"{len(candidates)} rear-inboard concepts",
            output_path=str(m4_dir),
            deterministic_checks_passed=any(d.passed for _, d in concepts_with_dfm),
            timestamp=now(),
        ),
    )
    record_gate("M4", f"{len(candidates)} candidate concepts generated")

    # --- M5: Concept Screening & Selection ---
    print("\n=== [M5] Screening concepts (DFM + mass + should-cost + structural proxy) ===")
    m5_dir = run_dir / "m5_screening"
    screening = screen_concepts(concepts_with_dfm, out_dir=m5_dir)
    for sc in screening.scores:
        print(
            f"  {sc.concept_id:20s} | score={sc.weighted_score:5.1f} | "
            f"cost=INR {sc.estimated_cost_inr:5.2f} | VM~{sc.coarse_max_von_mises_MPa:6.1f} MPa | "
            f"Kz~{sc.coarse_vertical_stiffness_kN_mm} kN/mm | f1~{sc.coarse_first_mode_Hz} Hz"
        )
    selected_id = screening.selected_concept_id

    _append_log(
        log_path,
        AiLogEntry(
            module_id="M5",
            step_name="concept_screening_matrix",
            sources_used=["inputs/srb_req_001.json", str(m4_dir)],
            inputs_summary=f"Ranked {len(screening.scores)} concepts",
            output_path=str(m5_dir / "screening_result.json"),
            deterministic_checks_passed=True,
            timestamp=now(),
        ),
    )
    review = record_gate("M5", f"Selected {selected_id}")
    if review.get("selected_concept"):
        selected_id = review["selected_concept"]
        screening.selected_concept_id = selected_id
        (m5_dir / "screening_result.json").write_text(screening.model_dump_json(indent=2), encoding="utf-8")
        if not review.get("notes"):
            gates[-1].notes = f"Selected {selected_id}"
    selected_artifact = next(a for a, _ in concepts_with_dfm if a.parameters.concept_id == selected_id)
    print(f"  -> Selected concept: {selected_id}")

    # --- M6: Design Risk Analysis (DFMEA) ---
    print(f"\n=== [M6] Drafting AIAG-VDA 7-step DFMEA for {selected_id} ===")
    m6_dir = run_dir / "m6_dfmea"
    dfmea_rows = generate_dfmea(selected_artifact, out_dir=m6_dir)
    sc_count = sum(1 for r in dfmea_rows if r.special_characteristic != "None")
    print(f"  Generated {len(dfmea_rows)} DFMEA items ({sc_count} Special Characteristics flagged); CSV/JSON saved.")

    _append_log(
        log_path,
        AiLogEntry(
            module_id="M6",
            step_name="aiag_vda_dfmea_draft",
            sources_used=["inputs/srb_req_001.json", f"{m4_dir}/{selected_id}_metadata.json"],
            inputs_summary=f"Selected concept {selected_id}",
            output_path=str(m6_dir / f"{selected_id}_dfmea.csv"),
            deterministic_checks_passed=True,
            timestamp=now(),
        ),
    )
    record_gate("M6", "DFMEA drafted; S/O/D pending workshop")

    # --- M7: Requirements to Test Cases (DVP & RTM v1) ---
    print("\n=== [M7] Generating DVP & RTM v1 ===")
    m7_dir = run_dir / "m7_dvp"
    dvp_pkg = generate_dvp_from_spec(dfmea_rows=dfmea_rows, out_dir=m7_dir)
    print(
        f"  CAE cases={len(dvp_pkg.cae_load_cases)} | Physical tests={len(dvp_pkg.physical_tests)} | "
        f"Requirements linked={len(dvp_pkg.rtm_links)}"
    )

    _append_log(
        log_path,
        AiLogEntry(
            module_id="M7",
            step_name="dvp_and_rtm_v1_generation",
            sources_used=["inputs/srb_req_001.json", str(m6_dir / f"{selected_id}_dfmea.json")],
            inputs_summary="Merged SRB-REQ-001 load cases + DFMEA detections",
            output_path=str(m7_dir / "dvp_package.json"),
            deterministic_checks_passed=True,
            timestamp=now(),
        ),
    )
    record_gate("M7", "DVP reviewed for M8 CAE preparation")

    # --- M8: CAD to CAE Model (Full DVP Solver Decks) ---
    print(f"\n=== [M8] Meshing {selected_id} & building all {len(dvp_pkg.cae_load_cases)} CalculiX decks ===")
    m8_dir = run_dir / "m8_cae"
    mesh_inp, sets_inp, mesh_rep = mesh_step_for_calculix(
        concept_id=selected_id,
        step_path=Path(selected_artifact.step_path),
        tagged_regions=selected_artifact.tagged_regions,
        out_dir=m8_dir,
        coarse=False,
        required_face_sets=CAE_TAGS if selected_artifact.screening_family else None,
    )
    print(
        f"  Mesh: {mesh_rep.node_count} nodes, {mesh_rep.element_count} C3D10 elems | "
        f"min_J={mesh_rep.min_jacobian}, max_AR={mesh_rep.max_aspect_ratio} | SOP={mesh_rep.sop_compliant}"
    )

    deck_paths: list[str] = []
    for case in dvp_pkg.cae_load_cases:
        out_inp = m8_dir / f"{selected_id}_{case.load_case_id}.inp"
        deck = build_calculix_deck(
            dvp_case=case,
            concept_id=selected_id,
            mesh_inp_path=mesh_inp,
            sets_inp_path=sets_inp,
            tagged_regions=selected_artifact.tagged_regions,
            mesh_report=mesh_rep,
            out_inp_path=out_inp,
        )
        deck_paths.append(deck.inp_path)
    (m8_dir / "mesh_report.json").write_text(mesh_rep.model_dump_json(indent=2), encoding="utf-8")
    print(f"  Generated {len(deck_paths)} CalculiX .inp solver decks in {m8_dir}")

    _append_log(
        log_path,
        AiLogEntry(
            module_id="M8",
            step_name="gmsh_mesh_and_calculix_decks",
            sources_used=["inputs/cae_sop.yaml", str(m7_dir / "dvp_package.json")],
            inputs_summary=f"Meshed {selected_id}, generated {len(deck_paths)} decks",
            output_path=str(m8_dir),
            deterministic_checks_passed=mesh_rep.sop_compliant,
            timestamp=now(),
        ),
    )
    record_gate(
        "M8", "Mesh passed configured SOP checks" if mesh_rep.sop_compliant else "Mesh has SOP deviations",
        passed=mesh_rep.sop_compliant,
    )

    (run_dir / "gate_approvals.json").write_text(
        json.dumps([g.model_dump(mode="json") for g in gates], indent=2),
        encoding="utf-8",
    )
    print(f"\n=== Pipeline M4-M8 complete -> {run_dir} ===")


if __name__ == "__main__":
    run_m4_to_m8_pipeline()

