# -*- coding: utf-8 -*-
"""Full 6-stage shear-wall structural plan layout pipeline and validator."""

from __future__ import annotations

from collections import Counter
from typing import Any

from floor_naming import resolve_floor_prefix
from floor_propagation import review_lower_walls_for_roof
from geometry_utils import (
    build_axis_boundary_polygon,
    dot,
    estimate_polygon_overlap_ratio,
    line_length,
    midpoint,
    normalize_direction,
    point_in_polygon,
    point_line_distance,
    round_point,
    segment_intersects_polygon_interior,
)
from infill_wall_centerline import build_infill_wall_centerlines
from joint_review import (
    audit_axis_parallel_alignment,
    audit_beam_wall_overlaps,
    audit_column_node_unification,
    close_disconnected_slab_loops,
    enforce_axis_parallel_alignment,
    evaluate_slab_area_coverage,
    harmonize_structural_sections,
    prevent_overlapping_beams_and_walls,
    review_and_merge_close_joints,
    run_engineering_design_audit,
    unify_column_nodes,
)
from load_assignment import assign_floor_loads, validate_floor_loads
from shear_cantilever_edge import build_shear_cantilever_beams, build_shear_edge_beams
from shear_primary_beams import build_link_beams, build_shear_main_beams
from shear_secondary_beams import (
    assign_secondary_beam_section,
    build_shear_secondary_beams,
    normalize_slab_beam_config,
)
from shear_wall_extractor import (
    HABITABLE_ROOM_KEYWORDS,
    SHAFT_ROOM_KEYWORDS,
    adapt_columns_to_axes,
    classify_shear_wall_assemblies,
    detect_core_shaft_openings,
    extract_wall_support_nodes,
    generate_shear_wall_axes,
    retrieve_shear_walls_and_columns,
    snap_wall_ends_to_end_columns,
)
from slab_topology import build_slab_topology


def annotate_shear_slabs(
    slabs: list[dict[str, Any]],
    opening_regions=None,
    stair_regions=None,
    room_texts=None,
    is_roof: bool = False,
    hole_coverage: float = 0.85,
    stair_coverage: float = 0.85,
) -> list[dict[str, Any]]:
    """Assign SLAB-### IDs, residential shear-wall slab thickness, and hole/stair flags."""
    annotated = []
    for idx, slab in enumerate(slabs, start=1):
        rec = dict(slab)
        rec["id"] = f"SLAB-{idx:03d}"
        short_span = float(rec.get("short_span") or 0.0)
        if short_span <= 3600.0:
            thk = 120 if is_roof else 110
        elif short_span <= 4200.0:
            thk = 120
        elif short_span <= 4800.0:
            thk = 130
        elif short_span <= 5400.0:
            thk = 140
        elif short_span <= 6000.0:
            thk = 150
        else:
            thk = 180
        rec["thickness"] = thk

        poly = rec["polygon"]
        is_hole = any(
            estimate_polygon_overlap_ratio(poly, reg["polygon"]) >= hole_coverage
            for reg in (opening_regions or [])
            if len(reg.get("polygon") or []) >= 3
        )
        # Also recognize dedicated small shaft slabs tagged with MEP/elevator shaft room texts (电井/水井/风井/电梯井),
        # while never converting habitable rooms (厨房/餐厅/卧室/电梯厅) that happen to contain a tiny pipe chase.
        if not is_hole and room_texts and float(rec.get("area") or 0.0) <= 6_500_000.0:
            inside_texts = [
                str(rt.get("text") or "")
                for rt in room_texts
                if point_in_polygon(rt["point"], poly, include_boundary=False)
            ]
            has_habitable = any(any(hk in t for hk in HABITABLE_ROOM_KEYWORDS) for t in inside_texts)
            has_shaft = any(any(sk in t for sk in SHAFT_ROOM_KEYWORDS) for t in inside_texts)
            if has_shaft and not has_habitable:
                is_hole = True
        slab_area = float(rec.get("area") or 0.0)
        is_stair = any(
            estimate_polygon_overlap_ratio(poly, reg["polygon"]) >= stair_coverage
            or (
                slab_area <= 22_000_000.0
                and estimate_polygon_overlap_ratio(poly, reg["polygon"]) >= 0.30
                and estimate_polygon_overlap_ratio(reg["polygon"], poly) >= 0.85
            )
            for reg in (stair_regions or [])
            if len(reg.get("polygon") or []) >= 3
        )
        rec["room_is_hole"] = bool(is_hole)
        rec["is_stair"] = bool(is_stair)
        annotated.append(rec)
    return annotated


def _segment_crossing_params(p1, p2, p3, p4):
    """Return (t, u) intersection parameters of segments p1-p2 and p3-p4, or None if parallel."""
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    x3, y3 = float(p3[0]), float(p3[1])
    x4, y4 = float(p4[0]), float(p4[1])
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    return t, u


def _split_beams_at_shear_walls(beams: list[dict[str, Any]], shear_walls: list[dict[str, Any]], min_piece_len: float = 400.0) -> list[dict[str, Any]]:
    """Split any beam whose mid-span (0.05 < t < 0.95) crosses a shear wall's interior (0.02 <= u <= 0.98).

    Keeps exact wall-centerline FE connectivity (watertight slab topology) while eliminating beams that
    shoot straight across a shear wall body.
    """
    if not beams or not shear_walls:
        return list(beams)
    out: list[dict[str, Any]] = []
    for b in beams:
        s, e = round_point(b["start"]), round_point(b["end"])
        L = line_length(s, e)
        if L < min_piece_len:
            out.append(b)
            continue
        split_ts: list[float] = []
        for w in shear_walls:
            res = _segment_crossing_params(s, e, w["start"], w["end"])
            if res is None:
                continue
            t, u = res
            if 0.05 < t < 0.95 and 0.02 <= u <= 0.98:
                split_ts.append(t)
        if not split_ts:
            out.append(b)
            continue
        ts = [0.0] + sorted(split_ts) + [1.0]
        uniq = []
        for t in ts:
            if uniq and abs(t - uniq[-1]) * L <= 25.0:
                continue
            uniq.append(t)
        pieces = []
        for t0, t1 in zip(uniq, uniq[1:]):
            ps = round_point([s[0] + (e[0] - s[0]) * t0, s[1] + (e[1] - s[1]) * t0])
            pe = round_point([s[0] + (e[0] - s[0]) * t1, s[1] + (e[1] - s[1]) * t1])
            pl = round(line_length(ps, pe), 1)
            if pl >= min_piece_len:
                pieces.append((ps, pe, pl))
        for idx, (ps, pe, pl) in enumerate(pieces):
            nb = dict(b)
            nb["start"] = ps
            nb["end"] = pe
            nb["centerline"] = [ps, pe]
            nb["span"] = pl
            if b.get("beam_type") == "secondary_beam":
                nb["section"] = assign_secondary_beam_section(pl)
            if len(pieces) > 1:
                suffix = chr(ord("a") + idx) if idx < 26 else str(idx + 1)
                nb["id"] = f"{b['id']}-{suffix}"
            out.append(nb)
    return out


def validate_shear_layout(
    layout: dict[str, Any],
    geometry: dict[str, Any],
    load_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate shear-wall plan layout: non-empty gate, zero hole/stair/wall interior penetration, wall alignment, sections, loads."""
    axes = layout.get("axes") or []
    shear_walls = layout.get("shear_walls") or []
    columns = layout.get("columns") or []
    slabs = layout.get("slabs") or []
    opening_regions = layout.get("effective_openings") or geometry.get("opening_regions") or []
    stair_regions = geometry.get("stair_regions") or []
    # E6: Check wall_centerline & roof_wall_below_reference secondary beams against active, replaced, and lower-reference walls
    infill_walls = (
        list(layout.get("infill_wall_centerlines") or [])
        + list(layout.get("replaced_infill_wall_centerlines") or [])
        + list(layout.get("roof_reference_walls") or [])
    )
    secondary_beams = layout.get("secondary_beams") or []
    all_beams = layout.get("beams") or []

    def _wall_aligned(beam, walls, tol=15.0):
        for w in walls:
            if point_line_distance(beam["start"], w["start"], w["end"]) <= tol and point_line_distance(
                beam["end"], w["start"], w["end"]
            ) <= tol:
                return True
        return False

    wall_misaligned = [
        b["id"]
        for b in secondary_beams
        if b.get("generation_source") in ("wall_centerline", "roof_wall_below_reference") and not _wall_aligned(b, infill_walls)
    ]
    stair_interior_hits = [
        b["id"]
        for b in all_beams
        if any(
            segment_intersects_polygon_interior(b["start"], b["end"], r["polygon"])
            for r in stair_regions
            if len(r.get("polygon") or []) >= 3
        )
    ]
    opening_interior_hits = [
        b["id"]
        for b in all_beams
        if any(
            segment_intersects_polygon_interior(b["start"], b["end"], r["polygon"])
            for r in opening_regions
            if len(r.get("polygon") or []) >= 3
        )
    ]
    wall_interior_hits = []
    for b in all_beams:
        for w in shear_walls:
            res = _segment_crossing_params(b["start"], b["end"], w["start"], w["end"])
            if res is not None and 0.05 < res[0] < 0.95 and 0.02 <= res[1] <= 0.98:
                wall_interior_hits.append(f"{b['id']}x{w['id']}")
                break
    missing_sections = [b.get("id", "?") for b in all_beams if not (b.get("section") and b["section"].get("label"))]
    source_counter = Counter(b.get("generation_source", "unknown") for b in secondary_beams)
    beam_type_counter = Counter(b.get("beam_type", "unknown") for b in all_beams)

    # Slab coverage & unclosed perimeter diagnostic
    slab_area_m2 = round(sum(float(s.get("area") or 0.0) for s in slabs) / 1e6, 2)
    unclosed_perimeter = []
    for b in all_beams:
        if b.get("beam_type") in ("main_beam_body", "edge_beam", "link_beam"):
            mid = midpoint(b["start"], b["end"])
            # Check if this beam bounds at least one slab
            bounds_slab = False
            for s in slabs:
                poly = s.get("polygon") or []
                for i in range(len(poly)):
                    p1, p2 = poly[i], poly[(i + 1) % len(poly)]
                    if point_line_distance(mid, p1, p2) <= 25.0:
                        d_s = normalize_direction(p1, p2)
                        t0, t1 = sorted([dot(p1, d_s), dot(p2, d_s)])
                        tm = dot(mid, d_s)
                        if t0 - 25.0 <= tm <= t1 + 25.0:
                            bounds_slab = True
                            break
                if bounds_slab:
                    break
            if not bounds_slab:
                unclosed_perimeter.append(b["id"])

    bw_overlaps, bb_overlaps = audit_beam_wall_overlaps(shear_walls, all_beams)
    col_unify_hits = audit_column_node_unification(columns, shear_walls, all_beams)
    axis_parallel_hits = audit_axis_parallel_alignment(shear_walls, all_beams, layout.get("architectural_axes") or axes)
    slab_cov = layout.get("slab_area_coverage") or evaluate_slab_area_coverage(slabs, shear_walls, all_beams)
    loop_rep = layout.get("loop_closure_repairs") or {}
    load_val = validate_floor_loads(slabs, load_config=load_config)
    load_sum = layout.get("load_summary") or {}
    jrev = layout.get("joint_review") or {}

    validation_errors = []
    if len(axes) < 2:
        validation_errors.append(f"Too few axes ({len(axes)} < 2); check axis/shear_wall layer mapping.")
    roof_audit = layout.get("roof_reference_audit") or {}
    if len(shear_walls) + len(columns) < 1 and int(roof_audit.get("lower_shear_walls_reviewed") or 0) < 1:
        validation_errors.append("No vertical supports (shear_walls + columns == 0).")
    if len(all_beams) < 1:
        validation_errors.append("No structural beams generated (beams == 0).")
    if len(slabs) < 1:
        validation_errors.append("No closed slabs formed (slabs == 0).")
    if bw_overlaps:
        validation_errors.append(f"Detected {len(bw_overlaps)} overlapped/too-close beam-wall pair(s).")
    if bb_overlaps:
        validation_errors.append(f"Detected {len(bb_overlaps)} overlapped/too-close beam-beam pair(s).")
    if col_unify_hits:
        validation_errors.append(f"Detected {len(col_unify_hits)} un-unified beam endpoint(s) within 300mm of a column node.")
    if axis_parallel_hits:
        validation_errors.append(
            f"HARD RULE: {len(axis_parallel_hits)} wall/beam element(s) sit between 0.05 and 5.0 deg off building axes: "
            f"{[h['member_id'] for h in axis_parallel_hits[:8]]}"
        )
    validation_errors.extend(slab_cov.get("slab_coverage_errors") or [])
    validation_errors.extend(load_val.get("load_validation_errors") or [])

    return {
        "beam_types": dict(beam_type_counter),
        "secondary_sources": dict(source_counter),
        "slab_area_m2": slab_area_m2,
        "reference_enclosed_area_m2": float(slab_cov.get("reference_enclosed_area_m2", slab_area_m2)),
        "slab_area_coverage_ratio": float(slab_cov.get("slab_area_coverage_ratio", 1.0)),
        "closed_frame_length_ratio": float(slab_cov.get("closed_frame_length_ratio", 1.0)),
        "closed_loop_repairs_count": int(loop_rep.get("repairs_count", 0)),
        "remaining_disconnected_joints_count": int(slab_cov.get("remaining_disconnected_joints_count", 0)),
        "slab_coverage_passed": bool(slab_cov.get("slab_coverage_passed", True)),
        "unclosed_perimeter_beams": len(unclosed_perimeter),
        "wall_aligned_failures": len(wall_misaligned),
        "stair_interior_violations": len(stair_interior_hits),
        "opening_interior_violations": len(opening_interior_hits),
        "wall_interior_violations": len(wall_interior_hits),
        "beam_wall_overlap_violations": len(bw_overlaps),
        "beam_beam_overlap_violations": len(bb_overlaps),
        "column_node_unification_violations": len(col_unify_hits),
        "axis_parallel_violations": len(axis_parallel_hits),
        "merged_joints_count": int(jrev.get("merged_joints_count", 0)),
        "remaining_close_joints_count": int(jrev.get("remaining_close_joints_count", 0)),
        "beams_missing_section": len(missing_sections),
        "slabs_missing_loads": int(load_val["slabs_missing_loads"]),
        "stair_live_mismatches": int(load_val["stair_live_mismatches"]),
        "loaded_slab_area_ratio": float(load_val["loaded_slab_area_ratio"]),
        "partition_walls_replaced_by_beam": int(load_sum.get("partition_walls_replaced_by_beam", 0)),
        "beam_load_count": int(load_sum.get("beam_load_count", 0)),
        "beam_load_total_kn": float(load_sum.get("beam_load_total_kn", 0.0)),
        "loads_passed": bool(load_val["loads_passed"]),
        "engineering_checks": layout.get("engineering_checks") or {},
        "validation_errors": validation_errors,
        "passed": (
            len(validation_errors) == 0
            and len(wall_misaligned) == 0
            and len(stair_interior_hits) == 0
            and len(opening_interior_hits) == 0
            and len(wall_interior_hits) == 0
            and len(bw_overlaps) == 0
            and len(bb_overlaps) == 0
            and len(col_unify_hits) == 0
            and len(axis_parallel_hits) == 0
            and len(missing_sections) == 0
            and bool(slab_cov.get("slab_coverage_passed", True))
            and bool(load_val["loads_passed"])
        ),
    }


def build_shear_floor_layout(
    geometry: dict[str, Any],
    floor_prefix: str | None = None,
    doc_name: str | None = None,
    lower_layout: dict[str, Any] | None = None,
    is_top_floor: bool = False,
    slab_beam_config: dict[str, Any] | None = None,
    shear_params: dict[str, Any] | None = None,
    story_height_mm: float = 3000.0,
    load_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the complete 6-stage shear-wall structural floor plan layout pipeline."""
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix, doc_name=doc_name)
    axes = list(geometry.get("axes") or [])
    opening_regions = list(geometry.get("opening_regions") or [])
    stair_regions = list(geometry.get("stair_regions") or [])
    look_lines = list(geometry.get("look_lines") or [])
    door_window_segs = list(geometry.get("door_window_segments") or [])

    # Stage 1: Retrieve shear walls & RC columns (including embedded end-columns),
    # derive structural axes along shear walls, adapt column location points to axes (recording EccX/EccY),
    # reset shear-wall endpoints that meet end-columns to those columns' adapted location points,
    # and build unified vertical support nodes.
    sw_res = retrieve_shear_walls_and_columns(geometry, floor_prefix=prefix, params=shear_params)
    shear_walls = sw_res["shear_walls"]
    shear_wall_outlines = sw_res["shear_wall_outlines"]
    columns = sw_res["columns"]
    arch_axes = [dict(ax, source=ax.get("source") or "architectural_axis") for ax in axes]
    shear_wall_axes = generate_shear_wall_axes(shear_walls, existing_axes=arch_axes, columns=columns)
    all_axes = arch_axes + shear_wall_axes
    columns = adapt_columns_to_axes(columns, all_axes)
    shear_walls, columns = snap_wall_ends_to_end_columns(shear_walls, columns)
    shear_wall_assemblies = classify_shear_wall_assemblies(shear_walls, columns)
    support_nodes = extract_wall_support_nodes(shear_walls, columns)
    boundary_polygon = build_axis_boundary_polygon(all_axes, shear_walls=shear_walls, offset=2000.0)

    # Stage 2.1: Link / coupling beams (连梁 LL)
    link_beams = build_link_beams(
        shear_walls,
        opening_regions=opening_regions,
        stair_regions=stair_regions,
        door_window_segments=door_window_segs,
        floor_prefix=prefix,
        params=shear_params,
    )

    # Detect concrete core-wall shaft pockets (e.g. elevator shafts bounded on >=60% perimeter by shear walls)
    # BEFORE Stage 2.2 so main beams never shoot across elevator shafts!
    room_texts = list(geometry.get("room_texts") or [])
    core_shafts = detect_core_shaft_openings(
        shear_walls,
        link_beams,
        room_texts=room_texts,
        existing_openings=opening_regions,
        stair_regions=stair_regions,
    )
    effective_openings = list(opening_regions) + core_shafts

    # Stage 2.2: Main beams (主梁 MB / MBV) hosted on unified architectural + shear-wall axes
    # Roof Principle: when on the roof (is_top_floor=True), review structural walls below (lower_layout)
    # and place roof structural beams directly above any discontinued lower shear walls!
    roof_ref = None
    roof_beams_above_sw: list[dict[str, Any]] = []
    if is_top_floor and lower_layout is not None:
        roof_ref = review_lower_walls_for_roof(
            roof_axes=all_axes,
            roof_shear_walls=shear_walls,
            roof_infill_walls=[],
            roof_boundary=boundary_polygon,
            lower_layout=lower_layout,
            floor_prefix=prefix,
            opening_regions=effective_openings,
            stair_regions=stair_regions,
        )
        roof_beams_above_sw = list(roof_ref["roof_beams_above_lower_walls"])
        # Add lower shear-wall endpoints as vertical support nodes under the roof so roof beams connect cleanly
        for lsp in roof_ref["lower_support_points"]:
            pt = lsp["point"]
            if not any(line_length(nd["point"], pt) <= 35.0 for nd in support_nodes):
                support_nodes.append(
                    {
                        "id": f"LSN{len(support_nodes) + 1:03d}",
                        "point": pt,
                        "kind": "lower_wall_support",
                        "wall_ids": [lsp["wall_id"]],
                        "column_ids": [],
                        "incident_wall_angles": [],
                        "max_wall_thickness": int(round(lsp["thickness"])),
                        "support_half_width": 0.5 * float(lsp["thickness"]),
                    }
                )

    main_beams, validation_beams = build_shear_main_beams(
        shear_walls,
        columns,
        support_nodes,
        all_axes,
        link_beams,
        opening_regions=effective_openings,
        stair_regions=stair_regions,
        boundary_polygon=boundary_polygon,
        floor_prefix=prefix,
        params=shear_params,
    )
    if roof_beams_above_sw:
        main_beams = roof_beams_above_sw + main_beams

    # Stage 3: Cantilever beams (悬挑梁 CB) — strictly exterior to existing closed primary bays
    from slab_topology import build_slabs_from_supports

    primary_slabs = build_slabs_from_supports(list(shear_walls) + link_beams + main_beams + validation_beams)
    cantilever_beams = build_shear_cantilever_beams(
        shear_walls,
        support_nodes,
        link_beams + main_beams + validation_beams,
        look_lines,
        boundary_polygon=boundary_polygon,
        opening_regions=effective_openings,
        stair_regions=stair_regions,
        primary_slabs=primary_slabs,
        floor_prefix=prefix,
        params=shear_params,
    )

    # Stage 4: Edge beams (封边梁 EB)
    edge_beams = build_shear_edge_beams(
        look_lines,
        shear_walls,
        link_beams + main_beams + validation_beams,
        cantilever_beams,
        boundary_polygon=boundary_polygon,
        opening_regions=effective_openings,
        stair_regions=stair_regions,
        floor_prefix=prefix,
        params=shear_params,
    )

    # Stage 5: Non-structural infill / partition wall centerlines (excluding shear walls)
    infill_wall_centerlines = build_infill_wall_centerlines(
        geometry,
        shear_walls=shear_walls,
        boundary_polygon=boundary_polygon,
    )

    # Roof Principle (Stage 5b): If on roof and there are NO walls above the roof level, review the
    # wall distributions below (lower_layout) so roof secondary beams align above the walls below;
    # if there are NO reference walls at all, rely cleanly on 十字梁 / 单次梁 / 双次梁 (cross / one_way / double / auto).
    roof_reference_walls: list[dict[str, Any]] = []
    roof_reference_audit: dict[str, Any] = {}
    effective_slab_beam_cfg = dict(slab_beam_config or {})
    if is_top_floor:
        roof_ref_full = review_lower_walls_for_roof(
            roof_axes=all_axes,
            roof_shear_walls=shear_walls,
            roof_infill_walls=infill_wall_centerlines,
            roof_boundary=boundary_polygon,
            lower_layout=lower_layout,
            floor_prefix=prefix,
            opening_regions=effective_openings,
            stair_regions=stair_regions,
        )
        roof_reference_walls = list(roof_ref_full["reference_infill_walls"])
        roof_reference_audit = dict(roof_ref_full["audit"])
        roof_reference_audit["beams_placed_above_lower_shear_walls"] = len(roof_beams_above_sw)
        if not infill_wall_centerlines and not roof_reference_walls:
            # No reference walls at all -> ensure open-slab pattern (十字梁 / 单次梁 / 双次梁 / auto) is active
            effective_slab_beam_cfg.setdefault("mode", "auto")
            effective_slab_beam_cfg["apply_to_roof"] = True
            roof_reference_audit["open_slab_fallback_mode"] = normalize_slab_beam_config(effective_slab_beam_cfg)["mode"]
    stage6_walls = infill_wall_centerlines if infill_wall_centerlines else roof_reference_walls

    # Expand X-cross elevator/shaft symbols (e.g. 1400x1600 cab X inside a 2500x2400 concrete shaft bay)
    # to their enclosing compact shaft bay (<= 8.5 m^2, spans <= 3600 mm) and REPLACE the smaller inner
    # cab symbol so we never generate duplicate 350mm sliver trimmer beams inside the shaft!
    primary_beams = link_beams + main_beams + validation_beams + cantilever_beams + edge_beams
    xcross_regs = [r for r in effective_openings if r.get("source") == "xcross_opening"]
    if xcross_regs:
        root_bays = build_slabs_from_supports(list(shear_walls) + primary_beams)
        replaced_xcross_ids = set()
        bay_openings = []
        for bay in root_bays:
            if float(bay.get("area") or 0.0) > 8_500_000.0 or float(bay.get("long_span") or 0.0) > 3600.0:
                continue
            matched_any = False
            for xr_idx, xr in enumerate(xcross_regs):
                if (
                    point_in_polygon(xr["center"], bay["polygon"], include_boundary=False)
                    and estimate_polygon_overlap_ratio(bay["polygon"], xr["polygon"]) >= 0.25
                ):
                    replaced_xcross_ids.add(id(xr))
                    matched_any = True
            if matched_any:
                bay_openings.append(
                    {
                        "polygon": bay["polygon"],
                        "center": bay["center"],
                        "area": bay["area"],
                        "source": "xcross_shaft_bay",
                    }
                )
        effective_openings = [r for r in effective_openings if id(r) not in replaced_xcross_ids] + bay_openings

    # Stage 6: Recursive slab-driven sub-beams (generate slabs -> holes/stairs/walls -> perimeter & sub-beams -> recurse)
    secondary_beams, decision_trace = build_shear_secondary_beams(
        shear_walls,
        primary_beams,
        stage6_walls,
        stair_regions=stair_regions,
        opening_regions=effective_openings,
        floor_prefix=prefix,
        slab_beam_config=effective_slab_beam_cfg if is_top_floor else slab_beam_config,
    )

    # Final safety guard: never allow any beam to penetrate hole or stair interiors (perimeter edges allowed!)
    def _filter_interior_only(beams, regions):
        if not regions:
            return list(beams)
        return [
            b
            for b in beams
            if not any(
                segment_intersects_polygon_interior(b["start"], b["end"], r["polygon"])
                for r in regions
                if len(r.get("polygon") or []) >= 3
            )
        ]

    secondary_beams = _filter_interior_only(secondary_beams, stair_regions + effective_openings)
    secondary_beams = _split_beams_at_shear_walls(secondary_beams, shear_walls)
    edge_beams = _split_beams_at_shear_walls(edge_beams, shear_walls)

    # Stage 7: Final layout review — prevent overlapping/too-close beams & walls, then review & merge close joints
    beam_groups = {
        "link_beams": link_beams,
        "main_beams": main_beams,
        "validation_beams": validation_beams,
        "cantilever_beams": cantilever_beams,
        "edge_beams": edge_beams,
        "secondary_beams": secondary_beams,
    }
    beam_groups, overlap_stats_pre = prevent_overlapping_beams_and_walls(shear_walls, beam_groups, params=shear_params)
    joint_review = review_and_merge_close_joints(columns, shear_walls, beam_groups, axes=all_axes, params=shear_params)
    # Re-run overlap, wall-interior split, and absolute zero-beam-inside-stair/hole safeguards across ALL beam groups
    beam_groups, overlap_stats_post = prevent_overlapping_beams_and_walls(shear_walls, beam_groups, params=shear_params)
    forbidden_all = stair_regions + effective_openings
    for gname in ("link_beams", "main_beams", "validation_beams", "cantilever_beams", "edge_beams", "secondary_beams"):
        beam_groups[gname] = _filter_interior_only(beam_groups[gname], forbidden_all)
        if gname in ("secondary_beams", "edge_beams", "cantilever_beams"):
            beam_groups[gname] = _split_beams_at_shear_walls(beam_groups[gname], shear_walls)

    # E2: Strict final column-node unification pass right before axis-parallel alignment & slab topology
    unify_tol = float((shear_params or {}).get("column_node_unify_tol_mm", 300.0))
    col_node_unification = unify_column_nodes(columns, shear_walls, beam_groups, node_tol=unify_tol)

    # HARD RULE (< 5 deg): Align any wall/beam within < 5 deg of the closest building axis strictly parallel (0.000 deg)
    hard_ang_tol = float((shear_params or {}).get("axis_parallel_hard_tol_deg", 5.0))
    axis_parallel_repairs = enforce_axis_parallel_alignment(
        shear_walls,
        beam_groups,
        arch_axes or all_axes,
        columns=columns,
        forbidden_regions=forbidden_all,
        max_angle_deg=hard_ang_tol,
    )
    if axis_parallel_repairs["aligned_count"] > 0:
        beam_groups, overlap_stats_align = prevent_overlapping_beams_and_walls(shear_walls, beam_groups, params=shear_params)
        for k in overlap_stats_post:
            overlap_stats_post[k] = overlap_stats_post.get(k, 0) + overlap_stats_align.get(k, 0)

    # Stage 7b: Disconnected-joint loop closure (heals any detached beam ends left by joint merges/trims/parallel alignment)
    gap_tol = float((shear_params or {}).get("loop_closure_gap_tol_mm", 350.0))
    rec_gap_tol = float((shear_params or {}).get("loop_closure_recovery_gap_tol_mm", 600.0))
    min_cov_ratio = float((shear_params or {}).get("min_slab_area_coverage_ratio", 0.85))
    min_frame_ratio = float((shear_params or {}).get("min_frame_loop_closure_ratio", 0.80))
    loop_repairs = close_disconnected_slab_loops(
        columns,
        shear_walls,
        beam_groups,
        forbidden_regions=forbidden_all,
        axes=arch_axes or all_axes,
        gap_tol=gap_tol,
        snap_tol=180.0,
        max_angle_deg=4.0,
    )

    def _assemble_beams():
        return (
            beam_groups["link_beams"]
            + beam_groups["main_beams"]
            + beam_groups["validation_beams"]
            + beam_groups["cantilever_beams"]
            + beam_groups["edge_beams"]
            + beam_groups["secondary_beams"]
        )

    all_beams = _assemble_beams()
    overlap_cleanup_stats = {k: overlap_stats_pre.get(k, 0) + overlap_stats_post.get(k, 0) for k in overlap_stats_pre}

    # Final planar slab reconstruction from shear walls + all beams + Slab Area Coverage Confirmation
    cfg_norm = normalize_slab_beam_config(slab_beam_config)
    topo = build_slab_topology(shear_walls + all_beams)
    slab_cov = evaluate_slab_area_coverage(
        topo["slabs"],
        shear_walls,
        all_beams,
        min_area_coverage_ratio=min_cov_ratio,
        min_frame_closure_ratio=min_frame_ratio,
    )
    # Adaptive recovery pass if generated slabs fail majority area coverage or leave fixable disconnected joints
    if (not slab_cov["slab_coverage_passed"]) or slab_cov["remaining_disconnected_joints_count"] > 0:
        rec_repairs = close_disconnected_slab_loops(
            columns,
            shear_walls,
            beam_groups,
            forbidden_regions=forbidden_all,
            axes=arch_axes or all_axes,
            gap_tol=rec_gap_tol,
            snap_tol=300.0,
            max_angle_deg=8.0,
        )
        if rec_repairs["repairs_count"] > 0:
            loop_repairs = {
                "repairs_count": loop_repairs["repairs_count"] + rec_repairs["repairs_count"],
                "repairs": (loop_repairs["repairs"] + rec_repairs["repairs"])[:60],
                "recovery_pass_triggered": True,
            }
            for gname in ("link_beams", "main_beams", "validation_beams", "cantilever_beams", "edge_beams", "secondary_beams"):
                beam_groups[gname] = _filter_interior_only(beam_groups[gname], forbidden_all)
            all_beams = _assemble_beams()
            topo = build_slab_topology(shear_walls + all_beams)
            slab_cov = evaluate_slab_area_coverage(
                topo["slabs"],
                shear_walls,
                all_beams,
                min_area_coverage_ratio=min_cov_ratio,
                min_frame_closure_ratio=min_frame_ratio,
            )

    # Prune orphan floating cantilevers whose outer tip does not close any slab (no edge-beam / beam closure)
    if bool((shear_params or {}).get("prune_unclosed_cantilevers", True)) and beam_groups["cantilever_beams"]:
        non_cant_segs = list(shear_walls) + (
            beam_groups["link_beams"]
            + beam_groups["main_beams"]
            + beam_groups["validation_beams"]
            + beam_groups["edge_beams"]
            + beam_groups["secondary_beams"]
        )
        kept_cb = []
        for cb in beam_groups["cantilever_beams"]:
            # Keep cantilever if BOTH ends touch another non-cantilever member OR its midpoint bounds a closed slab
            s_hit = any(
                point_line_distance(cb["start"], seg["start"], seg["end"]) <= 20.0
                and min(seg["start"][0], seg["end"][0]) - 20.0 <= cb["start"][0] <= max(seg["start"][0], seg["end"][0]) + 20.0
                and min(seg["start"][1], seg["end"][1]) - 20.0 <= cb["start"][1] <= max(seg["start"][1], seg["end"][1]) + 20.0
                for seg in non_cant_segs
            )
            e_hit = any(
                point_line_distance(cb["end"], seg["start"], seg["end"]) <= 20.0
                and min(seg["start"][0], seg["end"][0]) - 20.0 <= cb["end"][0] <= max(seg["start"][0], seg["end"][0]) + 20.0
                and min(seg["start"][1], seg["end"][1]) - 20.0 <= cb["end"][1] <= max(seg["start"][1], seg["end"][1]) + 20.0
                for seg in non_cant_segs
            )
            if s_hit and e_hit:
                kept_cb.append(cb)
        if len(kept_cb) != len(beam_groups["cantilever_beams"]):
            beam_groups["cantilever_beams"] = kept_cb
            all_beams = _assemble_beams()
            topo = build_slab_topology(shear_walls + all_beams)
            slab_cov = evaluate_slab_area_coverage(
                topo["slabs"],
                shear_walls,
                all_beams,
                min_area_coverage_ratio=min_cov_ratio,
                min_frame_closure_ratio=min_frame_ratio,
            )

    link_beams = beam_groups["link_beams"]
    main_beams = beam_groups["main_beams"]
    validation_beams = beam_groups["validation_beams"]
    cantilever_beams = beam_groups["cantilever_beams"]
    edge_beams = beam_groups["edge_beams"]
    secondary_beams = beam_groups["secondary_beams"]

    slabs = annotate_shear_slabs(
        topo["slabs"],
        opening_regions=effective_openings,
        stair_regions=stair_regions,
        room_texts=room_texts,
        is_roof=is_top_floor,
        hole_coverage=cfg_norm["hole_skip_coverage"],
        stair_coverage=cfg_norm["stair_skip_coverage"],
    )

    # Stage 7c: Structural section harmonization (h_primary >= h_secondary, L_cb/h <= 6, slab l0/h <= 35, roof >= 120 mm)
    section_harmonization = harmonize_structural_sections(slabs, beam_groups, is_roof=is_top_floor)

    # Stage 8: Gravity load assignment (slab Dead/Live, 3-way partition-vs-beam dedup, beam line loads & slab equiv loads)
    load_res = assign_floor_loads(
        slabs=slabs,
        beams=all_beams,
        infill_walls=infill_wall_centerlines,
        room_texts=room_texts,
        columns=columns,
        shear_walls=shear_walls,
        story_height_mm=story_height_mm,
        is_roof=is_top_floor,
        load_config=load_config,
    )
    active_infill_walls = load_res["active_infill_walls"]
    replaced_infill_walls = load_res["replaced_infill_walls"]
    eng_checks = run_engineering_design_audit(
        slabs=slabs,
        shear_walls=shear_walls,
        columns=columns,
        all_beams=all_beams,
        load_summary=load_res["load_summary"],
        is_roof=is_top_floor,
    )
    eng_checks["section_harmonization"] = section_harmonization

    return {
        "floor_prefix": prefix,
        "axes": all_axes,
        "architectural_axes": arch_axes,
        "shear_wall_axes": shear_wall_axes,
        "boundary_polygon": boundary_polygon,
        "shear_walls": shear_walls,
        "shear_wall_assemblies": shear_wall_assemblies,
        "shear_wall_outlines": shear_wall_outlines,
        "columns": columns,
        "support_nodes": support_nodes,
        "core_shaft_openings": core_shafts,
        "effective_openings": effective_openings,
        "link_beams": link_beams,
        "main_beams": main_beams,
        "validation_beams": validation_beams,
        "cantilever_beams": cantilever_beams,
        "edge_beams": edge_beams,
        "infill_wall_centerlines": active_infill_walls,
        "replaced_infill_wall_centerlines": replaced_infill_walls,
        "roof_reference_walls": roof_reference_walls,
        "roof_reference_audit": roof_reference_audit,
        "secondary_beams": secondary_beams,
        "beams": all_beams,
        "broken_support_segments": topo["segments"],
        "slabs": slabs,
        "partition_loads": load_res["partition_loads"],
        "load_summary": load_res["load_summary"],
        "engineering_checks": eng_checks,
        "slab_decision_trace": decision_trace,
        "joint_review": joint_review,
        "column_node_unification": col_node_unification,
        "axis_parallel_repairs": axis_parallel_repairs,
        "loop_closure_repairs": loop_repairs,
        "slab_area_coverage": slab_cov,
        "overlap_cleanup_stats": overlap_cleanup_stats,
    }
