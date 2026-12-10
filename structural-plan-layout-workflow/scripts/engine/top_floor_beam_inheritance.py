# -*- coding: utf-8 -*-
from floor_alignment import compute_axis_alignment_translation, translate_point
from floor_naming import build_beam_id
from main_beam_layout import assign_main_beam_section
from cantilever_layout import assign_cantilever_section
from edge_beam_layout import assign_edge_beam_section
from secondary_beam_layout import _build_cross_beams_for_slab, _build_slab_pattern_beams, assign_secondary_beam_section, build_secondary_beams, normalize_slab_beam_config
from slab_topology import build_slab_topology


ROOF_REGION_MIN_AREA = 1000000.0


def _point_in_polygon(point, polygon):
    x = float(point[0])
    y = float(point[1])
    inside = False
    for index, start in enumerate(polygon):
        end = polygon[(index + 1) % len(polygon)]
        x1 = float(start[0])
        y1 = float(start[1])
        x2 = float(end[0])
        y2 = float(end[1])
        cross = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
        if abs(cross) <= 1e-6:
            dot = (x - x1) * (x - x2) + (y - y1) * (y - y2)
            if dot <= 1e-6:
                return True
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1):
            inside = not inside
    return inside


def _segment_inside_polygon(start, end, polygon):
    for ratio in (0.0, 0.25, 0.5, 0.75, 1.0):
        point = [
            float(start[0]) + (float(end[0]) - float(start[0])) * ratio,
            float(start[1]) + (float(end[1]) - float(start[1])) * ratio,
        ]
        if not _point_in_polygon(point, polygon):
            return False
    return True


def _beam_key(beam):
    start = (round(float(beam["start"][0]), 1), round(float(beam["start"][1]), 1))
    end = (round(float(beam["end"][0]), 1), round(float(beam["end"][1]), 1))
    return tuple(sorted((start, end)))


def _translate_beam_to_target(beam, transform):
    payload = dict(beam)
    payload["start"] = translate_point(beam["start"], transform)
    payload["end"] = translate_point(beam["end"], transform)
    payload["centerline"] = [payload["start"], payload["end"]]
    return payload


def _translate_column_to_target(column, transform):
    payload = dict(column)
    payload["center"] = translate_point(column["center"], transform)
    if column.get("actual_center"):
        payload["actual_center"] = translate_point(column["actual_center"], transform)
    if column.get("outline"):
        payload["outline"] = [translate_point(point, transform) for point in column["outline"]]
    return payload


def _polygon_area(polygon):
    area = 0.0
    for index, point in enumerate(polygon):
        next_point = polygon[(index + 1) % len(polygon)]
        area += float(point[0]) * float(next_point[1]) - float(next_point[0]) * float(point[1])
    return abs(area) / 2.0


def _target_regions(layout):
    regions = [region.get("polygon") or [] for region in layout.get("look_line_regions", []) if len(region.get("polygon") or []) >= 3]
    regions = [polygon for polygon in regions if _polygon_area(polygon) >= ROOF_REGION_MIN_AREA]
    if regions:
        return regions
    if len(layout.get("boundary_polygon", []) or []) >= 3:
        return [layout["boundary_polygon"]]
    return []


def _column_key(column):
    return (
        round(float(column["center"][0]), 1),
        round(float(column["center"][1]), 1),
    )


def _column_inside_regions(column, regions):
    point = column.get("center") or column.get("actual_center")
    if not point:
        return False
    return any(_point_in_polygon(point, polygon) for polygon in regions)


def _slab_inside_regions(slab, regions):
    center = slab.get("center") or [0.0, 0.0]
    return any(_point_in_polygon(center, polygon) for polygon in regions)


def _beam_inside_slab(beam, slab):
    polygon = slab.get("polygon") or []
    if len(polygon) < 3:
        return False
    return _segment_inside_polygon(beam["start"], beam["end"], polygon)


def _beam_midpoint_inside_slab(beam, slab):
    polygon = slab.get("polygon") or []
    if len(polygon) < 3:
        return False
    midpoint = [
        (float(beam["start"][0]) + float(beam["end"][0])) / 2.0,
        (float(beam["start"][1]) + float(beam["end"][1])) / 2.0,
    ]
    return _point_in_polygon(midpoint, polygon)


def _renumber_columns(layout):
    for index, column in enumerate(layout.get("columns", []), start=1):
        column["id"] = f"C{index:03d}"


def _beam_section(beam):
    section = beam.get("section")
    if section:
        return section
    beam_type = beam.get("beam_type")
    if beam_type == "cantilever_beam":
        return assign_cantilever_section(beam)
    if beam_type == "edge_beam":
        return assign_edge_beam_section(float(beam.get("span") or 0.0), False)
    if beam_type == "secondary_beam":
        return assign_secondary_beam_section(beam)
    return assign_main_beam_section(beam)


def _beam_code(beam):
    if beam.get("beam_type") == "cantilever_beam":
        return "CB"
    if beam.get("beam_type") == "edge_beam":
        return "EB"
    if beam.get("beam_type") == "secondary_beam":
        return "SB"
    return "MB"


def _regroup_beam_ids(layout):
    floor_prefix = layout.get("floor_prefix", "2F")
    for key, code in (
        ("main_beams", "MB"),
        ("validation_beams", "MB"),
        ("cantilever_beams", "CB"),
        ("edge_beams", "EB"),
        ("secondary_beams", "SB"),
    ):
        for index, beam in enumerate(layout.get(key, []), start=1):
            beam["id"] = build_beam_id(floor_prefix, code, index)


def apply_top_floor_beam_inheritance(layout, lower_layout):
    if not layout or not lower_layout:
        return layout
    regions = _target_regions(layout)
    if not regions:
        return layout

    transform = compute_axis_alignment_translation(layout.get("axes", []), lower_layout.get("axes", []))

    lower_beam_groups = (
        list(lower_layout.get("main_beams", []))
        + list(lower_layout.get("validation_beams", []))
        + list(lower_layout.get("cantilever_beams", []))
        + list(lower_layout.get("edge_beams", []))
        + list(lower_layout.get("secondary_beams", []))
    )
    mapped_lower_beams = [_translate_beam_to_target(beam, transform) for beam in lower_beam_groups]

    updated = dict(layout)
    beam_groups = {
        "main_beams": [],
        "validation_beams": [],
        "cantilever_beams": [],
        "edge_beams": [],
        "secondary_beams": [],
    }

    for key in beam_groups:
        for beam in layout.get(key, []):
            if any(_segment_inside_polygon(beam["start"], beam["end"], polygon) for polygon in regions):
                continue
            beam_groups[key].append(dict(beam))

    seen = set()
    for key in beam_groups:
        for beam in beam_groups[key]:
            seen.add(_beam_key(beam))

    for beam in mapped_lower_beams:
        if not any(_segment_inside_polygon(beam["start"], beam["end"], polygon) for polygon in regions):
            continue
        key = _beam_key(beam)
        if key in seen:
            continue
        payload = dict(beam)
        original_source = beam.get("generation_source")
        payload["generation_source"] = "roof_inherited_from_lower"
        payload["section"] = _beam_section(payload)
        target_key = {
            "cantilever_beam": "cantilever_beams",
            "edge_beam": "edge_beams",
            "secondary_beam": "secondary_beams",
        }.get(payload.get("beam_type"), "validation_beams" if original_source == "axis_validation_repair" else "main_beams")
        beam_groups[target_key].append(payload)
        seen.add(key)

    updated.update(beam_groups)
    _regroup_beam_ids(updated)
    updated["beams"] = (
        updated.get("main_beams", [])
        + updated.get("validation_beams", [])
        + updated.get("cantilever_beams", [])
        + updated.get("edge_beams", [])
        + updated.get("secondary_beams", [])
    )
    topology = build_slab_topology(updated["beams"])
    updated["broken_beam_segments"] = topology["segments"]
    updated["slabs"] = topology["slabs"]
    return updated


def apply_top_floor_secondary_beam_projection(
    layout,
    lower_layout,
    slab_beam_config=None,
    opening_regions=None,
    stair_regions=None,
):
    """Roof principle for frame structures:
    1. Review any structural walls below (lower_layout['shear_walls']) and place roof main beams above them.
    2. If there are no walls above the roof level, review lower_layout's wall distribution
       (wall_centerlines + replaced_wall_centerlines) and lower secondary beams so roof beams align above the walls below
       (without adding lower-floor partition weight onto the roof slab).
    3. If there are no reference walls at all (or on clear open roof slabs without walls below),
       apply the configured open-slab pattern among 十字梁 (cross), 单次梁 (one_way), 双次梁 (double), or auto.
    """
    if not layout or not lower_layout:
        return layout
    regions = _target_regions(layout)
    if not regions:
        return layout

    transform = compute_axis_alignment_translation(layout.get("axes", []), lower_layout.get("axes", []))
    updated = dict(layout)

    # 1. Review any structural walls below -> place roof main beams directly above them
    roof_beams_above_sw = []
    lower_sws = list(lower_layout.get("shear_walls") or [])
    existing_main_keys = {_beam_key(b) for b in updated.get("main_beams", []) if "start" in b and "end" in b}
    for lw in lower_sws:
        s = translate_point(lw["start"], transform)
        e = translate_point(lw["end"], transform)
        if not any(_segment_inside_polygon(s, e, poly) for poly in regions):
            continue
        span = round(((e[0] - s[0]) ** 2 + (e[1] - s[1]) ** 2) ** 0.5, 1)
        if span < 500.0:
            continue
        cand = {
            "beam_type": "main_beam_body",
            "generation_source": "roof_beam_above_lower_structural_wall",
            "lower_wall_id": lw.get("id", ""),
            "start": s,
            "end": e,
            "centerline": [s, e],
            "span": span,
        }
        k = _beam_key(cand)
        if k in existing_main_keys:
            continue
        cand["section"] = assign_main_beam_section(cand)
        existing_main_keys.add(k)
        roof_beams_above_sw.append(cand)
    if roof_beams_above_sw:
        updated["main_beams"] = list(updated.get("main_beams", [])) + roof_beams_above_sw

    primary_beams = (
        list(updated.get("main_beams", []))
        + list(updated.get("validation_beams", []))
        + list(updated.get("cantilever_beams", []))
        + list(updated.get("edge_beams", []))
    )
    primary_topology = build_slab_topology(primary_beams)
    target_slabs = [
        slab for slab in primary_topology.get("slabs", [])
        if any(_point_in_polygon(slab.get("center", [0.0, 0.0]), polygon) for polygon in regions)
    ]

    # 2. Collect aligned reference walls below when roof itself has no walls above roof level
    roof_own_walls = list(updated.get("wall_centerlines") or [])
    mapped_lower_walls = []
    if not roof_own_walls:
        raw_lower_walls = list(lower_layout.get("wall_centerlines") or []) + list(
            lower_layout.get("replaced_wall_centerlines") or []
        )
        for lw in raw_lower_walls:
            s = translate_point(lw["start"], transform)
            e = translate_point(lw["end"], transform)
            if not any(_segment_inside_polygon(s, e, poly) for poly in regions):
                continue
            rw = dict(lw)
            rw["start"] = s
            rw["end"] = e
            rw["centerline"] = [s, e]
            rw["from_lower_floor_reference"] = True
            mapped_lower_walls.append(rw)

    mapped_lower_secondary_beams = [
        _translate_beam_to_target(beam, transform) for beam in lower_layout.get("secondary_beams", [])
    ]

    kept_secondary = []
    seen = set()
    for beam in updated.get("secondary_beams", []):
        if any(_segment_inside_polygon(beam["start"], beam["end"], polygon) for polygon in regions):
            continue
        payload = dict(beam)
        kept_secondary.append(payload)
        seen.add(_beam_key(payload))

    # If roof has no walls above and lower floor has reference walls, lay secondary beams directly above lower walls
    wall_ref_beams = []
    if mapped_lower_walls and target_slabs:
        ref_gen = build_secondary_beams(
            slabs=target_slabs,
            wall_centerlines=mapped_lower_walls,
            existing_beams=primary_beams,
            stair_regions=stair_regions or [],
            opening_regions=opening_regions or [],
            floor_prefix=updated.get("floor_prefix", "RF"),
            slab_beam_config=slab_beam_config or {"mode": "auto", "apply_to_roof": True},
        )
        for b in ref_gen:
            if b.get("generation_source") == "wall_centerline":
                b["generation_source"] = "roof_wall_below_reference"
            wall_ref_beams.append(b)

    if wall_ref_beams:
        for b in wall_ref_beams:
            k = _beam_key(b)
            if k not in seen:
                seen.add(k)
                kept_secondary.append(b)
    else:
        for upper_slab in target_slabs:
            lower_slab_beams = [
                beam
                for beam in mapped_lower_secondary_beams
                if _beam_inside_slab(beam, upper_slab) or _beam_midpoint_inside_slab(beam, upper_slab)
            ]
            if lower_slab_beams:
                for beam in lower_slab_beams:
                    if not (_beam_inside_slab(beam, upper_slab) or _beam_midpoint_inside_slab(beam, upper_slab)):
                        continue
                    key = _beam_key(beam)
                    if key in seen:
                        continue
                    payload = dict(beam)
                    payload["generation_source"] = "roof_secondary_projected_from_lower"
                    payload["section"] = _beam_section(payload)
                    kept_secondary.append(payload)
                    seen.add(key)
                continue
            # 3. No reference walls at all on this roof slab -> 十字梁 / 单次梁 / 双次梁 / auto fallback
            cfg = normalize_slab_beam_config(slab_beam_config or {"mode": "auto", "apply_to_roof": True})
            roof_fallback_beams = (
                _build_slab_pattern_beams(
                    upper_slab,
                    slab_beam_config=cfg,
                    existing_beams=primary_beams,
                    stair_regions=stair_regions,
                    opening_regions=opening_regions,
                )
                if (cfg is not None and cfg.get("apply_to_roof", True))
                else _build_cross_beams_for_slab(upper_slab, stair_regions=stair_regions, opening_regions=opening_regions)
            )
            for beam in roof_fallback_beams:
                key = _beam_key(beam)
                if key in seen:
                    continue
                payload = dict(beam)
                payload["generation_source"] = (
                    "roof_cross_beam_fallback"
                    if payload.get("generation_source") == "cross_beam"
                    else f"roof_{payload.get('generation_source', 'slab_beam')}_fallback"
                )
                payload["section"] = _beam_section(payload)
                kept_secondary.append(payload)
                seen.add(key)

    updated["secondary_beams"] = kept_secondary
    _regroup_beam_ids(updated)
    updated["beams"] = primary_beams + updated.get("secondary_beams", [])
    topology = build_slab_topology(updated["beams"])
    updated["broken_beam_segments"] = topology["segments"]
    updated["slabs"] = topology["slabs"]
    updated["roof_target_slabs"] = target_slabs
    updated["roof_reference_walls"] = mapped_lower_walls
    updated["roof_reference_audit"] = {
        "has_walls_above_roof": bool(roof_own_walls),
        "lower_structural_walls_reviewed": len(lower_sws),
        "beams_placed_above_lower_structural_walls": len(roof_beams_above_sw),
        "reference_walls_from_lower": len(mapped_lower_walls),
        "used_open_slab_only_fallback": not bool(roof_own_walls or mapped_lower_walls or mapped_lower_secondary_beams),
    }
    return updated


def apply_top_floor_column_inheritance(layout, lower_layout):
    if not layout or not lower_layout:
        return layout
    regions = _target_regions(layout)
    if not regions:
        return layout

    transform = compute_axis_alignment_translation(layout.get("axes", []), lower_layout.get("axes", []))
    mapped_lower_columns = [_translate_column_to_target(column, transform) for column in lower_layout.get("columns", [])]

    kept_columns = []
    seen = set()
    for column in layout.get("columns", []):
        if _column_inside_regions(column, regions):
            continue
        payload = dict(column)
        kept_columns.append(payload)
        seen.add(_column_key(payload))

    for column in mapped_lower_columns:
        if not _column_inside_regions(column, regions):
            continue
        key = _column_key(column)
        if key in seen:
            continue
        payload = dict(column)
        payload["generation_source"] = "roof_inherited_from_lower"
        kept_columns.append(payload)
        seen.add(key)

    updated = dict(layout)
    kept_columns.sort(key=lambda column: (round(float(column["center"][0]), 3), round(float(column["center"][1]), 3)))
    updated["columns"] = kept_columns
    _renumber_columns(updated)
    return updated
