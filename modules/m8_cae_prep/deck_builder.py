"""CalculiX solver deck (.inp) generator and SOP checker for M8."""

from __future__ import annotations

from pathlib import Path
import yaml

from modules.llm_client import query_ollama
from schemas.pipeline import DvpLoadCase, MeshQualityReport, SolverDeckArtifact, TaggedRegion


def check_sop_compliance(
    mesh_report: MeshQualityReport,
    sop_path: Path = Path("inputs/cae_sop.yaml"),
    available_nsets: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """Verify generated mesh and sets against cae_sop.yaml."""
    sop = yaml.safe_load(sop_path.read_text(encoding="utf-8"))
    deviations: list[str] = []

    expected_elem = sop["mesh"]["calculix_element_type"]
    if mesh_report.element_type != expected_elem:
        deviations.append(f"Element type {mesh_report.element_type} != SOP {expected_elem}")

    min_jac = sop["mesh"]["quality_limits"]["min_jacobian_ratio"]
    if mesh_report.min_jacobian < min_jac:
        deviations.append(f"Min Jacobian {mesh_report.min_jacobian:.3f} < SOP {min_jac:.3f}")

    max_ar = sop["mesh"]["quality_limits"]["max_aspect_ratio"]
    if mesh_report.max_aspect_ratio > max_ar:
        deviations.append(f"Max aspect ratio {mesh_report.max_aspect_ratio:.2f} > SOP {max_ar:.2f}")

    if available_nsets is not None:
        required_sets = {"NSET_FLOOR_MOUNT_HOLE", "NSET_TRACK_MOUNT_HOLE"}
        missing = sorted(required_sets - available_nsets)
        if missing:
            deviations.append(f"Missing required connection node sets: {missing}")

    return len(deviations) == 0, deviations


def explain_sop_deviations(mesh_report: MeshQualityReport) -> str:
    """Use local LLM (or deterministic fallback) to explain any CAE SOP deviations."""
    if mesh_report.sop_compliant:
        return "All mesh quality and node-set checks comply with cae_sop.yaml."
    prompt = (
        "Explain these CalculiX/Gmsh SOP deviations concisely and suggest one fix per item:\n"
        + "\n".join(mesh_report.sop_deviations)
    )
    llm_text, used_llm = query_ollama(prompt, timeout_s=5.0)
    if used_llm and llm_text:
        return llm_text
    return "SOP deviations detected: " + "; ".join(mesh_report.sop_deviations) + ". Refine local mesh size or check TaggedRegion bounding boxes."


def build_calculix_deck(
    dvp_case: DvpLoadCase,
    concept_id: str,
    mesh_inp_path: Path,
    sets_inp_path: Path,
    tagged_regions: list[TaggedRegion],
    mesh_report: MeshQualityReport,
    out_inp_path: Path,
    sop_path: Path = Path("inputs/cae_sop.yaml"),
) -> SolverDeckArtifact:
    """Generate a complete CalculiX .inp solver deck for one DVP load case."""
    sop = yaml.safe_load(sop_path.read_text(encoding="utf-8"))
    mat = sop["material_model"]
    region_map = {r.tag: r for r in tagged_regions}

    floor_ref_id = 900001
    track_ref_id = 900002
    floor_rot_id = 900003
    track_rot_id = 900004

    floor_pt = region_map.get("floor_mount_hole")
    track_pt = region_map.get("track_mount_hole")
    fx, fy, fz = dvp_case.force_vector_N

    lines: list[str] = [
        f"** VAIPER M8 CalculiX Deck | Concept: {concept_id} | DVP: {dvp_case.dvp_id} ({dvp_case.load_case_id})",
        f"** Analysis type: {dvp_case.analysis_type} | Reqs: {', '.join(dvp_case.req_ids)}",
        f"*INCLUDE, INPUT={mesh_inp_path.name}",
        f"*INCLUDE, INPUT={sets_inp_path.name}",
        "**",
        "** Reference and rotational nodes for bolt/fixture rigid-body couplings",
        "*NODE, NSET=NREF_NODES",
    ]
    if floor_pt:
        cx, cy, cz = floor_pt.centroid_mm
        lines.append(f"{floor_ref_id}, {cx:.4f}, {cy:.4f}, {cz:.4f}")
    else:
        lines.append(f"{floor_ref_id}, 0.0, 0.0, 0.0")

    if track_pt:
        cx, cy, cz = track_pt.centroid_mm
        if dvp_case.analysis_type == "modal":
            # Elevate lumped seat CG node (A5: 300 mm above floor-foot interface)
            cz = 300.0
        lines.append(f"{track_ref_id}, {cx:.4f}, {cy:.4f}, {cz:.4f}")
    else:
        lines.append(f"{track_ref_id}, 0.0, 0.0, 55.0")

    lines.append(f"{floor_rot_id}, 0.0, 0.0, 0.0")
    lines.append(f"{track_rot_id}, 0.0, 0.0, 0.0")

    lines.extend([
        "**",
        "** Floor bolt rigid-body coupling & track coupling (REF NODE + ROT NODE)",
        f"*RIGID BODY, NSET=NSET_FLOOR_MOUNT_HOLE, REF NODE={floor_ref_id}, ROT NODE={floor_rot_id}",
        f"*RIGID BODY, NSET=NSET_TRACK_MOUNT_HOLE, REF NODE={track_ref_id}, ROT NODE={track_rot_id}",
        "**",
        "** Material (SRB-MAT-002 / SRB-MAT-003)",
        "*MATERIAL, NAME=HSLA355",
        "*ELASTIC",
        f"{mat['E_MPa']:.1f}, {mat['nu']:.3f}",
        "*DENSITY",
        f"{mat['density_tonne_mm3']:.4e}",
    ])

    if dvp_case.analysis_type == "nonlinear_static":
        lines.extend([
            "** True stress-strain placeholder until coupon curve (SRB-MAT-003)",
            "*PLASTIC",
            f"{mat['yield_MPa']:.1f}, 0.000",
            "430.0, 0.080",
            "480.0, 0.160",
        ])

    lines.extend([
        "*SOLID SECTION, ELSET=EALL, MATERIAL=HSLA355",
    ])

    if dvp_case.analysis_type == "modal":
        lines.extend([
            "** Lumped 1/4 seat mass (A5: 15 kg / 4 = 3.75 kg = 0.00375 tonne) at track/CG node",
            "*ELEMENT, TYPE=MASS, ELSET=EMASS_SEAT",
            f"990001, {track_ref_id}",
            "*MASS, ELSET=EMASS_SEAT",
            "0.00375",
        ])

    lines.extend([
        "**",
        "** Boundary conditions: fix floor bolt ref+rot DOFs + vertical support on floor pad",
        "*BOUNDARY",
        f"{floor_ref_id}, 1, 3, 0.0",
        f"{floor_rot_id}, 1, 3, 0.0",
        "NSET_FLOOR_PAD_BOTTOM, 3, 3, 0.0",
        "**",
    ])

    if dvp_case.analysis_type == "modal":
        lines.extend([
            "*STEP",
            "*FREQUENCY",
            "10",
            "*NODE FILE",
            "U",
            "*END STEP",
        ])
    elif dvp_case.analysis_type == "nonlinear_static":
        lines.extend([
            "*STEP, NLGEOM, INC=100",
            "*STATIC",
            "0.1, 1.0, 1e-4, 0.2",
            "*CLOAD",
            f"{track_ref_id}, 1, {fx:.2f}",
            f"{track_ref_id}, 2, {fy:.2f}",
            f"{track_ref_id}, 3, {fz:.2f}",
            "*NODE FILE",
            "U",
            "*EL FILE",
            "S, PEEQ",
            "*END STEP",
        ])
    else:
        lines.extend([
            "*STEP",
            "*STATIC",
            "*CLOAD",
            f"{track_ref_id}, 1, {fx:.2f}",
            f"{track_ref_id}, 2, {fy:.2f}",
            f"{track_ref_id}, 3, {fz:.2f}",
            "*NODE FILE",
            "U",
            "*EL FILE",
            "S",
            "*END STEP",
        ])

    out_inp_path.parent.mkdir(parents=True, exist_ok=True)
    out_inp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return SolverDeckArtifact(
        dvp_id=dvp_case.dvp_id,
        concept_id=concept_id,
        inp_path=str(out_inp_path),
        mesh_report=mesh_report,
    )

