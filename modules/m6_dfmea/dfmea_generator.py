"""M6: AIAG-VDA 7-step DFMEA generator grounded in SRB-REQ-001 and selected concept."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Literal

from schemas.pipeline import ConceptArtifact, DfmeaRow


def calculate_action_priority(
    severity: int | None,
    occurrence: int | None,
    detection: int | None,
) -> Literal["H", "M", "L", "PENDING_REVIEW"]:
    """Compute AIAG-VDA Action Priority (H/M/L) when S/O/D ratings are provided."""
    if severity is None or occurrence is None or detection is None:
        return "PENDING_REVIEW"
    if severity >= 9 and (occurrence >= 4 or detection >= 5):
        return "H"
    if severity >= 7 and occurrence >= 6 and detection >= 5:
        return "H"
    if severity >= 5 and (occurrence >= 5 or detection >= 6):
        return "M"
    return "L"


def generate_dfmea(
    concept: ConceptArtifact,
    out_dir: Path | None = None,
) -> list[DfmeaRow]:
    """Generate AIAG-VDA 7-step DFMEA rows linked to SRB-REQ-001 preventions and DVP detections."""
    cid = concept.parameters.concept_id
    t = concept.parameters.thickness_mm

    rows = [
        DfmeaRow(
            item_id="DFMEA-01",
            function_and_req_ids=["SRB-REG-002", "SRB-SAF-002", "SRB-SAF-003", "SRB-SAF-007"],
            failure_mode="Bracket web or floor flange tears/fractures under 13 kN belt-anchorage load (LC4)",
            failure_effect="Loss of rear-inboard seat anchorage during frontal crash (Safety/Statutory)",
            severity=10,
            failure_cause=f"Insufficient cross-section at t={t} mm or hole-to-bend < 2.5t+R stress concentration",
            prevention_control="SRB-MAT-002 (HSLA >= 355 MPa) + SRB-MFG-003 (2.5t+R & 2t edge rules)",
            occurrence=None,  # Left for Engineer cross-functional review
            detection_control="Nonlinear FEA LC4 >= 1.2x capacity + UTM static rig pull test",
            detection=None,
            special_characteristic="Safety",
            linked_dvp_id="DVP-05-LC4",
        ),
        DfmeaRow(
            item_id="DFMEA-02",
            function_and_req_ids=["SRB-SAF-005", "SRB-INT-004", "SRB-INT-005", "SRB-MFG-006"],
            failure_mode="Projection weld nut strips or pushes out before bracket body yields",
            failure_effect="Track separates from bracket under belt load; violates SRB-SAF-005 failure order",
            severity=10,
            failure_cause="Nut grade below class 10.9 bolt or incomplete projection fusion",
            prevention_control="SRB-INT-004 nut proof-load match + SRB-MFG-006 locked weld schedule",
            occurrence=None,
            detection_control="Destructive push-out & torque-out test (5 samples/position) + shift audit",
            detection=None,
            special_characteristic="Safety",
            linked_dvp_id="DVP-09-WELDNUT",
        ),
        DfmeaRow(
            item_id="DFMEA-03",
            function_and_req_ids=["SRB-REG-001", "SRB-SAF-008", "SRB-SAF-009"],
            failure_mode="Excessive twist/permanent set (> 5 mm) of track-mounting face under 20 g LC1",
            failure_effect="Seat-track rails bind or release lock mechanism during frontal impact",
            severity=9,
            failure_cause=f"Insufficient torsional stiffness of {cid} webs under eccentric track load",
            prevention_control=f"Symmetric {concept.parameters.template_name} geometry + stiffening gussets",
            occurrence=None,
            detection_control="Nonlinear FEA LC1/LC2 track-face displacement <= 5 mm + IS 15546 sled test",
            detection=None,
            special_characteristic="Safety",
            linked_dvp_id="DVP-05-LC1",
        ),
        DfmeaRow(
            item_id="DFMEA-04",
            function_and_req_ids=["SRB-PER-005", "SRB-PER-006"],
            failure_mode="Seat-on-brackets first lateral or fore-aft mode < 20 Hz",
            failure_effect="Resonance with 12-17 Hz vehicle wheel-hop causing tactile cabin vibration",
            severity=6,
            failure_cause="Riser stiffness below 5 kN/mm vertical or 2 kN/mm fore-aft",
            prevention_control="Design sizing to SRB-PER-005 stiffness targets",
            occurrence=None,
            detection_control="Modal FEA >= 20 Hz + impact-hammer test on seat assembly",
            detection=None,
            special_characteristic="None",
            linked_dvp_id="DVP-06-MODAL",
        ),
        DfmeaRow(
            item_id="DFMEA-05",
            function_and_req_ids=["SRB-PER-002", "SRB-PER-003"],
            failure_mode="Fatigue crack (> 0.5 mm) or bolt torque loss (> 20%) before 100,000 cycles",
            failure_effect="Progressive structural crack or seat rattle/looseness in service",
            severity=7,
            failure_cause="Sharp bend radius (< 1t), cut-edge burr on tension side, or joint embedment",
            prevention_control="R >= 1t rule + burr orientation control + VDI 2230 torque check (50 Nm)",
            occurrence=None,
            detection_control="100k-cycle fatigue rig + dye-penetrant inspection + residual torque check",
            detection=None,
            special_characteristic="None",
            linked_dvp_id="DVP-12-FATIGUE",
        ),
        DfmeaRow(
            item_id="DFMEA-06",
            function_and_req_ids=["SRB-ENV-005", "SRB-QUA-003"],
            failure_mode="E-coat buildup fouls M10x1.25 weld-nut threads",
            failure_effect="Cross-threading or false torque shutoff on assembly line; reduced clamp load",
            severity=8,
            failure_cause="Unmasked weld nut during cathodic e-coat dip",
            prevention_control="SRB-ENV-005 thread masking or post-coat chase + 100% go-gauge",
            occurrence=None,
            detection_control="Post-coat 3-turn hand-run & thread gauge inspection per lot",
            detection=None,
            special_characteristic="Safety",
            linked_dvp_id="DVP-17-COATING",
        ),
        DfmeaRow(
            item_id="DFMEA-07",
            function_and_req_ids=["SRB-PKG-002", "SRB-PKG-003", "SRB-INT-010", "SRB-INT-011", "SRB-QUA-003"],
            failure_mode="Foot height/angle springback shifts H-point > +-2 mm or coplanarity > 1.0 mm",
            failure_effect="Track preloaded/distorted (adjustment effort > +10%) or ergonomic SgRP miss",
            severity=7,
            failure_cause="HSLA 355 springback variation in forming/bending",
            prevention_control="Springback compensation in die + Datum A/B/C tolerance stack (SRB-INT-009)",
            occurrence=None,
            detection_control="CMM / 3D scan first-article inspection + track slide effort trial",
            detection=None,
            special_characteristic="Fit_Function",
            linked_dvp_id="DVP-10-CMM",
        ),
        DfmeaRow(
            item_id="DFMEA-08",
            function_and_req_ids=["SRB-ASM-003", "SRB-PKG-004", "SRB-PKG-006"],
            failure_mode="Nutrunner socket clashes with web (KOZ-07) or under-seat harness chafes edge (KOZ-05)",
            failure_effect="Cannot torque bolt to 50 Nm in assembly or airbag/buckle wire fault",
            severity=8,
            failure_cause="Bolt center < 16 mm from web or sharp burr near harness corridor",
            prevention_control="Automated KOZ-07 clearance check in dfm_check.py + edge radius >= 0.5 mm",
            occurrence=None,
            detection_control="DMU clearance check + physical buck fit-up trial (DVP-18)",
            detection=None,
            special_characteristic="None",
            linked_dvp_id="DVP-18-FITUP",
        ),
    ]

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{cid}_dfmea.json").write_text(
            json.dumps([r.model_dump() for r in rows], indent=2), encoding="utf-8"
        )
        csv_path = out_dir / f"{cid}_dfmea.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(DfmeaRow.model_fields.keys()))
            writer.writeheader()
            for r in rows:
                d = r.model_dump()
                d["function_and_req_ids"] = "; ".join(d["function_and_req_ids"])
                writer.writerow(d)

    return rows

