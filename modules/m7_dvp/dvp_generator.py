"""M7: Design Verification Plan (DVP) and RTM v1 generator from SRB-REQ-001 and DFMEA."""

from __future__ import annotations

import json
import math
from pathlib import Path
from pydantic import BaseModel

from schemas.pipeline import DfmeaRow, DvpLoadCase


class DvpPackage(BaseModel):
    document_id: str
    cae_load_cases: list[DvpLoadCase]
    physical_tests: list[DvpLoadCase]
    rtm_links: dict[str, list[str]]  # req_id -> list of dvp_ids


def generate_dvp_from_spec(
    spec_path: Path = Path("inputs/srb_req_001.json"),
    dfmea_rows: list[DfmeaRow] | None = None,
    out_dir: Path | None = None,
) -> DvpPackage:
    """Generate machine-readable CAE load cases, physical test plans, and RTM v1 links."""
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    f_belt_comp = round(13000.0 / math.sqrt(2.0), 2)

    cae_cases = [
        DvpLoadCase(
            dvp_id="DVP-04-WORK",
            load_case_id="PER_WORK",
            name="Working load linear static (SRB-PER-001)",
            verification_type="CAE",
            analysis_type="linear_static",
            req_ids=["SRB-PER-001"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(0.0, 0.0, -250.0),
            acceptance_criterion="Max von Mises < 355 MPa (no yield); residual set <= 0.1 mm",
        ),
        DvpLoadCase(
            dvp_id="DVP-04-MISUSE",
            load_case_id="PER_MISUSE",
            name="Misuse load linear static (SRB-PER-004)",
            verification_type="CAE",
            analysis_type="linear_static",
            req_ids=["SRB-PER-004"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(-300.0, 0.0, -750.0),
            moment_vector_Nm=(0.0, 150.0, 0.0),
            acceptance_criterion="Residual set <= 1.0 mm at track-mounting face",
        ),
        DvpLoadCase(
            dvp_id="DVP-04-STIFF-Z",
            load_case_id="PER_STIFF_Z",
            name="Vertical stiffness check (SRB-PER-005)",
            verification_type="CAE",
            analysis_type="linear_static",
            req_ids=["SRB-PER-005"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(0.0, 0.0, 1000.0),
            acceptance_criterion="Vertical stiffness Fz / dz >= 5.0 kN/mm",
        ),
        DvpLoadCase(
            dvp_id="DVP-04-STIFF-X",
            load_case_id="PER_STIFF_X",
            name="Fore-aft stiffness check (SRB-PER-005)",
            verification_type="CAE",
            analysis_type="linear_static",
            req_ids=["SRB-PER-005"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(1000.0, 0.0, 0.0),
            acceptance_criterion="Fore-aft stiffness Fx / dx >= 2.0 kN/mm",
        ),
        DvpLoadCase(
            dvp_id="DVP-05-LC1",
            load_case_id="LC1",
            name="Frontal seat pulse 20 g (IS 15546)",
            verification_type="CAE",
            analysis_type="nonlinear_static",
            req_ids=["SRB-REG-001", "SRB-SAF-001", "SRB-SAF-002", "SRB-SAF-008", "SRB-SAF-009"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(736.0, 0.0, 1104.0),
            acceptance_criterion="No fracture; permanent track-face displacement <= 5.0 mm",
        ),
        DvpLoadCase(
            dvp_id="DVP-05-LC2",
            load_case_id="LC2",
            name="Rear seat pulse 20 g (IS 15546)",
            verification_type="CAE",
            analysis_type="nonlinear_static",
            req_ids=["SRB-REG-001", "SRB-SAF-001", "SRB-SAF-002", "SRB-SAF-008"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(-736.0, 0.0, -1104.0),
            acceptance_criterion="No fracture; no anchorage separation",
        ),
        DvpLoadCase(
            dvp_id="DVP-05-LC4",
            load_case_id="LC4",
            name="Belt anchorage rear inboard foot ~13 kN (IS 15139 Amd. 2)",
            verification_type="CAE",
            analysis_type="nonlinear_static",
            req_ids=["SRB-REG-002", "SRB-SAF-002", "SRB-SAF-003", "SRB-SAF-005", "SRB-SAF-007"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(f_belt_comp, 0.0, f_belt_comp),
            acceptance_criterion="No fracture; bracket yields before joint fails; capacity >= 1.2x load",
        ),
        DvpLoadCase(
            dvp_id="DVP-05-LC7",
            load_case_id="LC7",
            name="RFQ 30 g dynamic envelope (1.5x LC1 proxy)",
            verification_type="CAE",
            analysis_type="nonlinear_static",
            req_ids=["SRB-SAF-002", "SRB-SAF-006"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(1104.0, 0.0, 1656.0),
            acceptance_criterion="Zero structural fracture",
        ),
        DvpLoadCase(
            dvp_id="DVP-06-MODAL",
            load_case_id="PER_MODAL",
            name="Seat-on-brackets modal analysis (SRB-PER-006)",
            verification_type="CAE",
            analysis_type="modal",
            req_ids=["SRB-PER-006"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            acceptance_criterion="First lateral and fore-aft modes >= 20.0 Hz",
        ),
    ]

    physical_tests = [
        DvpLoadCase(
            dvp_id="DVP-09-WELDNUT",
            load_case_id="PHYS_WELDNUT",
            name="Weld-nut push-out and torque-out destructive test",
            verification_type="PHYSICAL_TEST",
            analysis_type="rig_test",
            req_ids=["SRB-INT-004", "SRB-INT-005", "SRB-MFG-006"],
            fixture_tags=["track_face_datum_A"],
            load_target_tag="track_mount_hole",
            acceptance_criterion="Bolt breaks before nut strips; all projections fused",
            sample_size=5,
            instrumentation=["UTM push-out fixture", "Digital torque wrench"],
        ),
        DvpLoadCase(
            dvp_id="DVP-10-CMM",
            load_case_id="PHYS_DIM",
            name="First-article dimensional inspection (CMM / 3D scan)",
            verification_type="PHYSICAL_TEST",
            analysis_type="rig_test",
            req_ids=["SRB-INT-008", "SRB-INT-009", "SRB-INT-010", "SRB-INT-011", "SRB-QUA-009"],
            fixture_tags=["track_face_datum_A", "locating_hole_B", "locating_slot_C"],
            load_target_tag="floor_mount_hole",
            acceptance_criterion="Datum A flatness <= 0.3 mm; holes pos dia 0.5 mm; coplanarity <= 1.0 mm",
            sample_size=5,
            instrumentation=["CMM or structured-light 3D scanner"],
        ),
        DvpLoadCase(
            dvp_id="DVP-11-UTM-RIG",
            load_case_id="PHYS_STATIC_RIG",
            name="Static working-load, stiffness, and belt-proxy UTM rig test (M18 correlation)",
            verification_type="PHYSICAL_TEST",
            analysis_type="rig_test",
            req_ids=["SRB-PER-001", "SRB-PER-004", "SRB-PER-005", "SRB-SAF-002"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            force_vector_N=(f_belt_comp, 0.0, f_belt_comp),
            acceptance_criterion="Residual set <= limits; load-displacement correlated to M8/M9 CAE",
            sample_size=3,
            instrumentation=["UTM load cell", "LVDT / DIC", "Strain gauges at bend hot spots"],
        ),
        DvpLoadCase(
            dvp_id="DVP-12-FATIGUE",
            load_case_id="PHYS_FATIGUE",
            name="100,000-cycle fatigue rig test + NDT crack check",
            verification_type="PHYSICAL_TEST",
            analysis_type="rig_test",
            req_ids=["SRB-PER-002", "SRB-PER-003"],
            fixture_tags=["floor_mount_hole", "floor_pad_bottom"],
            load_target_tag="track_mount_hole",
            acceptance_criterion="No >= 0.5 mm crack (dye penetrant/MPI); >= 80% torque retained",
            sample_size=3,
            instrumentation=["Servo-hydraulic actuator", "Dye penetrant / MPI", "Torque audit"],
        ),
    ]

    # Incorporate any DFMEA-driven extra detection items not already mapped
    if dfmea_rows:
        existing_ids = {c.dvp_id for c in cae_cases + physical_tests}
        for row in dfmea_rows:
            if row.linked_dvp_id and row.linked_dvp_id not in existing_ids:
                physical_tests.append(
                    DvpLoadCase(
                        dvp_id=row.linked_dvp_id,
                        load_case_id=f"DFMEA_{row.item_id}",
                        name=f"DFMEA detection: {row.detection_control}",
                        verification_type="PHYSICAL_TEST",
                        analysis_type="rig_test",
                        req_ids=row.function_and_req_ids,
                        fixture_tags=["floor_mount_hole"],
                        load_target_tag="track_mount_hole",
                        acceptance_criterion=f"Mitigates: {row.failure_mode}",
                        sample_size=3,
                    )
                )
                existing_ids.add(row.linked_dvp_id)

    rtm_links: dict[str, list[str]] = {}
    for case in cae_cases + physical_tests:
        for req_id in case.req_ids:
            rtm_links.setdefault(req_id, [])
            if case.dvp_id not in rtm_links[req_id]:
                rtm_links[req_id].append(case.dvp_id)

    pkg = DvpPackage(
        document_id=spec["document_id"],
        cae_load_cases=cae_cases,
        physical_tests=physical_tests,
        rtm_links=dict(sorted(rtm_links.items())),
    )

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "dvp_package.json").write_text(pkg.model_dump_json(indent=2), encoding="utf-8")
        export_strictdoc_rtm(pkg, out_dir / "rtm_v1.sdoc")

    return pkg


def export_strictdoc_rtm(pkg: DvpPackage, out_path: Path) -> Path:
    """Export DVP and requirement links in StrictDoc (.sdoc) format for RTM v1 traceability."""
    lines = [
        "[DOCUMENT]",
        f"TITLE: {pkg.document_id} - Design Verification Plan & RTM v1",
        "",
        "[SECTION]",
        "TITLE: Verification Activities & Requirement Links",
        "",
    ]
    for case in pkg.cae_load_cases + pkg.physical_tests:
        lines.extend([
            "[REQUIREMENT]",
            f"UID: {case.dvp_id}",
            f"TITLE: {case.name}",
            "STATEMENT: >>>",
            f"Type: {case.verification_type} ({case.analysis_type}) | Covers: {', '.join(case.req_ids)}",
            f"Acceptance: {case.acceptance_criterion}",
            "<<<",
            "",
        ])
    lines.append("[/SECTION]")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path

