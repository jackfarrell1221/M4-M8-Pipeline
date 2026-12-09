"""Parametric build123d sheet-metal bracket templates for M4."""

from __future__ import annotations

import json
import math
from pathlib import Path

from build123d import (
    Align,
    Axis,
    BuildLine,
    BuildPart,
    BuildSketch,
    Cylinder,
    Kind,
    Locations,
    Mode,
    Plane,
    Polyline,
    SlotOverall,
    export_step,
    extrude,
    fillet,
    import_step,
    make_face,
    offset,
)

from modules.m4_concepts.dfm_check import DfmCheckResult, check_concept_dfm
from schemas.pipeline import ConceptArtifact, ConceptParameters, TaggedRegion


STEEL_DENSITY_G_MM3 = 7.85e-3  # SRB-MAT / 7850 kg/m3


def default_rear_inboard_concepts() -> list[ConceptParameters]:
    """Return 3 baseline parametric concepts for the governing rear-inboard foot."""
    return [
        ConceptParameters(
            concept_id="C1_hat_rib_2p5",
            template_name="hat_with_rib",
            foot_position="rear_inboard",
            thickness_mm=2.5,
            height_mm=55.0,
            base_length_mm=136.0,
            base_width_mm=54.0,
            top_flange_length_mm=50.0,
            side_flange_height_mm=0.0,
            inside_bend_radius_mm=3.0,
            rib_depth_mm=4.0,
            rib_width_mm=8.0,
        ),
        ConceptParameters(
            concept_id="C2_hat_heavy_3p0",
            template_name="hat_with_rib",
            foot_position="rear_inboard",
            thickness_mm=3.0,
            height_mm=55.0,
            base_length_mm=136.0,
            base_width_mm=52.0,
            top_flange_length_mm=50.0,
            side_flange_height_mm=0.0,
            inside_bend_radius_mm=3.5,
            rib_depth_mm=4.0,
            rib_width_mm=8.0,
        ),
        ConceptParameters(
            concept_id="C3_flanged_L_2p5",
            template_name="flanged_L",
            foot_position="rear_inboard",
            thickness_mm=2.5,
            height_mm=55.0,
            base_length_mm=84.0,
            base_width_mm=56.0,
            top_flange_length_mm=42.0,
            side_flange_height_mm=18.0,
            inside_bend_radius_mm=3.0,
            rib_depth_mm=0.0,
            rib_width_mm=0.0,
        ),
        ConceptParameters(
            concept_id="C4_u_channel_2p5",
            template_name="u_channel",
            foot_position="rear_inboard",
            thickness_mm=2.5,
            height_mm=55.0,
            base_length_mm=112.0,
            base_width_mm=56.0,
            top_flange_length_mm=48.0,
            side_flange_height_mm=55.0,
            inside_bend_radius_mm=3.0,
            rib_depth_mm=0.0,
            rib_width_mm=0.0,
        ),
        ConceptParameters(
            concept_id="C5_gusseted_L_2p5",
            template_name="gusseted_L",
            foot_position="rear_inboard",
            thickness_mm=2.5,
            height_mm=55.0,
            base_length_mm=84.0,
            base_width_mm=56.0,
            top_flange_length_mm=42.0,
            side_flange_height_mm=34.0,
            inside_bend_radius_mm=3.0,
            rib_depth_mm=0.0,
            rib_width_mm=0.0,
        ),
    ]


def _make_sheet_profile_2d(pts_xz: list[tuple[float, float]], t: float, r_in: float):
    """Create a constant-thickness 2D sheet-metal face from a centerline polyline (call outside BuildPart)."""
    r_cl = r_in + t / 2.0
    cl_wire = Polyline(*pts_xz)
    filleted = cl_wire.fillet_2d(r_cl, cl_wire.vertices()[1:-1])
    band = offset(filleted, amount=t / 2.0, kind=Kind.ARC)
    return make_face(band)


def _build_hat_with_rib(params: ConceptParameters) -> tuple[BuildPart, dict[str, float], list[TaggedRegion]]:
    """Build a hat-section riser foot with floor bolt, track bolt, locating features, and web ribs."""
    t = params.thickness_mm
    h = params.height_mm
    l_base = params.base_length_mm
    w = params.base_width_mm
    l_top = params.top_flange_length_mm
    r_in = params.inside_bend_radius_mm

    # Mild web draft (6 mm) for progressive-die formability (SRB-MFG-004)
    dx_web = 6.0
    x_top = l_top / 2.0
    x_bot = x_top + dx_web
    # Subtract t/2 so arc end-caps of offset(t/2) stay exactly within base_length_mm
    x_end = l_base / 2.0 - t / 2.0

    # Key hole coordinates (verified against DFM & KOZ-07)
    x_floor_bolt = -(x_bot + x_end) / 2.0 - 1.0  # centered on rear floor pad
    x_loc_front = (x_bot + x_end) / 2.0 + 1.0    # front floor pad for Datum B & C
    y_loc_offset = min(12.0, w / 2.0 - 12.0)

    profile_face = _make_sheet_profile_2d(
        [
            (-x_end, t / 2.0),
            (-x_bot, t / 2.0),
            (-x_top, h - t / 2.0),
            (x_top, h - t / 2.0),
            (x_bot, t / 2.0),
            (x_end, t / 2.0),
        ],
        t=t,
        r_in=r_in,
    )

    with BuildPart() as bp:
        # 1. Hat cross-section in XZ, extruded symmetrically in Y
        with BuildSketch(Plane.XZ):
            from build123d import insert
            insert(profile_face)
        extrude(amount=w / 2.0, both=True)

        # 2. Optional web stiffening gussets along +/-Y edges (clean planar overlap, no grazing slivers)
        if params.rib_depth_mm > 0 and params.rib_width_mm > 0:
            from build123d import Box
            gusset_t = min(t, params.rib_width_mm)
            gusset_y = w / 2.0 - gusset_t / 2.0
            gusset_x = (x_top + x_bot) / 2.0
            gusset_z = h * 0.45
            gusset_h = h * 0.55
            gusset_w_x = dx_web + params.rib_depth_mm * 2.0
            for sx in (-1.0, 1.0):
                for sy in (-1.0, 1.0):
                    with Locations((sx * gusset_x, sy * gusset_y, gusset_z)):
                        Box(gusset_w_x, gusset_t, gusset_h)

        # 3. Top track-mounting hole (M10 track bolt)
        with Locations((0.0, 0.0, h)):
            Cylinder(
                radius=params.track_hole_dia_mm / 2.0,
                height=t * 4.0,
                mode=Mode.SUBTRACT,
            )

        # 4. Rear floor bolt clearance hole (Ø11 mm, SRB-INT-007)
        with Locations((x_floor_bolt, 0.0, 0.0)):
            Cylinder(
                radius=params.floor_hole_dia_mm / 2.0,
                height=t * 4.0,
                mode=Mode.SUBTRACT,
            )

        # 5. Front floor 4-way locating hole (Datum B, Ø8 mm) & 2-way slot (Datum C, 8x10 mm)
        with Locations((x_loc_front, -y_loc_offset, 0.0)):
            Cylinder(
                radius=params.locating_hole_dia_mm / 2.0,
                height=t * 4.0,
                mode=Mode.SUBTRACT,
            )
        with Locations((x_loc_front, y_loc_offset, 0.0)):
            with BuildSketch(Plane.XY):
                SlotOverall(10.0, params.locating_hole_dia_mm)
            extrude(amount=t * 2.0, both=True, mode=Mode.SUBTRACT)

    # Geometric DFM metrics
    hole_to_edge = min(
        x_end - abs(x_floor_bolt) - params.floor_hole_dia_mm / 2.0,
        w / 2.0 - y_loc_offset - params.locating_hole_dia_mm / 2.0,
    )
    hole_to_bend = min(
        abs(x_floor_bolt) - x_bot - r_in - params.floor_hole_dia_mm / 2.0,
        x_top - r_in - params.track_hole_dia_mm / 2.0,
    )
    min_flange_flat = x_end - x_bot - r_in
    tool_clearance_radial = min(
        abs(x_floor_bolt) - x_bot,
        x_top,
    )

    dfm_metrics = {
        "hole_to_edge_mm": hole_to_edge,
        "hole_to_bend_mm": hole_to_bend,
        "min_flange_flat_mm": min_flange_flat,
        "tool_clearance_radial_mm": tool_clearance_radial,
    }

    r_fb = params.floor_hole_dia_mm / 2.0 + 0.5
    r_tb = params.track_hole_dia_mm / 2.0 + 0.5
    r_loc = params.locating_hole_dia_mm / 2.0 + 0.5

    regions = [
        TaggedRegion(
            tag="floor_pad_bottom",
            entity_type="face",
            centroid_mm=(0.0, 0.0, 0.0),
            normal=(0.0, 0.0, -1.0),
            bbox_min_mm=(-x_end - 0.5, -w / 2.0 - 0.5, -0.2),
            bbox_max_mm=(x_end + 0.5, w / 2.0 + 0.5, 0.2),
        ),
        TaggedRegion(
            tag="floor_mount_hole",
            entity_type="face",
            centroid_mm=(x_floor_bolt, 0.0, t / 2.0),
            bbox_min_mm=(x_floor_bolt - r_fb, -r_fb, -0.2),
            bbox_max_mm=(x_floor_bolt + r_fb, r_fb, t + 0.2),
        ),
        TaggedRegion(
            tag="track_face_datum_A",
            entity_type="face",
            centroid_mm=(0.0, 0.0, h),
            normal=(0.0, 0.0, 1.0),
            bbox_min_mm=(-x_top + r_in, -w / 2.0 - 0.5, h - 0.2),
            bbox_max_mm=(x_top - r_in, w / 2.0 + 0.5, h + 0.2),
        ),
        TaggedRegion(
            tag="track_mount_hole",
            entity_type="face",
            centroid_mm=(0.0, 0.0, h - t / 2.0),
            bbox_min_mm=(-r_tb, -r_tb, h - t - 0.2),
            bbox_max_mm=(r_tb, r_tb, h + 0.2),
        ),
        TaggedRegion(
            tag="locating_hole_B",
            entity_type="face",
            centroid_mm=(x_loc_front, -y_loc_offset, t / 2.0),
            bbox_min_mm=(x_loc_front - r_loc, -y_loc_offset - r_loc, -0.2),
            bbox_max_mm=(x_loc_front + r_loc, -y_loc_offset + r_loc, t + 0.2),
        ),
        TaggedRegion(
            tag="locating_slot_C",
            entity_type="face",
            centroid_mm=(x_loc_front, y_loc_offset, t / 2.0),
            bbox_min_mm=(x_loc_front - 5.5, y_loc_offset - r_loc, -0.2),
            bbox_max_mm=(x_loc_front + 5.5, y_loc_offset + r_loc, t + 0.2),
        ),
    ]

    return bp, dfm_metrics, regions


def _build_flanged_l(
    params: ConceptParameters,
    add_gussets: bool = False,
) -> tuple[BuildPart, dict[str, float], list[TaggedRegion]]:
    """Build a Z/L-channel riser foot, optionally with +/-Y side stiffening gussets."""
    t = params.thickness_mm
    h = params.height_mm
    l_base = params.base_length_mm
    w = params.base_width_mm
    l_top = params.top_flange_length_mm
    r_in = params.inside_bend_radius_mm
    r_cl = r_in + t / 2.0

    # Z-profile from x_left (top) down web at x=0 to x_right (floor), accounting for t/2 end caps
    x_left = -(l_top - t / 2.0)
    x_web = 0.0
    x_right = (l_base - l_top) - t / 2.0

    x_floor_bolt = 22.0
    x_track_bolt = -22.0

    profile_face = _make_sheet_profile_2d(
        [
            (x_left, h - t / 2.0),
            (x_web, h - t / 2.0),
            (x_web, t / 2.0),
            (x_right, t / 2.0),
        ],
        t=t,
        r_in=r_in,
    )

    with BuildPart() as bp:
        from build123d import Box, insert
        with BuildSketch(Plane.XZ):
            insert(profile_face)
        extrude(amount=w / 2.0, both=True)

        if add_gussets:
            # Dual side stiffening flanges along +/-Y edges (leaving >= 16 mm tool clearance around center)
            gusset_h = max(10.0, min(h - t * 2.0, params.side_flange_height_mm or h * 0.65))
            gusset_len_floor = max(10.0, x_right - 4.0)
            gusset_len_top = max(10.0, abs(x_left) - 4.0)
            for sy in (-1.0, 1.0):
                y_pos = sy * (w / 2.0 - t / 2.0)
                with Locations((gusset_len_floor / 2.0, y_pos, gusset_h / 2.0 + t / 2.0)):
                    Box(gusset_len_floor, t, gusset_h)
                with Locations((-gusset_len_top / 2.0, y_pos, h - gusset_h / 2.0 - t / 2.0)):
                    Box(gusset_len_top, t, gusset_h)

        # Track hole
        with Locations((x_track_bolt, 0.0, h)):
            Cylinder(radius=params.track_hole_dia_mm / 2.0, height=t * 4.0, mode=Mode.SUBTRACT)

        # Floor hole
        with Locations((x_floor_bolt, 0.0, 0.0)):
            Cylinder(radius=params.floor_hole_dia_mm / 2.0, height=t * 4.0, mode=Mode.SUBTRACT)

    tool_rad = min(x_floor_bolt, abs(x_track_bolt))
    if add_gussets:
        tool_rad = min(tool_rad, w / 2.0 - t)

    dfm_metrics = {
        "hole_to_edge_mm": min(x_right - x_floor_bolt - params.floor_hole_dia_mm / 2.0, w / 2.0 - 6.0),
        "hole_to_bend_mm": min(x_floor_bolt - r_in - params.floor_hole_dia_mm / 2.0, abs(x_track_bolt) - r_in - params.track_hole_dia_mm / 2.0),
        "min_flange_flat_mm": min(x_right - r_in, abs(x_left) - r_in),
        "tool_clearance_radial_mm": tool_rad,
    }

    r_fb = params.floor_hole_dia_mm / 2.0 + 0.5
    r_tb = params.track_hole_dia_mm / 2.0 + 0.5

    regions = [
        TaggedRegion(
            tag="floor_pad_bottom",
            entity_type="face",
            centroid_mm=(x_right / 2.0, 0.0, 0.0),
            normal=(0.0, 0.0, -1.0),
            bbox_min_mm=(-t, -w / 2.0 - 0.5, -0.2),
            bbox_max_mm=(x_right + 0.5, w / 2.0 + 0.5, 0.2),
        ),
        TaggedRegion(
            tag="floor_mount_hole",
            entity_type="face",
            centroid_mm=(x_floor_bolt, 0.0, t / 2.0),
            bbox_min_mm=(x_floor_bolt - r_fb, -r_fb, -0.2),
            bbox_max_mm=(x_floor_bolt + r_fb, r_fb, t + 0.2),
        ),
        TaggedRegion(
            tag="track_face_datum_A",
            entity_type="face",
            centroid_mm=(x_left / 2.0, 0.0, h),
            normal=(0.0, 0.0, 1.0),
            bbox_min_mm=(x_left - 0.5, -w / 2.0 - 0.5, h - 0.2),
            bbox_max_mm=(-r_in, w / 2.0 + 0.5, h + 0.2),
        ),
        TaggedRegion(
            tag="track_mount_hole",
            entity_type="face",
            centroid_mm=(x_track_bolt, 0.0, h - t / 2.0),
            bbox_min_mm=(x_track_bolt - r_tb, -r_tb, h - t - 0.2),
            bbox_max_mm=(x_track_bolt + r_tb, r_tb, h + 0.2),
        ),
    ]
    return bp, dfm_metrics, regions


def _build_u_channel(params: ConceptParameters) -> tuple[BuildPart, dict[str, float], list[TaggedRegion]]:
    """Build a U-channel riser foot: wide floor U-base + vertical side walls + top track saddle."""
    t = params.thickness_mm
    h = params.height_mm
    l_base = params.base_length_mm
    w = params.base_width_mm
    l_top = params.top_flange_length_mm
    r_in = params.inside_bend_radius_mm

    # Floor baseplate spans [-l_base/2, +l_base/2] in X and [-w/2, +w/2] in Y
    # Two vertical side webs rise along +/-Y over x in [-l_top/2, +l_top/2], bridged by top track pad
    y_wall = w / 2.0 - t / 2.0
    u_profile = _make_sheet_profile_2d(
        [
            (-y_wall, h - t / 2.0),
            (-y_wall, t / 2.0),
            (y_wall, t / 2.0),
            (y_wall, h - t / 2.0),
        ],
        t=t,
        r_in=r_in,
    )

    x_floor_bolt = -(l_base / 2.0 - 17.0)
    x_loc_front = l_base / 2.0 - 15.0
    y_loc_offset = min(11.0, w / 2.0 - t - 10.0)

    with BuildPart() as bp:
        from build123d import Box, insert
        # 1. Floor baseplate along full base_length_mm
        with Locations((0.0, 0.0, t / 2.0)):
            Box(l_base, w, t)

        # 2. U-channel side walls extruded along top_flange_length_mm in X
        with BuildSketch(Plane.YZ):
            insert(u_profile)
        extrude(amount=l_top / 2.0, both=True)

        # 3. Top track saddle bridging the two U-walls at z=h
        with Locations((0.0, 0.0, h - t / 2.0)):
            Box(l_top, w, t)

        # 4. Track bolt hole
        with Locations((0.0, 0.0, h)):
            Cylinder(radius=params.track_hole_dia_mm / 2.0, height=t * 4.0, mode=Mode.SUBTRACT)

        # 5. Floor bolt clearance hole
        with Locations((x_floor_bolt, 0.0, 0.0)):
            Cylinder(radius=params.floor_hole_dia_mm / 2.0, height=t * 4.0, mode=Mode.SUBTRACT)

        # 6. Locating hole (Datum B) & slot (Datum C)
        with Locations((x_loc_front, -y_loc_offset, 0.0)):
            Cylinder(radius=params.locating_hole_dia_mm / 2.0, height=t * 4.0, mode=Mode.SUBTRACT)
        with Locations((x_loc_front, y_loc_offset, 0.0)):
            with BuildSketch(Plane.XY):
                SlotOverall(10.0, params.locating_hole_dia_mm)
            extrude(amount=t * 2.0, both=True, mode=Mode.SUBTRACT)

    dfm_metrics = {
        "hole_to_edge_mm": min(
            l_base / 2.0 - abs(x_floor_bolt) - params.floor_hole_dia_mm / 2.0,
            l_top / 2.0 - params.track_hole_dia_mm / 2.0,
        ),
        "hole_to_bend_mm": min(
            abs(x_floor_bolt) - l_top / 2.0 - params.floor_hole_dia_mm / 2.0,
            w / 2.0 - t - r_in - params.track_hole_dia_mm / 2.0,
        ),
        "min_flange_flat_mm": min(l_base / 2.0 - l_top / 2.0, l_top),
        "tool_clearance_radial_mm": min(
            abs(x_floor_bolt) - l_top / 2.0 + 6.0,  # open end approach
            w / 2.0 - t,
        ),
    }

    r_fb = params.floor_hole_dia_mm / 2.0 + 0.5
    r_tb = params.track_hole_dia_mm / 2.0 + 0.5
    r_loc = params.locating_hole_dia_mm / 2.0 + 0.5

    regions = [
        TaggedRegion(
            tag="floor_pad_bottom",
            entity_type="face",
            centroid_mm=(0.0, 0.0, 0.0),
            normal=(0.0, 0.0, -1.0),
            bbox_min_mm=(-l_base / 2.0 - 0.5, -w / 2.0 - 0.5, -0.2),
            bbox_max_mm=(l_base / 2.0 + 0.5, w / 2.0 + 0.5, 0.2),
        ),
        TaggedRegion(
            tag="floor_mount_hole",
            entity_type="face",
            centroid_mm=(x_floor_bolt, 0.0, t / 2.0),
            bbox_min_mm=(x_floor_bolt - r_fb, -r_fb, -0.2),
            bbox_max_mm=(x_floor_bolt + r_fb, r_fb, t + 0.2),
        ),
        TaggedRegion(
            tag="track_face_datum_A",
            entity_type="face",
            centroid_mm=(0.0, 0.0, h),
            normal=(0.0, 0.0, 1.0),
            bbox_min_mm=(-l_top / 2.0 - 0.5, -w / 2.0 - 0.5, h - 0.2),
            bbox_max_mm=(l_top / 2.0 + 0.5, w / 2.0 + 0.5, h + 0.2),
        ),
        TaggedRegion(
            tag="track_mount_hole",
            entity_type="face",
            centroid_mm=(0.0, 0.0, h - t / 2.0),
            bbox_min_mm=(-r_tb, -r_tb, h - t - 0.2),
            bbox_max_mm=(r_tb, r_tb, h + 0.2),
        ),
        TaggedRegion(
            tag="locating_hole_B",
            entity_type="face",
            centroid_mm=(x_loc_front, -y_loc_offset, t / 2.0),
            bbox_min_mm=(x_loc_front - r_loc, -y_loc_offset - r_loc, -0.2),
            bbox_max_mm=(x_loc_front + r_loc, -y_loc_offset + r_loc, t + 0.2),
        ),
        TaggedRegion(
            tag="locating_slot_C",
            entity_type="face",
            centroid_mm=(x_loc_front, y_loc_offset, t / 2.0),
            bbox_min_mm=(x_loc_front - 5.5, y_loc_offset - r_loc, -0.2),
            bbox_max_mm=(x_loc_front + 5.5, y_loc_offset + r_loc, t + 0.2),
        ),
    ]
    return bp, dfm_metrics, regions


def generate_concept(
    params: ConceptParameters,
    out_dir: Path,
    spec_path: Path = Path("inputs/srb_req_001.json"),
    load_path_image_path: str | None = None,
    cadquery_source: Path | None = None,
) -> tuple[ConceptArtifact, DfmCheckResult]:
    """Build parametric CAD, export STEP + metadata JSON, and run deterministic DFM check."""
    out_dir.mkdir(parents=True, exist_ok=True)
    step_path = out_dir / f"{params.concept_id}.step"
    screening_family = None
    script_path = Path(__file__)
    if params.template_name == "cadquery_reference":
        from modules.m4_concepts.cadquery_reference import export_reference

        if cadquery_source is None:
            raise ValueError("The CadQuery reference model source is missing.")
        script_path = cadquery_source
        screening_family, regions, dfm_metrics = export_reference(cadquery_source, params, step_path)
        solid = import_step(step_path)
    else:
        if params.template_name == "hat_with_rib":
            bp, dfm_metrics, regions = _build_hat_with_rib(params)
        elif params.template_name == "flanged_L":
            bp, dfm_metrics, regions = _build_flanged_l(params, add_gussets=False)
        elif params.template_name == "gusseted_L":
            bp, dfm_metrics, regions = _build_flanged_l(params, add_gussets=True)
        elif params.template_name == "u_channel":
            bp, dfm_metrics, regions = _build_u_channel(params)
        else:
            raise ValueError(f"Unsupported template: {params.template_name}")
        solid = bp.part
        export_step(solid, str(step_path))

    bb = solid.bounding_box()
    bbox_mm = (
        round(bb.max.X - bb.min.X, 3),
        round(bb.max.Y - bb.min.Y, 3),
        round(bb.max.Z - bb.min.Z, 3),
    )
    mass_g = round(solid.volume * STEEL_DENSITY_G_MM3, 2)

    meta_path = out_dir / f"{params.concept_id}_metadata.json"
    artifact = ConceptArtifact(
        parameters=params,
        step_path=str(step_path),
        script_path=str(script_path),
        mass_g=mass_g,
        bbox_mm=bbox_mm,
        tagged_regions=regions,
        load_path_image_path=load_path_image_path,
        screening_family=screening_family,
    )
    meta_path.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")

    dfm_res = check_concept_dfm(
        params=params,
        mass_g=mass_g,
        bbox_mm=bbox_mm,
        spec_path=spec_path,
        **dfm_metrics,
    )
    return artifact, dfm_res

