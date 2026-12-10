# -*- coding: utf-8 -*-
from floor_naming import resolve_floor_prefix
from cad_axes_columns import adapt_columns_to_axes, build_axis_boundary_polygon, detect_regions_from_lines
from cantilever_layout import build_cantilever_beams
from edge_beam_layout import build_edge_beams
from load_assignment import assign_floor_loads
from main_beam_layout import (
    attach_hosting_axes,
    build_axis_validation_repair_beams,
    build_main_beams_from_axes,
    point_in_polygon,
    segments_intersect,
)
from secondary_beam_layout import build_secondary_beams
from slab_closure_review import (
    close_disconnected_frame_loops,
    enforce_frame_axis_parallel_alignment,
    evaluate_frame_slab_area_coverage,
    harmonize_frame_structural_sections,
    run_frame_engineering_audit,
    unify_frame_column_nodes,
)
from slab_topology import build_slab_topology
from top_floor_beam_inheritance import (
    apply_top_floor_column_inheritance,
    apply_top_floor_secondary_beam_projection,
)
from wall_centerline import build_wall_centerlines, extract_wall_geometries


def _polygon_area_simple(poly):
    if len(poly) < 3:
        return 0.0
    area = 0.0
    for idx, p in enumerate(poly):
        q = poly[(idx + 1) % len(poly)]
        area += float(p[0]) * float(q[1]) - float(q[0]) * float(p[1])
    return abs(area) * 0.5


def _overlap_ratio_grid(poly_a, poly_b, steps=7):
    if len(poly_a) < 3 or len(poly_b) < 3:
        return 0.0
    xs = [float(p[0]) for p in poly_a]
    ys = [float(p[1]) for p in poly_a]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    if max_x - min_x <= 1e-6 or max_y - min_y <= 1e-6:
        return 0.0
    in_a = 0
    in_both = 0
    for ix in range(steps):
        fx = (ix + 0.5) / steps
        x = min_x + (max_x - min_x) * fx
        for iy in range(steps):
            fy = (iy + 0.5) / steps
            y = min_y + (max_y - min_y) * fy
            pt = [x, y]
            if point_in_polygon(pt, poly_a):
                in_a += 1
                if point_in_polygon(pt, poly_b):
                    in_both += 1
    return (in_both / in_a) if in_a > 0 else 0.0


def _annotate_frame_slabs(slabs, opening_regions=None, stair_regions=None, is_roof=False):
    annotated = []
    for idx, slab in enumerate(slabs or [], start=1):
        rec = dict(slab)
        poly = rec.get("polygon") or []
        xs = [float(p[0]) for p in poly] if poly else [0.0]
        ys = [float(p[1]) for p in poly] if poly else [0.0]
        dx = max(xs) - min(xs)
        dy = max(ys) - min(ys)
        short_span = float(rec.get("short_span") or min(dx, dy))
        long_span = float(rec.get("long_span") or max(dx, dy))
        area = float(rec.get("area") or _polygon_area_simple(poly))
        if short_span <= 3600.0:
            thk = 120
        elif short_span <= 4200.0:
            thk = 130
        elif short_span <= 4800.0:
            thk = 140
        elif short_span <= 5400.0:
            thk = 150
        elif short_span <= 6000.0:
            thk = 160
        else:
            thk = 180
        is_hole = any(
            _overlap_ratio_grid(poly, reg["polygon"]) >= 0.85
            for reg in (opening_regions or [])
            if len(reg.get("polygon") or []) >= 3
        )
        is_stair = any(
            _overlap_ratio_grid(poly, reg["polygon"]) >= 0.85
            or (
                area <= 22_000_000.0
                and _overlap_ratio_grid(poly, reg["polygon"]) >= 0.30
                and _overlap_ratio_grid(reg["polygon"], poly) >= 0.85
            )
            for reg in (stair_regions or [])
            if len(reg.get("polygon") or []) >= 3
        )
        rec["id"] = rec.get("id") or f"SLAB-{idx:03d}"
        rec["short_span"] = round(short_span, 3)
        rec["long_span"] = round(long_span, 3)
        rec["area"] = round(area, 1)
        rec["thickness"] = int(rec.get("thickness") or thk)
        rec["room_is_hole"] = bool(is_hole)
        rec["is_stair"] = bool(is_stair)
        annotated.append(rec)
    return annotated


def _normalize_doc_name(doc_name):
    text = str(doc_name or "").strip().lower()
    if text.endswith(".dwg"):
        text = text[:-4]
    return text


def _look_line_region_layers(doc_name=None, is_top_floor=False, layer_config=None):
    if layer_config:
        if is_top_floor and layer_config.get("roof_look_lines"):
            return set(layer_config["roof_look_lines"])
        opening_set = set(layer_config.get("opening") or [])
        base_look = set(layer_config.get("look_lines") or []) - opening_set
        return base_look or set(layer_config.get("look_lines") or [])
    if is_top_floor or _normalize_doc_name(doc_name).startswith("7f"):
        return {"建-看线3"}
    return {"建-看线-平剖面", "建-看线1"}


def _point_on_poly_edge(point, polygon, tol=5.0):
    x0, y0 = float(point[0]), float(point[1])
    count = len(polygon)
    for idx in range(count):
        x1, y1 = float(polygon[idx][0]), float(polygon[idx][1])
        x2, y2 = float(polygon[(idx + 1) % count][0]), float(polygon[(idx + 1) % count][1])
        if min(x1, x2) - tol <= x0 <= max(x1, x2) + tol and min(y1, y2) - tol <= y0 <= max(y1, y2) + tol:
            dx, dy = x2 - x1, y2 - y1
            length = (dx * dx + dy * dy) ** 0.5
            if length <= 1e-6:
                if ((x0 - x1) ** 2 + (y0 - y1) ** 2) ** 0.5 <= tol:
                    return True
            elif abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / length <= tol:
                return True
    return False


def _beam_intersects_opening(beam, opening_polygon):
    """True only when the beam enters the strict interior of an opening/stair (perimeter beams are allowed)."""
    start = beam["start"]
    end = beam["end"]
    midpoint = [
        (float(start[0]) + float(end[0])) / 2.0,
        (float(start[1]) + float(end[1])) / 2.0,
    ]
    if (
        _point_on_poly_edge(start, opening_polygon)
        and _point_on_poly_edge(end, opening_polygon)
        and _point_on_poly_edge(midpoint, opening_polygon)
    ):
        return False
    for step in range(1, 9):
        t = step / 9.0
        pt = [
            float(start[0]) + (float(end[0]) - float(start[0])) * t,
            float(start[1]) + (float(end[1]) - float(start[1])) * t,
        ]
        if point_in_polygon(pt, opening_polygon) and not _point_on_poly_edge(pt, opening_polygon):
            return True
    return False


def _filter_columns_for_openings(columns, opening_regions):
    if not opening_regions:
        return list(columns)
    kept = []
    for column in columns:
        center = column.get("actual_center") or column["center"]
        if any(
            point_in_polygon(center, region["polygon"])
            for region in opening_regions
            if len(region.get("polygon") or []) >= 3
        ):
            continue
        kept.append(dict(column))
    return kept


def _filter_beams_for_openings(beams, opening_regions):
    if not opening_regions:
        return list(beams)
    kept = []
    for beam in beams:
        blocked = False
        for region in opening_regions:
            polygon = region.get("polygon") or []
            if len(polygon) < 3:
                continue
            if _beam_intersects_opening(beam, polygon):
                blocked = True
                break
        if not blocked:
            kept.append(dict(beam))
    return kept


def _build_primary_beam_groups(columns, geometry, boundary_polygon, floor_prefix, layer_config=None, is_top_floor=False):
    axes = geometry["axes"]
    opening_regions = geometry.get("opening_regions", [])
    look_line_layers = None
    edge_region_layers = None
    if layer_config:
        opening_set = set(layer_config.get("opening") or [])
        base_look = set(layer_config.get("look_lines") or []) - opening_set
        if is_top_floor and layer_config.get("roof_look_lines"):
            base_look = base_look | set(layer_config["roof_look_lines"])
        look_line_layers = base_look or set(layer_config.get("look_lines") or [])
        edge_region_layers = look_line_layers | opening_set

    main_beams = build_main_beams_from_axes(columns, axes, floor_prefix=floor_prefix)
    validation_beams = build_axis_validation_repair_beams(
        columns,
        axes,
        main_beams,
        look_lines=geometry["look_lines"],
        opening_regions=opening_regions,
        floor_prefix=floor_prefix,
    )
    attached_columns = attach_hosting_axes(columns, axes)
    cantilever_beams = build_cantilever_beams(
        attached_columns,
        main_beams + validation_beams,
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        opening_regions=opening_regions,
        floor_prefix=floor_prefix,
        look_line_layers=look_line_layers,
    )
    edge_beams = build_edge_beams(
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        main_beams=main_beams + validation_beams,
        cantilever_beams=cantilever_beams,
        existing_edge_beams=[],
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=opening_regions,
        floor_prefix=floor_prefix,
        edge_lookline_layers=look_line_layers,
        edge_region_layers=edge_region_layers,
    )
    return main_beams, validation_beams, cantilever_beams, edge_beams


def build_floor_layout(
    geometry,
    floor_prefix=None,
    doc_name=None,
    lower_layout=None,
    is_top_floor=False,
    layer_config=None,
    slab_beam_config=None,
    story_height_mm=3000.0,
    load_config=None,
):
    resolved_floor_prefix = resolve_floor_prefix(floor_prefix=floor_prefix, doc_name=doc_name)
    axes = geometry["axes"]
    opening_regions = geometry.get("opening_regions", [])
    columns = _filter_columns_for_openings(geometry["columns"], opening_regions)
    columns = adapt_columns_to_axes(columns, axes)
    boundary_polygon = build_axis_boundary_polygon(axes, offset=2000.0)
    main_beams, validation_beams, cantilever_beams, edge_beams = _build_primary_beam_groups(
        columns,
        geometry,
        boundary_polygon,
        resolved_floor_prefix,
        layer_config=layer_config,
        is_top_floor=is_top_floor,
    )
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    secondary_beams = build_secondary_beams(
        slabs=None,
        wall_centerlines=wall_centerlines,
        existing_beams=main_beams + validation_beams + cantilever_beams + edge_beams,
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=opening_regions,
        floor_prefix=resolved_floor_prefix,
        slab_beam_config=slab_beam_config,
    )
    main_beams = _filter_beams_for_openings(main_beams, opening_regions)
    validation_beams = _filter_beams_for_openings(validation_beams, opening_regions)
    cantilever_beams = _filter_beams_for_openings(cantilever_beams, opening_regions)
    edge_beams = _filter_beams_for_openings(edge_beams, opening_regions)
    secondary_beams = _filter_beams_for_openings(secondary_beams, geometry.get("stair_regions", []))
    secondary_beams = _filter_beams_for_openings(secondary_beams, opening_regions)
    all_beams = main_beams + validation_beams + cantilever_beams + edge_beams + secondary_beams
    slab_topology = build_slab_topology(all_beams)
    look_line_regions = detect_regions_from_lines(
        geometry.get("look_lines", []),
        target_layers=_look_line_region_layers(
            doc_name or geometry.get("doc_name"),
            is_top_floor=is_top_floor,
            layer_config=layer_config,
        ),
    )
    layout = {
        "floor_prefix": resolved_floor_prefix,
        "axes": axes,
        "columns": columns,
        "boundary_polygon": boundary_polygon,
        "main_beams": main_beams,
        "validation_beams": validation_beams,
        "cantilever_beams": cantilever_beams,
        "edge_beams": edge_beams,
        "walls": walls,
        "wall_centerlines": wall_centerlines,
        "secondary_beams": secondary_beams,
        "beams": all_beams,
        "broken_beam_segments": slab_topology["segments"],
        "slabs": slab_topology["slabs"],
        "look_line_regions": look_line_regions,
    }
    if is_top_floor and lower_layout is not None:
        layout = apply_top_floor_column_inheritance(layout, lower_layout)
        layout["columns"] = _filter_columns_for_openings(layout.get("columns", []), opening_regions)
        main_beams, validation_beams, cantilever_beams, edge_beams = _build_primary_beam_groups(
            layout["columns"],
            geometry,
            boundary_polygon,
            resolved_floor_prefix,
            layer_config=layer_config,
            is_top_floor=True,
        )
        layout["main_beams"] = main_beams
        layout["validation_beams"] = validation_beams
        layout["cantilever_beams"] = cantilever_beams
        layout["edge_beams"] = edge_beams
        layout = apply_top_floor_secondary_beam_projection(
            layout,
            lower_layout,
            slab_beam_config=slab_beam_config,
            opening_regions=opening_regions,
            stair_regions=geometry.get("stair_regions", []),
        )
        layout["main_beams"] = _filter_beams_for_openings(layout.get("main_beams", []), opening_regions)
        layout["validation_beams"] = _filter_beams_for_openings(layout.get("validation_beams", []), opening_regions)
        layout["cantilever_beams"] = _filter_beams_for_openings(layout.get("cantilever_beams", []), opening_regions)
        layout["edge_beams"] = _filter_beams_for_openings(layout.get("edge_beams", []), opening_regions)
        layout["secondary_beams"] = _filter_beams_for_openings(layout.get("secondary_beams", []), opening_regions)
        layout["beams"] = (
            layout.get("main_beams", [])
            + layout.get("validation_beams", [])
            + layout.get("cantilever_beams", [])
            + layout.get("edge_beams", [])
            + layout.get("secondary_beams", [])
        )
        slab_topology = build_slab_topology(layout["beams"])
        layout["broken_beam_segments"] = slab_topology["segments"]
        layout["slabs"] = slab_topology["slabs"]

    # Slab-area coverage confirmation & disconnected-joint loop closure (with escalated recovery pass)
    forbidden_all = list(opening_regions or []) + list(geometry.get("stair_regions", []) or [])
    beam_groups = {
        "main_beams": layout.get("main_beams", []),
        "validation_beams": layout.get("validation_beams", []),
        "cantilever_beams": layout.get("cantilever_beams", []),
        "edge_beams": layout.get("edge_beams", []),
        "secondary_beams": layout.get("secondary_beams", []),
    }
    col_unify = unify_frame_column_nodes(layout.get("columns", []), beam_groups, node_tol=300.0)
    axis_parallel_repairs = enforce_frame_axis_parallel_alignment(
        beam_groups,
        axes,
        columns=layout.get("columns", []),
        forbidden_regions=forbidden_all,
        max_angle_deg=5.0,
    )
    loop_repairs = close_disconnected_frame_loops(
        layout.get("columns", []),
        beam_groups,
        forbidden_regions=forbidden_all,
        axes=axes,
        gap_tol=350.0,
        snap_tol=180.0,
        max_angle_deg=4.0,
    )
    if col_unify["snapped_beam_ends"] > 0 or axis_parallel_repairs["aligned_count"] > 0 or loop_repairs["repairs_count"] > 0:
        layout["beams"] = (
            beam_groups["main_beams"]
            + beam_groups["validation_beams"]
            + beam_groups["cantilever_beams"]
            + beam_groups["edge_beams"]
            + beam_groups["secondary_beams"]
        )
        slab_topology = build_slab_topology(layout["beams"])
        layout["broken_beam_segments"] = slab_topology["segments"]
        layout["slabs"] = slab_topology["slabs"]

    slab_cov = evaluate_frame_slab_area_coverage(layout.get("slabs", []), layout.get("beams", []))
    if (not slab_cov["slab_coverage_passed"]) or slab_cov["remaining_disconnected_joints_count"] > 0:
        rec = close_disconnected_frame_loops(
            layout.get("columns", []),
            beam_groups,
            forbidden_regions=forbidden_all,
            axes=axes,
            gap_tol=600.0,
            snap_tol=300.0,
            max_angle_deg=8.0,
        )
        if rec["repairs_count"] > 0:
            loop_repairs = {
                "repairs_count": loop_repairs["repairs_count"] + rec["repairs_count"],
                "repairs": (loop_repairs["repairs"] + rec["repairs"])[:60],
                "recovery_pass_triggered": True,
            }
            layout["beams"] = (
                beam_groups["main_beams"]
                + beam_groups["validation_beams"]
                + beam_groups["cantilever_beams"]
                + beam_groups["edge_beams"]
                + beam_groups["secondary_beams"]
            )
            slab_topology = build_slab_topology(layout["beams"])
            layout["broken_beam_segments"] = slab_topology["segments"]
            layout["slabs"] = slab_topology["slabs"]
            slab_cov = evaluate_frame_slab_area_coverage(layout.get("slabs", []), layout.get("beams", []))

    layout["column_node_unification"] = col_unify
    layout["axis_parallel_repairs"] = axis_parallel_repairs
    layout["loop_closure_repairs"] = loop_repairs
    layout["slab_area_coverage"] = slab_cov

    # Annotate slabs (ID, thickness, hole/stair flags), harmonize structural sections, and assign gravity loads
    layout["slabs"] = _annotate_frame_slabs(
        layout.get("slabs", []),
        opening_regions=opening_regions,
        stair_regions=geometry.get("stair_regions", []),
        is_roof=bool(is_top_floor),
    )
    sec_harm = harmonize_frame_structural_sections(layout["slabs"], beam_groups, is_roof=bool(is_top_floor))
    load_res = assign_floor_loads(
        slabs=layout["slabs"],
        beams=layout["beams"],
        infill_walls=layout.get("wall_centerlines", []),
        room_texts=geometry.get("room_texts", []),
        columns=layout.get("columns", []),
        story_height_mm=story_height_mm,
        is_roof=bool(is_top_floor),
        load_config=load_config,
    )
    layout["wall_centerlines"] = load_res["active_infill_walls"]
    layout["replaced_wall_centerlines"] = load_res["replaced_infill_walls"]
    layout["partition_loads"] = load_res["partition_loads"]
    layout["load_summary"] = load_res["load_summary"]
    eng_checks = run_frame_engineering_audit(
        slabs=layout["slabs"],
        columns=layout.get("columns", []),
        all_beams=layout["beams"],
        load_summary=load_res["load_summary"],
        is_roof=bool(is_top_floor),
    )
    eng_checks["section_harmonization"] = sec_harm
    layout["engineering_checks"] = eng_checks
    return layout
