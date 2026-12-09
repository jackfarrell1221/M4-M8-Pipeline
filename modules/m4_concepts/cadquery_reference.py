"""Bridge from a local CadQuery script to VAIPER's M4 concept contract."""

from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter

from schemas.pipeline import ConceptParameters, ScreeningFamily, TaggedRegion


ROOT = Path(__file__).resolve().parents[2]
REFERENCE_FILE = "cadquery_bracket.py"
REFERENCE_SOURCE = ROOT / "inputs" / REFERENCE_FILE
CONCEPT_ID = "CQ_rear_mounting_bracket"
DFM_METRICS = {
    "hole_to_edge_mm", "hole_to_bend_mm", "min_flange_flat_mm", "tool_clearance_radial_mm",
}
CAE_TAGS = {"floor_pad_bottom", "floor_mount_hole", "track_face_datum_A", "track_mount_hole"}


def cadquery_python() -> Path:
    executable = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
    return ROOT / ".venv-cadquery" / executable


def _invoke(source: Path, request: dict, folder: Path) -> dict:
    python = cadquery_python()
    if not python.is_file():
        raise ValueError("Install the CadQuery environment using the instructions in the README.")
    result_path = folder.resolve() / f".cadquery-{uuid4().hex}.json"
    try:
        process = subprocess.run(
            [str(python), "-m", "scripts.export_cadquery_bracket", str(source.resolve()), str(result_path)],
            input=json.dumps(request, allow_nan=False),
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if process.returncode:
            error = (process.stderr or process.stdout).strip().splitlines()
            raise ValueError("CadQuery bracket error: " + (error[-1] if error else "builder failed"))
        return json.loads(result_path.read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired as exc:
        raise ValueError("The CadQuery bracket script exceeded the 90-second build limit.") from exc
    finally:
        result_path.unlink(missing_ok=True)


def reference_parameters(source: Path, run_dir: Path) -> ConceptParameters:
    data = _invoke(source, {}, run_dir)
    TypeAdapter(ScreeningFamily).validate_python(data["screening_family"])
    return ConceptParameters.model_validate({
        **data["parameters"], "concept_id": CONCEPT_ID, "template_name": "cadquery_reference",
    })


def export_reference(source: Path, params: ConceptParameters, step_path: Path):
    temporary_step = step_path.parent.resolve() / f".cadquery-{uuid4().hex}.step"
    try:
        data = _invoke(
            source, {"parameters": params.model_dump(), "step_path": str(temporary_step)}, step_path.parent,
        )
        family = TypeAdapter(ScreeningFamily).validate_python(data["screening_family"])
        regions = TypeAdapter(list[TaggedRegion]).validate_python(data["tagged_regions"])
        tags = {region.tag for region in regions}
        if CAE_TAGS - tags or len(regions) != len(tags) or any(region.entity_type != "face" for region in regions):
            raise ValueError("CadQuery must provide each required CAE face tag exactly once.")
        metrics = data["dfm_metrics"]
        if metrics.keys() != DFM_METRICS or any(
            isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            for value in metrics.values()
        ):
            raise ValueError("CadQuery must provide the four finite DFM measurements listed in the README.")
        temporary_step.replace(step_path)
    finally:
        temporary_step.unlink(missing_ok=True)
    return family, regions, metrics
