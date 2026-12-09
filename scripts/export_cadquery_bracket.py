"""Run a local CadQuery bracket builder in its own Python environment."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


def face_region(tag, faces, *, centroid_mm=None, normal=None):
    """Create a VAIPER selector from one or more CadQuery faces."""
    if not faces:
        raise ValueError(f"Select at least one CAD face for {tag}.")
    bounds = [face.BoundingBox() for face in faces]
    if centroid_mm is None:
        centroid_mm = faces[0].Center().toTuple()
    padding_mm = 0.2
    return {
        "tag": tag,
        "entity_type": "face",
        "centroid_mm": centroid_mm,
        "normal": normal,
        "bbox_min_mm": [min(getattr(box, axis + "min") for box in bounds) - padding_mm for axis in "xyz"],
        "bbox_max_mm": [max(getattr(box, axis + "max") for box in bounds) + padding_mm for axis in "xyz"],
    }


def main() -> None:
    source_path, result_path = map(Path, sys.argv[1:])
    request = json.load(sys.stdin)
    model = runpy.run_path(str(source_path))
    result = {"parameters": model["DEFAULT_PARAMETERS"], "screening_family": model["SCREENING_FAMILY"]}
    if "parameters" in request:
        import cadquery as cq

        shape, tagged_regions, dfm_metrics = model["build_bracket"](request["parameters"])
        if isinstance(shape, cq.Workplane):
            solids = shape.solids().vals()
        elif isinstance(shape, cq.Shape):
            solids = shape.Solids()
        else:
            raise ValueError("build_bracket must return a CadQuery Workplane or Shape.")
        if len(solids) != 1 or not solids[0].isValid() or solids[0].Volume() <= 0:
            raise ValueError("The CadQuery bracket must be one valid solid.")
        cq.exporters.export(solids[0], request["step_path"], exportType="STEP")
        result.update(tagged_regions=tagged_regions, dfm_metrics=dfm_metrics)
    result_path.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
