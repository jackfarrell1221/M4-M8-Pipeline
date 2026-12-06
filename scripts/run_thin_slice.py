"""End-to-end thin slice: M4 parametric CAD + DFM -> M8 Gmsh C3D10 + CalculiX decks."""

from __future__ import annotations

import math
from pathlib import Path

from modules.m4_concepts.templates import default_rear_inboard_concepts, generate_concept
from modules.m8_cae_prep.deck_builder import build_calculix_deck
from modules.m8_cae_prep.mesher import mesh_step_for_calculix
from schemas.pipeline import DvpLoadCase


def main() -> None:
    run_dir = Path("runs/thin_slice_01")
    cad_dir = run_dir / "m4_cad"
    cae_dir = run_dir / "m8_cae"

    print("=== M4: Generating 3 rear-inboard concepts + DFM checks ===")
    passing_artifacts = []
    for params in default_rear_inboard_concepts():
        artifact, dfm = generate_concept(params, out_dir=cad_dir)
        status = "PASS" if dfm.passed else f"FAIL ({dfm.violations})"
        print(
            f"  [{params.concept_id}] mass={artifact.mass_g:.1f} g | "
            f"bbox={artifact.bbox_mm} mm | DFM={status}"
        )
        if dfm.warnings:
            print(f"    warnings: {dfm.warnings}")
        if dfm.passed:
            passing_artifacts.append(artifact)

    if not passing_artifacts:
        raise RuntimeError("No concepts passed DFM checks!")

    # Pick first passing concept for M8 thin slice
    target = passing_artifacts[0]
    cid = target.parameters.concept_id
    print(f"\n=== M8: Meshing {cid} with Gmsh (C3D10) ===")
    mesh_inp, sets_inp, mesh_report = mesh_step_for_calculix(
        concept_id=cid,
        step_path=Path(target.step_path),
        tagged_regions=target.tagged_regions,
        out_dir=cae_dir,
        coarse=False,  # detailed 2.0 mm SOP mesh
    )
    print(
        f"  nodes={mesh_report.node_count}, elems={mesh_report.element_count}, "
        f"min_jacobian={mesh_report.min_jacobian}, max_AR={mesh_report.max_aspect_ratio}, "
        f"SOP_compliant={mesh_report.sop_compliant}"
    )
    if mesh_report.sop_deviations:
        print(f"  SOP deviations: {mesh_report.sop_deviations}")

    # Build two representative CalculiX decks from SRB-REQ-001:
    # 1) LC4: 13 kN belt anchorage (45 deg forward & upward)
    f_belt = 13000.0 / math.sqrt(2.0)
    dvp_lc4 = DvpLoadCase(
        dvp_id="DVP-05-LC4",
        load_case_id="LC4",
        name="Belt anchorage rear inboard foot (IS 15139 Amd. 2)",
        verification_type="CAE",
        analysis_type="nonlinear_static",
        req_ids=["SRB-REG-002", "SRB-SAF-002", "SRB-SAF-003", "SRB-SAF-005", "SRB-SAF-007"],
        fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
        load_target_tag="track_mount_hole",
        force_vector_N=(f_belt, 0.0, f_belt),
        acceptance_criterion="No fracture; bracket yields before joint fails; capacity >= 1.2x governing load",
    )

    # 2) PER_MODAL: Seat-on-brackets modal (>= 20 Hz, A15)
    dvp_modal = DvpLoadCase(
        dvp_id="DVP-06-MODAL",
        load_case_id="PER_MODAL",
        name="Seat-on-brackets modal analysis (SRB-PER-006)",
        verification_type="CAE",
        analysis_type="modal",
        req_ids=["SRB-PER-006"],
        fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
        load_target_tag="track_mount_hole",
        acceptance_criterion="First lateral and fore-aft modes >= 20 Hz",
    )

    print("\n=== M8: Generating CalculiX .inp solver decks ===")
    for dvp in (dvp_lc4, dvp_modal):
        out_inp = cae_dir / f"{cid}_{dvp.load_case_id}.inp"
        deck = build_calculix_deck(
            dvp_case=dvp,
            concept_id=cid,
            mesh_inp_path=mesh_inp,
            sets_inp_path=sets_inp,
            tagged_regions=target.tagged_regions,
            mesh_report=mesh_report,
            out_inp_path=out_inp,
        )
        print(f"  wrote {deck.inp_path}")


if __name__ == "__main__":
    main()

