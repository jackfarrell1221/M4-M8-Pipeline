"""Pydantic data contracts for VAIPER Project 1 modules M4 through M8."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


# --- M4: Requirements to Concepts ---

ScreeningFamily = Literal["flanged_L", "u_channel", "hat_with_rib", "gusseted_L"]


class ConceptParameters(BaseModel):
    """Named parametric dimensions for a sheet-metal seat riser foot."""
    concept_id: str
    template_name: Literal["flanged_L", "u_channel", "hat_with_rib", "gusseted_L", "cadquery_reference"]
    foot_position: Literal["rear_inboard", "rear_outboard", "front_inboard", "front_outboard"] = "rear_inboard"
    thickness_mm: float = Field(ge=2.0, le=3.2)
    height_mm: float = Field(gt=0.0, le=100.0)
    base_length_mm: float = Field(gt=0.0, le=140.0)
    base_width_mm: float = Field(gt=0.0, le=90.0)
    top_flange_length_mm: float = Field(gt=0.0)
    side_flange_height_mm: float = Field(ge=0.0)
    inside_bend_radius_mm: float = Field(gt=0.0)
    rib_depth_mm: float = Field(ge=0.0, default=0.0)
    rib_width_mm: float = Field(ge=0.0, default=0.0)
    floor_hole_dia_mm: float = 11.0
    track_hole_dia_mm: float = 10.5
    locating_hole_dia_mm: float = 8.0


class TaggedRegion(BaseModel):
    """Geometric selector so Gmsh/CalculiX find faces/edges reliably after parameter edits."""
    tag: str
    entity_type: Literal["face", "edge", "point"]
    centroid_mm: tuple[float, float, float]
    normal: tuple[float, float, float] | None = None
    bbox_min_mm: tuple[float, float, float]
    bbox_max_mm: tuple[float, float, float]


class ConceptArtifact(BaseModel):
    """Output bundle per concept from M4."""
    parameters: ConceptParameters
    step_path: str
    script_path: str
    mass_g: float
    bbox_mm: tuple[float, float, float]
    tagged_regions: list[TaggedRegion]
    load_path_image_path: str | None = None
    screening_family: ScreeningFamily | None = None


# --- M5: Concept Screening & Selection ---

class ConceptScore(BaseModel):
    """Coarse FEA + DFM + cost metrics for one concept."""
    concept_id: str
    mass_g: float
    estimated_cost_inr: float
    dfm_pass: bool
    dfm_violations: list[str] = Field(default_factory=list)
    coarse_max_von_mises_MPa: float
    coarse_first_mode_Hz: float
    coarse_vertical_stiffness_kN_mm: float
    weighted_score: float
    ai_rationale: str


class ScreeningResult(BaseModel):
    """M5 output: comparison matrix and engineer-selected concept."""
    scores: list[ConceptScore]
    recommended_concept_id: str
    selected_concept_id: str | None = None
    selection_rationale: str = ""


# --- M6: Design Risk Analysis (DFMEA) ---

class DfmeaRow(BaseModel):
    """AIAG-VDA 7-step DFMEA item linked to prevention rules and detection tests."""
    item_id: str
    function_and_req_ids: list[str]
    failure_mode: str
    failure_effect: str
    severity: int | None = Field(default=None, ge=1, le=10)
    failure_cause: str
    prevention_control: str
    occurrence: int | None = Field(default=None, ge=1, le=10)
    detection_control: str
    detection: int | None = Field(default=None, ge=1, le=10)
    action_priority: Literal["H", "M", "L", "PENDING_REVIEW"] = "PENDING_REVIEW"
    special_characteristic: Literal["Safety", "Fit_Function", "None"] = "None"
    linked_dvp_id: str | None = None


# --- M7: Requirements to Test Cases (DVP) ---

class DvpLoadCase(BaseModel):
    """Machine-readable CAE load case or physical test procedure linked to RTM."""
    dvp_id: str
    load_case_id: str
    name: str
    verification_type: Literal["CAE", "PHYSICAL_TEST"]
    analysis_type: Literal["linear_static", "nonlinear_static", "modal", "fatigue_post", "rig_test"]
    req_ids: list[str]
    fixture_tags: list[str]
    load_target_tag: str
    force_vector_N: tuple[float, float, float] = (0.0, 0.0, 0.0)
    moment_vector_Nm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    acceptance_criterion: str
    sample_size: int = 0
    instrumentation: list[str] = Field(default_factory=list)


# --- M8: CAD to CAE Model ---

class MeshQualityReport(BaseModel):
    """Mesh diagnostics and SOP compliance output from M8."""
    concept_id: str
    mesh_file: str
    element_type: str
    node_count: int
    element_count: int
    min_jacobian: float
    max_aspect_ratio: float
    sop_compliant: bool
    sop_deviations: list[str] = Field(default_factory=list)
    ai_deviation_explanation: str = ""


class SolverDeckArtifact(BaseModel):
    """Generated CalculiX input deck for a single DVP load case."""
    dvp_id: str
    concept_id: str
    inp_path: str
    mesh_report: MeshQualityReport


# --- Shared Gate & AI Audit Backbone ---

class GateApproval(BaseModel):
    """Human-in-the-loop sign-off record at each module gate."""
    module_id: Literal["M4", "M5", "M6", "M7", "M8"]
    approved: bool
    approver: str
    timestamp: datetime
    notes: str = ""


class AiLogEntry(BaseModel):
    """Traceable AI action log for M19 dossier and M20 change impact."""
    module_id: str
    step_name: str
    sources_used: list[str]
    inputs_summary: str
    output_path: str
    deterministic_checks_passed: bool
    timestamp: datetime
