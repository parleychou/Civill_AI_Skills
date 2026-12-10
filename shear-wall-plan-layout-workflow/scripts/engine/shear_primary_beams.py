# -*- coding: utf-8 -*-
"""Stage 2: Link beams (连梁 LL) and Main beams (主梁 MB / MBV) for shear-wall structures."""

from __future__ import annotations

import math
from typing import Any

from floor_naming import build_member_id, resolve_floor_prefix, strip_floor_prefix
from geometry_utils import (
    axis_angle_deg,
    direction_diff_180,
    direction_diff_deg,
    dot,
    line_intersection,
    line_length,
    midpoint,
    normal_vector,
    normalize_direction,
    point_in_polygon,
    point_line_distance,
    point_on_segment,
    projection_ratio,
    ray_segment_hit,
    round_point,
    segment_intersects_polygon_interior,
    segments_strictly_cross,
    unit_vector,
    vector_angle_full_deg,
)

AXIS_PROJECTION_TOL = 0.002


def beam_number_label(beam: dict[str, Any]) -> str:
    return strip_floor_prefix(beam.get("id"))


def assign_link_beam_section(span: float, wall_thickness: float = 200.0) -> dict[str, Any]:
    """Assign coupling/link beam (连梁 LL) section: width matches shear wall thickness."""
    width = max(200, int(round(float(wall_thickness) / 50.0) * 50))
    if span <= 1200.0:
        depth = 700
    elif span <= 1800.0:
        depth = 600
    elif span <= 2500.0:
        depth = 550
    elif span <= 3500.0:
        depth = 500
    else:
        depth = 550
    return {"width": width, "depth": depth, "label": f"{width}x{depth}"}


def assign_shear_main_beam_section(span: float, support_thickness: float = 200.0) -> dict[str, Any]:
    """Assign shear-wall main beam (主梁) section by span and supporting wall width (capped at 300mm)."""
    base_w = min(300, max(200, int(round(float(support_thickness) / 50.0) * 50)))
    if span <= 3600.0:
        w, d = base_w, 400
    elif span <= 4800.0:
        w, d = base_w, 450
    elif span <= 6000.0:
        w, d = max(base_w, 200), 550
    elif span <= 7200.0:
        w, d = max(base_w, 250), 650
    elif span <= 8400.0:
        w, d = max(base_w, 300), 700
    else:
        w, d = max(base_w, 300), 750
    return {"width": w, "depth": d, "label": f"{w}x{d}"}


def _segment_overlaps_any(start, end, segments, lateral_tol: float = 120.0, min_overlap_ratio: float = 0.45) -> bool:
    seg_len = line_length(start, end)
    if seg_len <= 1.0:
        return True
    d = normalize_direction(start, end)
    n = normal_vector(d)
    off = dot(start, n)
    a0, a1 = sorted([dot(start, d), dot(end, d)])
    for other in segments or []:
        os_, oe_ = other["start"], other["end"]
        od = normalize_direction(os_, oe_)
        if abs(dot(d, od)) < 0.985:
            continue
        if abs(dot(os_, n) - off) > lateral_tol:
            continue
        b0, b1 = sorted([dot(os_, d), dot(oe_, d)])
        ov = min(a1, b1) - max(a0, b0)
        if ov >= min_overlap_ratio * seg_len:
            return True
    return False


def _segment_crosses_any(start, end, segments, endpoint_tol: float = 25.0) -> bool:
    for seg in segments or []:
        if segments_strictly_cross(start, end, seg["start"], seg["end"], endpoint_tol=endpoint_tol):
            return True
    return False


def _blocked_by_regions(start, end, opening_regions=None, stair_regions=None) -> bool:
    for region in (opening_regions or []) + (stair_regions or []):
        poly = region.get("polygon") or []
        if len(poly) < 3:
            continue
        if segment_intersects_polygon_interior(start, end, poly):
            return True
    return False


def _has_door_window_in_gap(start, end, door_window_segments, tol: float = 220.0) -> bool:
    if not door_window_segments:
        return False
    d = normalize_direction(start, end)
    n = normal_vector(d)
    off = dot(start, n)
    a0, a1 = sorted([dot(start, d), dot(end, d)])
    for seg in door_window_segments:
        m = midpoint(seg["start"], seg["end"])
        if abs(dot(m, n) - off) <= tol:
            p = dot(m, d)
            if a0 - 100.0 <= p <= a1 + 100.0:
                return True
    return False


def build_link_beams(
    shear_walls: list[dict[str, Any]],
    opening_regions=None,
    stair_regions=None,
    door_window_segments=None,
    floor_prefix: str = "1F",
    params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build coupling/link beams (连梁 LL) bridging collinear shear-wall limbs across openings."""
    p = params or {}
    min_span = float(p.get("link_beam_min_span_mm", 400.0))
    max_span = float(p.get("link_beam_max_span_mm", 3800.0))
    lat_tol = float(p.get("link_beam_lateral_tol_mm", 120.0))
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix)

    # Collect every shear-wall limb endpoint with its outward continuation direction
    endpoints = []
    for sw in shear_walls:
        s, e = sw["start"], sw["end"]
        u_out_s = unit_vector(e, s)
        u_out_e = unit_vector(s, e)
        endpoints.append({"wall": sw, "pt": s, "out": u_out_s, "ang": vector_angle_full_deg(e, s)})
        endpoints.append({"wall": sw, "pt": e, "out": u_out_e, "ang": vector_angle_full_deg(s, e)})

    candidates = []
    seen_pairs = set()
    for i, a in enumerate(endpoints):
        wa = a["wall"]
        da = normalize_direction(a["out"])
        na = normal_vector(da)
        off_a = dot(a["pt"], na)
        best_j = None
        best_span = None
        for j, b in enumerate(endpoints):
            if i == j or b["wall"]["id"] == wa["id"]:
                continue
            # Must point toward each other (collinear opposite outward vectors)
            if dot(a["out"], b["out"]) > -0.99:
                continue
            # Lateral alignment along same wall axis
            lat = abs(dot(b["pt"], na) - off_a)
            if lat > max(lat_tol, 0.5 * max(wa["thickness"], b["wall"]["thickness"])):
                continue
            # Forward direction check from a["pt"] to b["pt"]
            vec = [b["pt"][0] - a["pt"][0], b["pt"][1] - a["pt"][1]]
            forward = dot(vec, a["out"])
            if forward < min_span or forward > max_span:
                continue
            if best_span is None or forward < best_span:
                best_span = forward
                best_j = j
        if best_j is None:
            continue
        b = endpoints[best_j]
        pair_key = tuple(sorted((
            (round(a["pt"][0], 1), round(a["pt"][1], 1)),
            (round(b["pt"][0], 1), round(b["pt"][1], 1)),
        )))
        if pair_key in seen_pairs:
            continue

        # Snap endpoints to shared mean track line only if slight offset <= 15mm, else exact wall endpoints
        p1, p2 = round_point(a["pt"]), round_point(b["pt"])
        span = round(line_length(p1, p2), 1)
        if span < min_span or span > max_span:
            continue
        # Reject if another shear wall lies in between or crosses the gap
        if _segment_overlaps_any(p1, p2, shear_walls, lateral_tol=80.0, min_overlap_ratio=0.15):
            continue
        if _segment_crosses_any(p1, p2, shear_walls, endpoint_tol=20.0):
            continue
        if _blocked_by_regions(p1, p2, opening_regions=opening_regions, stair_regions=stair_regions):
            continue

        seen_pairs.add(pair_key)
        thk = max(float(wa.get("thickness") or 200.0), float(b["wall"].get("thickness") or 200.0))
        has_opening_ent = _has_door_window_in_gap(p1, p2, door_window_segments)
        candidates.append(
            {
                "start": p1,
                "end": p2,
                "span": span,
                "wall_ids": [wa["id"], b["wall"]["id"]],
                "thickness": int(round(thk)),
                "has_door_window": has_opening_ent,
            }
        )

    candidates.sort(key=lambda c: (round(c["start"][0], 1), round(c["start"][1], 1), c["span"]))
    link_beams: list[dict[str, Any]] = []
    for cand in candidates:
        if _segment_overlaps_any(cand["start"], cand["end"], link_beams, lateral_tol=60.0, min_overlap_ratio=0.5):
            continue
        bid = build_member_id(prefix, "LL", len(link_beams) + 1)
        link_beams.append(
            {
                "id": bid,
                "beam_type": "link_beam",
                "generation_source": "collinear_shear_wall_coupling",
                "wall_ids": cand["wall_ids"],
                "start": cand["start"],
                "end": cand["end"],
                "centerline": [cand["start"], cand["end"]],
                "span": cand["span"],
                "has_door_window": cand["has_door_window"],
                "section": assign_link_beam_section(cand["span"], cand["thickness"]),
            }
        )
    return link_beams


def _build_axis_support_hosting(
    support_nodes,
    axes,
    shear_walls: list[dict[str, Any]] | None = None,
    distance_tol: float = 350.0,
    wall_end_tol: float = 550.0,
    perp_wall_end_tol: float = 750.0,
):
    """Host columns, shear-wall nodes, and non-parallel wall-body intersections onto architectural & wall axes.

    Columns and shear walls are treated as unified vertical support elements:
    - Columns use max(distance_tol, half_col_dim + 150mm) so flush exterior 600x600/800x600 columns host cleanly.
    - When an axis crosses a NON-PARALLEL shear wall (|dot(ax_dir, wall_dir)| < 0.70), the exact
      intersection point in the middle/body of the wall (distance = 0.0) is hosted directly so beams
      terminate orthogonally in the middle of the wall rather than bending to the wall's endpoint.
    - Shear-wall ends/junctions use wall_end_tol (or perp_wall_end_tol when a perpendicular wall terminates
      close to an exterior/frame axis and its endpoint is the closer end of that wall).
    """
    wall_by_id = {w["id"]: w for w in (shear_walls or [])}
    host_map = {}
    for axis in axes or []:
        ax_s, ax_e = axis["start"], axis["end"]
        ax_len = max(line_length(ax_s, ax_e), 1.0)
        ax_dir = normalize_direction(ax_s, ax_e)
        is_sw_axis = axis.get("source") == "shear_wall_axis"
        raw_members = []
        for nd in support_nodes:
            pt = nd["point"]
            dist = point_line_distance(pt, ax_s, ax_e)
            half_w = float(nd.get("support_half_width") or 150.0)
            if nd["kind"] == "column":
                tol = max(distance_tol, half_w + 150.0)
            elif is_sw_axis:
                tol = min(distance_tol, 260.0)
            else:
                tol = wall_end_tol
                # Allow perpendicular free wall_end up to perp_wall_end_tol if it's the closer end of its wall
                if nd["kind"] == "wall_end" and len(nd.get("wall_ids") or []) == 1:
                    w = wall_by_id.get(nd["wall_ids"][0])
                    if w is not None and abs(dot(w["direction"], ax_dir)) < 0.3:
                        other_end = w["end"] if line_length(pt, w["start"]) <= 25.0 else w["start"]
                        if dist < point_line_distance(other_end, ax_s, ax_e) - 200.0:
                            tol = perp_wall_end_tol
            if dist > tol:
                continue
            ratio = projection_ratio(pt, ax_s, ax_e)
            if ratio < -AXIS_PROJECTION_TOL or ratio > 1.0 + AXIS_PROJECTION_TOL:
                continue
            raw_members.append({"node": nd, "ratio": ratio, "pos": ratio * ax_len, "distance": round(dist, 2)})

        # Also host exact intersections where this axis crosses the body/middle of a NON-PARALLEL shear wall
        for sw in shear_walls or []:
            if abs(dot(ax_dir, sw["direction"])) >= 0.70:
                continue
            inter = line_intersection(ax_s, ax_e, sw["start"], sw["end"])
            if inter is None:
                continue
            u_sw = projection_ratio(inter, sw["start"], sw["end"])
            if u_sw < -0.005 or u_sw > 1.005:
                continue
            ratio = projection_ratio(inter, ax_s, ax_e)
            if ratio < -AXIS_PROJECTION_TOL or ratio > 1.0 + AXIS_PROJECTION_TOL:
                continue
            pt_int = round_point(inter)
            # If a real column or wall endpoint is already right on this intersection (<= 25mm), keep the real node
            if any(line_length(m["node"]["point"], pt_int) <= 25.0 for m in raw_members):
                continue
            wb_node = {
                "id": f"WB_{sw['id']}_{axis['id']}",
                "point": pt_int,
                "kind": "wall_body",
                "wall_ids": [sw["id"]],
                "column_ids": [],
                "incident_wall_angles": [],
                "max_wall_thickness": int(sw.get("thickness") or 200),
                "support_half_width": 0.5 * float(sw.get("thickness") or 200.0),
            }
            raw_members.append({"node": wb_node, "ratio": ratio, "pos": ratio * ax_len, "distance": 0.0})

        raw_members.sort(key=lambda m: (m["pos"], m["distance"]))
        # Deduplicate supports at virtually the same axial station (within 400mm), keeping the closer one
        # (so exact distance=0.0 wall_body intersections beat off-axis wall endpoints!)
        members = []
        for m in raw_members:
            if members and abs(m["pos"] - members[-1]["pos"]) <= 400.0:
                if m["distance"] < members[-1]["distance"] - 1.0:
                    members[-1] = m
                continue
            members.append(m)
        host_map[axis["id"]] = members
    return host_map


def _nearest_support_ray_hit(
    origin,
    direction_deg: float,
    shear_walls: list[dict[str, Any]],
    support_nodes: list[dict[str, Any]],
    min_span: float,
    max_span: float,
    node_snap_tol: float = 150.0,
):
    """Cast a ray from origin along direction_deg to find the nearest shear wall body/segment or support node.

    When the ray hits a NON-PARALLEL shear wall cleanly in its body/middle, keep the exact mid-wall
    intersection point rather than pulling the beam endpoint to the wall's endpoint.
    """
    rad = math.radians(direction_deg)
    ux, uy = math.cos(rad), math.sin(rad)
    ray_dir = [ux, uy]
    best = None
    # 1. Check direct hits on shear-wall segments
    for sw in shear_walls:
        hit = ray_segment_hit(origin, direction_deg, sw["start"], sw["end"])
        if hit is None:
            continue
        dist = hit["distance"]
        if dist < min_span or dist > max_span:
            continue
        pt = hit["point"]
        is_non_parallel = abs(dot(ray_dir, sw["direction"])) < 0.70
        # For non-parallel walls, keep exact mid-wall hit (only snap if already within 20mm of an end);
        # for parallel/collinear walls, snap within 80mm to the wall end.
        end_snap = 20.0 if is_non_parallel else 80.0
        if line_length(pt, sw["start"]) <= end_snap:
            pt = sw["start"]
            dist = line_length(origin, pt)
        elif line_length(pt, sw["end"]) <= end_snap:
            pt = sw["end"]
            dist = line_length(origin, pt)
        if best is None or dist < best["distance"]:
            best = {
                "point": round_point(pt),
                "distance": round(dist, 1),
                "target_kind": "shear_wall",
                "target_id": sw["id"],
                "thickness": sw.get("thickness", 200),
                "is_non_parallel_wall": is_non_parallel,
            }

    # 2. Check hits on support nodes (columns or wall ends within lateral tolerance)
    for nd in support_nodes:
        pt = nd["point"]
        vx, vy = pt[0] - origin[0], pt[1] - origin[1]
        fwd = vx * ux + vy * uy
        if fwd < min_span or fwd > max_span:
            continue
        lat = abs(-vx * uy + vy * ux)
        eff_tol = max(node_snap_tol, float(nd.get("support_half_width") or 100.0) + 120.0) if nd["kind"] == "column" else node_snap_tol
        if lat > eff_tol:
            continue
        # Never let an off-ray endpoint of a non-parallel shear wall override a clean mid-wall hit on that wall
        if (
            best is not None
            and best.get("target_kind") == "shear_wall"
            and best.get("is_non_parallel_wall")
            and lat > 20.0
            and (best.get("target_id") in (nd.get("wall_ids") or []) or abs(fwd - best["distance"]) <= 150.0)
        ):
            continue
        dist = line_length(origin, pt)
        if best is None or dist < best["distance"] - 5.0:
            best = {
                "point": round_point(pt),
                "distance": round(dist, 1),
                "target_kind": nd["kind"],
                "target_id": nd["id"],
                "thickness": nd.get("max_wall_thickness", 200),
            }
    return best


def build_shear_main_beams(
    shear_walls: list[dict[str, Any]],
    columns: list[dict[str, Any]],
    support_nodes: list[dict[str, Any]],
    axes: list[dict[str, Any]],
    link_beams: list[dict[str, Any]],
    opening_regions=None,
    stair_regions=None,
    boundary_polygon=None,
    floor_prefix: str = "1F",
    params: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build primary main beams (MB-###) and axis-validation repair beams (MBV-###) between shear walls & columns."""
    p = params or {}
    min_span = float(p.get("main_beam_min_span_mm", 800.0))
    max_span = float(p.get("main_beam_max_span_mm", 9000.0))
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix)

    existing_primary: list[dict[str, Any]] = list(shear_walls) + list(link_beams)
    main_beams: list[dict[str, Any]] = []
    validation_beams: list[dict[str, Any]] = []

    def try_add_main(p1, p2, source: str, support_thk: float, host_grid_id: str | None = None, target_list=None, kind_code="MB"):
        p1, p2 = round_point(p1), round_point(p2)
        span = round(line_length(p1, p2), 1)
        if span < min_span or span > max_span:
            return False
        if boundary_polygon and len(boundary_polygon) >= 3:
            if not point_in_polygon(midpoint(p1, p2), boundary_polygon, include_boundary=True):
                return False
        if _segment_overlaps_any(p1, p2, shear_walls, lateral_tol=180.0, min_overlap_ratio=0.30):
            return False
        if _segment_overlaps_any(p1, p2, link_beams + main_beams + validation_beams, lateral_tol=250.0, min_overlap_ratio=0.45):
            return False
        if _segment_crosses_any(p1, p2, shear_walls, endpoint_tol=30.0):
            return False
        if _segment_crosses_any(p1, p2, link_beams + main_beams + validation_beams, endpoint_tol=30.0):
            return False
        if _blocked_by_regions(p1, p2, opening_regions=opening_regions, stair_regions=stair_regions):
            return False
        out_list = main_beams if target_list is None else target_list
        bid = build_member_id(prefix, kind_code, len(out_list) + 1)
        out_list.append(
            {
                "id": bid,
                "beam_type": "main_beam_body",
                "generation_source": source,
                "host_grid_id": host_grid_id,
                "axis_angle_deg": axis_angle_deg(p1, p2),
                "start": p1,
                "end": p2,
                "centerline": [p1, p2],
                "span": span,
                "section": assign_shear_main_beam_section(span, support_thk),
            }
        )
        return True

    # Pass 1: Unified axis-hosted main beams connecting adjacent vertical supports (columns + shear walls)
    # on BOTH architectural axes and shear-wall-derived axes.
    host_map = _build_axis_support_hosting(support_nodes, axes, shear_walls=shear_walls)
    for axis in axes or []:
        members = host_map.get(axis["id"], [])
        src_tag = "shear_wall_axis_support" if axis.get("source") == "shear_wall_axis" else "axis_hosted_support"
        for idx in range(len(members) - 1):
            na = members[idx]["node"]
            nb = members[idx + 1]["node"]
            thk = max(na.get("max_wall_thickness", 200), nb.get("max_wall_thickness", 200))
            try_add_main(na["point"], nb["point"], src_tag, thk, host_grid_id=axis["id"])

    # Pass 2: Wall-limb collinear continuation & column/wall-end orthogonal framing into opposite walls/columns
    # Prioritize wall ends and columns so bays bounded by shear walls close cleanly.
    axis_angles = sorted(set(round(axis_angle_deg(a["start"], a["end"]), 1) for a in (axes or [])))
    if not axis_angles:
        axis_angles = [0.0, 90.0]

    for nd in support_nodes:
        origin = nd["point"]
        cand_dirs: list[tuple[int, float]] = []
        # Priority 0: Collinear outward continuations of incident shear walls (when not already coupled by a link beam)
        for sw in shear_walls:
            if line_length(origin, sw["start"]) <= 20.0:
                cand_dirs.append((0, vector_angle_full_deg(sw["end"], sw["start"])))
            elif line_length(origin, sw["end"]) <= 20.0:
                cand_dirs.append((0, vector_angle_full_deg(sw["start"], sw["end"])))
        # Priority 1: Orthogonal directions from incident walls (or global grid directions for columns)
        base_angs = [a % 180.0 for a in nd.get("incident_wall_angles", [])] or axis_angles[:2]
        for ba in base_angs:
            for off in (0.0, 90.0, 180.0, 270.0):
                cand_dirs.append((1, (ba + off) % 360.0))

        # Deduplicate candidate ray directions within 10 deg
        dedup_dirs: list[tuple[int, float]] = []
        for prio, deg in sorted(cand_dirs, key=lambda x: x[0]):
            if any(direction_diff_deg(deg, d) <= 10.0 for _, d in dedup_dirs):
                continue
            dedup_dirs.append((prio, deg))

        # Check if node already has a member leaving along deg
        existing_all = shear_walls + link_beams + main_beams
        for prio, deg in dedup_dirs:
            already_has = False
            for seg in existing_all:
                if line_length(origin, seg["start"]) <= 25.0:
                    if direction_diff_deg(vector_angle_full_deg(seg["start"], seg["end"]), deg) <= 20.0:
                        already_has = True
                        break
                elif line_length(origin, seg["end"]) <= 25.0:
                    if direction_diff_deg(vector_angle_full_deg(seg["end"], seg["start"]), deg) <= 20.0:
                        already_has = True
                        break
            if already_has:
                continue

            hit = _nearest_support_ray_hit(
                origin,
                deg,
                shear_walls,
                support_nodes,
                min_span=min_span,
                max_span=max_span,
                node_snap_tol=180.0 if prio == 0 else 45.0,
            )
            if hit is None:
                continue
            src = "wall_collinear_main_beam" if prio == 0 else "wall_orthogonal_main_beam"
            thk = max(nd.get("max_wall_thickness", 200), hit.get("thickness", 200))
            try_add_main(origin, hit["point"], src, thk)

    # Pass 2b: Dedicated frame-shear-wall coupling (wall_end -> column along wall axis & orthogonal frame lines)
    # Ensures free shear-wall ends always frame into aligned columns even with 150..500mm architectural offsets.
    col_nodes = [nd for nd in support_nodes if nd["kind"] == "column"]
    if col_nodes:
        for nd in support_nodes:
            if nd["kind"] != "wall_end":
                continue
            origin = nd["point"]
            search_dirs: list[tuple[str, float, float]] = []
            for sw in shear_walls:
                if line_length(origin, sw["start"]) <= 25.0:
                    ang = vector_angle_full_deg(sw["end"], sw["start"])
                    search_dirs.append(("wall_end_column_axial", ang, 300.0))
                    search_dirs.append(("wall_end_column_ortho", (ang + 90.0) % 360.0, 500.0))
                    search_dirs.append(("wall_end_column_ortho", (ang + 270.0) % 360.0, 500.0))
                elif line_length(origin, sw["end"]) <= 25.0:
                    ang = vector_angle_full_deg(sw["start"], sw["end"])
                    search_dirs.append(("wall_end_column_axial", ang, 300.0))
                    search_dirs.append(("wall_end_column_ortho", (ang + 90.0) % 360.0, 500.0))
                    search_dirs.append(("wall_end_column_ortho", (ang + 270.0) % 360.0, 500.0))

            existing_all = shear_walls + link_beams + main_beams
            for src_tag, deg, base_perp in search_dirs:
                already_has = False
                for seg in existing_all:
                    if line_length(origin, seg["start"]) <= 25.0:
                        if direction_diff_deg(vector_angle_full_deg(seg["start"], seg["end"]), deg) <= 20.0:
                            already_has = True
                            break
                    elif line_length(origin, seg["end"]) <= 25.0:
                        if direction_diff_deg(vector_angle_full_deg(seg["end"], seg["start"]), deg) <= 20.0:
                            already_has = True
                            break
                if already_has:
                    continue
                rad = math.radians(deg)
                ux, uy = math.cos(rad), math.sin(rad)
                best_col = None
                best_dist = None
                for cnd in col_nodes:
                    vx, vy = cnd["point"][0] - origin[0], cnd["point"][1] - origin[1]
                    L = math.hypot(vx, vy)
                    if L < min_span or L > max_span:
                        continue
                    cos_a = (vx * ux + vy * uy) / L
                    if cos_a < 0.98:  # within ~11 deg
                        continue
                    perp = abs(-vx * uy + vy * ux)
                    allowed_perp = max(base_perp, float(cnd.get("support_half_width") or 200.0) + 150.0)
                    if perp > allowed_perp:
                        continue
                    if best_dist is None or L < best_dist:
                        best_dist = L
                        best_col = cnd
                if best_col is not None:
                    thk = max(nd.get("max_wall_thickness", 200), best_col.get("max_wall_thickness", 200))
                    if try_add_main(origin, best_col["point"], src_tag, thk):
                        existing_all = shear_walls + link_beams + main_beams

    # Pass 3: Axis-validation repair beams (MBV-###) for mutual-nearest unconnected orthogonal supports
    for nd in support_nodes:
        if nd["kind"] == "wall_junction":
            continue
        origin = nd["point"]
        for deg in (0.0, 90.0, 180.0, 270.0):
            hit = _nearest_support_ray_hit(
                origin,
                deg,
                shear_walls,
                support_nodes,
                min_span=min_span,
                max_span=min(max_span, 6600.0),
                node_snap_tol=150.0,
            )
            if hit is None or hit["target_kind"] == "shear_wall":
                continue
            # Require mutual reverse hit
            rev_hit = _nearest_support_ray_hit(
                hit["point"],
                (deg + 180.0) % 360.0,
                shear_walls,
                support_nodes,
                min_span=min_span,
                max_span=min(max_span, 6600.0),
                node_snap_tol=150.0,
            )
            if rev_hit is None or line_length(rev_hit["point"], origin) > 150.0:
                continue
            thk = max(nd.get("max_wall_thickness", 200), hit.get("thickness", 200))
            try_add_main(
                origin,
                hit["point"],
                "axis_validation_repair",
                thk,
                target_list=validation_beams,
                kind_code="MBV",
            )

    return main_beams, validation_beams
