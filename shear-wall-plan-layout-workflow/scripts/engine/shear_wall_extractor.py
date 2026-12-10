# -*- coding: utf-8 -*-
"""Stage 1: Retrieve structural shear walls (I/L/T/Z/U/C/core polylines + double lines) and end/frame columns.

Decomposes arbitrary rectilinear/polygonal shear-wall contours into exact centerline segments with
thickness, closes L/T/+ wall limb junctions into watertight structural nodes, deduplicates overlapping
layers (e.g. 0-S_WALL + AI-剪力墙), and separates compact concrete columns.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from floor_naming import build_member_id, resolve_floor_prefix
from geometry_utils import (
    axis_angle_deg,
    clean_polygon_vertices,
    dot,
    line_intersection,
    line_length,
    midpoint,
    normal_vector,
    normalize_direction,
    point_in_polygon,
    point_line_distance,
    point_on_segment,
    polygon_area,
    projection_ratio,
    round_point,
    segment_intersection,
    signed_polygon_area,
    unit_vector,
)

PARALLEL_DOT_TOL = 0.995


def _round_thickness(val: float) -> float:
    # Snap typical concrete wall thicknesses to nearest 5mm if within 2mm, else 1 decimal
    nearest5 = round(val / 5.0) * 5.0
    if abs(val - nearest5) <= 2.0:
        return float(nearest5)
    return round(val, 1)


def _is_compact_column_rect(
    polygon: list[list[float]],
    max_aspect: float = 4.0,
    max_dim: float = 2000.0,
    min_dim: float = 150.0,
) -> dict[str, Any] | None:
    """Return column record if polygon is a 4-vertex pier with L/B < max_aspect (default < 4.0, JGJ 3)."""
    pts = clean_polygon_vertices(polygon, tol=1.0)
    if len(pts) != 4:
        return None
    edges = [line_length(pts[i], pts[(i + 1) % 4]) for i in range(4)]
    if min(edges) < min_dim:
        return None
    if abs(edges[0] - edges[2]) > 5.0 or abs(edges[1] - edges[3]) > 5.0:
        return None
    # Check orthogonality
    u0 = unit_vector(pts[0], pts[1])
    u1 = unit_vector(pts[1], pts[2])
    if abs(dot(u0, u1)) > 0.05:
        return None
    dim_max = max(edges[0], edges[1])
    dim_min = min(edges[0], edges[1])
    if dim_max > max_dim or (dim_max / max(dim_min, 1.0)) >= max_aspect:
        return None
    # Preserve X-span (width=B) and Y-span (height=H) when axis-aligned so section orientation matches YJK
    if abs(u0[0]) >= 0.99 or abs(u0[1]) >= 0.99:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        w = max(xs) - min(xs)
        h = max(ys) - min(ys)
    else:
        w = dim_max
        h = dim_min
    cx = round(sum(p[0] for p in pts) / 4.0, 3)
    cy = round(sum(p[1] for p in pts) / 4.0, 3)
    return {
        "outline": pts,
        "center": [cx, cy],
        "actual_center": [cx, cy],
        "ecc_x": 0.0,
        "ecc_y": 0.0,
        "width": round(w, 1),
        "height": round(h, 1),
    }


def extract_embedded_end_columns(
    polygon: list[list[float]],
    limbs: list[dict[str, Any]],
    source_layer: str = "",
    min_col_dim: float = 300.0,
    max_col_dim: float = 1100.0,
    max_col_aspect: float = 2.2,
) -> list[dict[str, Any]]:
    """Recognize enlarged end-columns (端柱, e.g. 600x600 or 500x800) fused at the end of a shear-wall polygon."""
    pts = clean_polygon_vertices(polygon, tol=1.0)
    if len(pts) < 6 or not limbs:
        return []
    if signed_polygon_area(pts) < 0:
        pts = list(reversed(pts))

    edges = []
    n = len(pts)
    for i in range(n):
        p1, p2 = pts[i], pts[(i + 1) % n]
        L = line_length(p1, p2)
        if L <= 5.0:
            continue
        edges.append({"p1": p1, "p2": p2, "u": unit_vector(p1, p2), "len": L})

    def _pt_key(pt):
        return (round(float(pt[0]) / 20.0), round(float(pt[1]) / 20.0))

    deg = defaultdict(int)
    for lb in limbs:
        deg[_pt_key(lb["start"])] += 1
        deg[_pt_key(lb["end"])] += 1

    found: list[dict[str, Any]] = []
    for lb in limbs:
        thk = float(lb.get("thickness") or 200.0)
        for end_key, other_key in (("start", "end"), ("end", "start")):
            pt = lb[end_key]
            other = lb[other_key]
            # Only free ends of a wall limb (not L/T wall junctions) can carry an embedded hammerhead end-column
            if deg[_pt_key(pt)] >= 2:
                continue
            out_dir = unit_vector(other, pt)
            lat_dir = [-out_dir[1], out_dir[0]]
            best_col = None
            best_score = None

            for ed in edges:
                # Outer end-face edge must be perpendicular to the wall limb and strictly wider than the wall
                if abs(dot(ed["u"], out_dir)) > 0.05:
                    continue
                if ed["len"] < max(min_col_dim, thk + 80.0) or ed["len"] > max_col_dim:
                    continue
                # Outward distance from wall limb endpoint to end-face edge
                d1 = dot([ed["p1"][0] - pt[0], ed["p1"][1] - pt[1]], out_dir)
                d2 = dot([ed["p2"][0] - pt[0], ed["p2"][1] - pt[1]], out_dir)
                d_out = 0.5 * (d1 + d2)
                if d_out < min_col_dim or d_out > max_col_dim:
                    continue
                if abs(d1 - d2) > 15.0:
                    continue
                # Edge must straddle (or closely overlap) the wall limb centerline laterally
                l1 = dot([ed["p1"][0] - pt[0], ed["p1"][1] - pt[1]], lat_dir)
                l2 = dot([ed["p2"][0] - pt[0], ed["p2"][1] - pt[1]], lat_dir)
                lmin, lmax = min(l1, l2), max(l1, l2)
                if lmax < -0.5 * thk - 10.0 or lmin > 0.5 * thk + 10.0:
                    continue
                aspect = max(d_out, ed["len"]) / max(min(d_out, ed["len"]), 1.0)
                if aspect > max_col_aspect:
                    continue

                # Build 4 corners of candidate end-column rectangle from shoulder (0..d_out, lmin..lmax)
                c0 = round_point([pt[0] + lat_dir[0] * lmin, pt[1] + lat_dir[1] * lmin])
                c1 = round_point([pt[0] + lat_dir[0] * lmax, pt[1] + lat_dir[1] * lmax])
                c2 = round_point([pt[0] + out_dir[0] * d_out + lat_dir[0] * lmax, pt[1] + out_dir[1] * d_out + lat_dir[1] * lmax])
                c3 = round_point([pt[0] + out_dir[0] * d_out + lat_dir[0] * lmin, pt[1] + out_dir[1] * d_out + lat_dir[1] * lmin])
                rect_pts = [c0, c1, c2, c3]
                cx = sum(p[0] for p in rect_pts) / 4.0
                cy = sum(p[1] for p in rect_pts) / 4.0

                # Verify solid concrete inside the shear-wall polygon at center and 4 inset corners
                checks = [[cx, cy]] + [[cx + (p[0] - cx) * 0.8, cy + (p[1] - cy) * 0.8] for p in rect_pts]
                if not all(point_in_polygon(cp, pts, include_boundary=False) for cp in checks):
                    continue

                # Axis-aligned width (B along X) and height (H along Y)
                if abs(out_dir[0]) >= 0.99 or abs(out_dir[1]) >= 0.99:
                    xs = [p[0] for p in rect_pts]
                    ys = [p[1] for p in rect_pts]
                    w = max(xs) - min(xs)
                    h = max(ys) - min(ys)
                else:
                    w = max(d_out, ed["len"])
                    h = min(d_out, ed["len"])

                score = d_out
                if best_score is None or score < best_score:
                    best_score = score
                    best_col = {
                        "outline": rect_pts,
                        "center": round_point([cx, cy]),
                        "actual_center": round_point([cx, cy]),
                        "ecc_x": 0.0,
                        "ecc_y": 0.0,
                        "width": round(w, 1),
                        "height": round(h, 1),
                        "is_end_column": True,
                        "end_column_source": "embedded_wall_head",
                        "attached_wall_end": round_point(pt),
                        "source_layer": source_layer,
                    }
            if best_col is not None:
                found.append(best_col)
    return found


def adapt_columns_to_axes(
    columns: list[dict[str, Any]],
    axes: list[dict[str, Any]],
    extra_margin_mm: float = 150.0,
) -> list[dict[str, Any]]:
    """Adapt each column's structural location point (`center`) to hosting grid axes & beam lines.

    Preserves the physical concrete centroid in `actual_center` and records exact structural
    eccentricity (`ecc_x = actual_center.x - center.x`, `ecc_y = actual_center.y - center.y`)
    so beams frame cleanly along orthogonal axes while YJK/NSModel keeps exact column geometry.
    """
    if not columns or not axes:
        return list(columns or [])

    axis_info = []
    for ax in axes:
        s, e = ax["start"], ax["end"]
        if line_length(s, e) <= 10.0:
            continue
        axis_info.append(
            {
                "axis": ax,
                "start": s,
                "end": e,
                "dir": normalize_direction(s, e),
                "is_arch": ax.get("source", "architectural_axis") != "shear_wall_axis",
            }
        )

    adapted: list[dict[str, Any]] = []
    for col in columns:
        rec = dict(col)
        actual = round_point(rec.get("actual_center") or rec["center"])
        rec["actual_center"] = actual
        w = float(rec.get("width") or 400.0)
        h = float(rec.get("height") or 400.0)
        max_dim = max(w, h)
        tol_x = 0.5 * w + extra_margin_mm
        tol_y = 0.5 * h + extra_margin_mm
        tol_axis = max(0.5 * max_dim + extra_margin_mm, 350.0)

        # Find candidate axes passing near this column
        cands = []
        for ai in axis_info:
            dist = point_line_distance(actual, ai["start"], ai["end"])
            if dist > tol_axis:
                continue
            r = projection_ratio(actual, ai["start"], ai["end"])
            if r < -0.08 or r > 1.08:
                continue
            cands.append((ai, dist))

        # 1. Prefer 2-axis intersection inside/near the column envelope (architectural pairs preferred)
        best_pair = None
        for i in range(len(cands)):
            ai, _ = cands[i]
            for j in range(i + 1, len(cands)):
                aj, _ = cands[j]
                if abs(dot(ai["dir"], aj["dir"])) >= 0.7:
                    continue
                inter = line_intersection(ai["start"], ai["end"], aj["start"], aj["end"])
                if inter is None:
                    continue
                dx = abs(actual[0] - inter[0])
                dy = abs(actual[1] - inter[1])
                if dx > tol_x or dy > tol_y:
                    continue
                dist_int = math.hypot(dx, dy)
                if dist_int > 0.5 * math.hypot(w, h) + extra_margin_mm:
                    continue
                # Score: prefer architectural-architectural intersections, then smallest eccentricity
                arch_rank = 0 if (ai["is_arch"] and aj["is_arch"]) else (1 if (ai["is_arch"] or aj["is_arch"]) else 2)
                key = (arch_rank, round(dist_int, 2))
                if best_pair is None or key < best_pair[0]:
                    best_pair = (key, round_point(inter), [ai["axis"]["id"], aj["axis"]["id"]])

        if best_pair is not None:
            new_loc = best_pair[1]
            rec["center"] = new_loc
            rec["ecc_x"] = round(actual[0] - new_loc[0], 1)
            rec["ecc_y"] = round(actual[1] - new_loc[1], 1)
            rec["snapped_axes"] = best_pair[2]
        elif cands:
            # 2. Single-axis snap: project orthogonally onto closest hosting axis
            cands.sort(key=lambda item: (0 if item[0]["is_arch"] else 1, item[1]))
            ai, _ = cands[0]
            s, e = ai["start"], ai["end"]
            r = max(0.0, min(1.0, projection_ratio(actual, s, e)))
            proj = round_point([s[0] + (e[0] - s[0]) * r, s[1] + (e[1] - s[1]) * r])
            if abs(actual[0] - proj[0]) <= tol_x and abs(actual[1] - proj[1]) <= tol_y:
                rec["center"] = proj
                rec["ecc_x"] = round(actual[0] - proj[0], 1)
                rec["ecc_y"] = round(actual[1] - proj[1], 1)
                rec["snapped_axes"] = [ai["axis"]["id"]]
            else:
                rec["center"] = actual
                rec["ecc_x"] = 0.0
                rec["ecc_y"] = 0.0
                rec["snapped_axes"] = []
        else:
            rec["center"] = actual
            rec["ecc_x"] = 0.0
            rec["ecc_y"] = 0.0
            rec["snapped_axes"] = []

        adapted.append(rec)
    return adapted


def snap_wall_ends_to_end_columns(
    shear_walls: list[dict[str, Any]],
    columns: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reset any shear wall endpoint that terminates at an end-column to that column's location point."""
    if not shear_walls or not columns:
        return shear_walls, columns

    updated_walls = [dict(sw) for sw in shear_walls]
    updated_cols = [dict(c) for c in columns]

    for col in updated_cols:
        col.setdefault("connected_wall_ids", [])

    for sw in updated_walls:
        thk = float(sw.get("thickness") or 200.0)
        sw.setdefault("end_column_ids", [])
        changed = False
        for end_key, other_key in (("start", "end"), ("end", "start")):
            pt = sw[end_key]
            other = sw[other_key]
            orig_len = line_length(other, pt)
            if orig_len < 50.0:
                continue
            out_dir = unit_vector(other, pt)
            lat_dir = [-out_dir[1], out_dir[0]]
            best_col = None
            best_dist = None

            for col in updated_cols:
                actual_c = col.get("actual_center") or col["center"]
                loc_c = col["center"]
                cw = float(col.get("width") or 400.0)
                ch = float(col.get("height") or 400.0)
                half_max = 0.5 * max(cw, ch)

                # Hard distance guard: column must actually sit right at this wall endpoint
                if line_length(pt, actual_c) > max(cw, ch) + 300.0 or line_length(pt, loc_c) > max(cw, ch) + 450.0:
                    continue

                # Match 1: exact embedded-head link recorded during Stage 1 extraction
                att = col.get("attached_wall_end")
                is_match = False
                if att is not None and line_length(pt, att) <= 35.0:
                    is_match = True
                else:
                    # Match 2: standalone column touching or right at the free end of the wall
                    vx, vy = actual_c[0] - pt[0], actual_c[1] - pt[1]
                    fwd = vx * out_dir[0] + vy * out_dir[1]
                    perp = abs(vx * lat_dir[0] + vy * lat_dir[1])
                    # Wall endpoint sits on/near column face (outward) or inside column outline
                    if -100.0 <= fwd <= half_max + 150.0 and perp <= half_max + 80.0:
                        is_match = True
                    else:
                        outline = col.get("outline") or []
                        if len(outline) >= 3 and point_in_polygon(pt, outline, include_boundary=True):
                            is_match = True

                if not is_match:
                    continue
                d_loc = line_length(pt, loc_c)
                # Ensure resetting this endpoint does not collapse or heavily skew the wall (> 8 deg)
                if line_length(other, loc_c) < 150.0:
                    continue
                new_dir = unit_vector(other, loc_c)
                if dot(out_dir, new_dir) < 0.99:
                    continue
                if best_dist is None or d_loc < best_dist:
                    best_dist = d_loc
                    best_col = col

            if best_col is not None:
                if f"raw_{end_key}" not in sw:
                    sw[f"raw_{end_key}"] = list(pt)
                sw[end_key] = round_point(best_col["center"])
                if best_col["id"] not in sw["end_column_ids"]:
                    sw["end_column_ids"].append(best_col["id"])
                best_col["is_end_column"] = True
                if sw["id"] not in best_col["connected_wall_ids"]:
                    best_col["connected_wall_ids"].append(sw["id"])
                changed = True

        if changed:
            sw["centerline"] = [sw["start"], sw["end"]]
            sw["length"] = round(line_length(sw["start"], sw["end"]), 1)
            sw["direction"] = normalize_direction(sw["start"], sw["end"])
            sw["angle_deg"] = axis_angle_deg(sw["start"], sw["end"])

    return updated_walls, updated_cols


def _merge_collinear_limbs(limbs: list[dict[str, Any]], offset_tol: float = 15.0, gap_tol: float = 60.0) -> list[dict[str, Any]]:
    if not limbs:
        return []
    merged = list(limbs)
    changed = True
    while changed:
        changed = False
        used = [False] * len(merged)
        nxt = []
        for i in range(len(merged)):
            if used[i]:
                continue
            group = [merged[i]]
            used[i] = True
            d_i = merged[i]["direction"]
            n_i = normal_vector(d_i)
            off_i = dot(merged[i]["start"], n_i)
            t_i = float(merged[i]["thickness"])
            for j in range(i + 1, len(merged)):
                if used[j]:
                    continue
                d_j = merged[j]["direction"]
                if abs(dot(d_i, d_j)) < PARALLEL_DOT_TOL:
                    continue
                off_j = dot(merged[j]["start"], n_i)
                if abs(off_j - off_i) > offset_tol:
                    continue
                if abs(float(merged[j]["thickness"]) - t_i) > 30.0:
                    continue
                # Check interval overlap or small gap along d_i
                a0 = min(dot(g["start"], d_i) for g in group)
                a1 = max(dot(g["end"], d_i) for g in group)
                # Ensure all projections considered
                projs_g = [dot(p, d_i) for g in group for p in (g["start"], g["end"])]
                a0, a1 = min(projs_g), max(projs_g)
                b0, b1 = sorted([dot(merged[j]["start"], d_i), dot(merged[j]["end"], d_i)])
                if b0 <= a1 + gap_tol and a0 <= b1 + gap_tol:
                    group.append(merged[j])
                    used[j] = True
                    changed = True
            if len(group) == 1:
                nxt.append(group[0])
            else:
                projs = [dot(p, d_i) for g in group for p in (g["start"], g["end"])]
                pmin, pmax = min(projs), max(projs)
                total_len = sum(max(line_length(g["start"], g["end"]), 1.0) for g in group)
                avg_off = sum(dot(g["start"], n_i) * max(line_length(g["start"], g["end"]), 1.0) for g in group) / total_len
                avg_thk = sum(float(g["thickness"]) * max(line_length(g["start"], g["end"]), 1.0) for g in group) / total_len
                s = round_point([d_i[0] * pmin + n_i[0] * avg_off, d_i[1] * pmin + n_i[1] * avg_off])
                e = round_point([d_i[0] * pmax + n_i[0] * avg_off, d_i[1] * pmax + n_i[1] * avg_off])
                nxt.append(
                    {
                        "start": s,
                        "end": e,
                        "thickness": _round_thickness(avg_thk),
                        "direction": d_i,
                        "length": round(line_length(s, e), 1),
                        "polygon_id": group[0].get("polygon_id"),
                    }
                )
        merged = nxt
    return merged


def decompose_shear_wall_polygon(
    polygon: list[list[float]],
    min_thickness: float = 120.0,
    max_thickness: float = 450.0,
    polygon_id: int = 0,
    junction_extend_tol: float = 260.0,
) -> list[dict[str, Any]]:
    """Decompose an arbitrary closed shear-wall contour (I/L/T/Z/U/C/core) into connected limb centerlines."""
    pts = clean_polygon_vertices(polygon, tol=1.0)
    if len(pts) < 4:
        return []
    # Orient CCW so inward normal of edge p1->p2 is (-uy, ux)
    if signed_polygon_area(pts) < 0:
        pts = list(reversed(pts))

    edges = []
    n = len(pts)
    for i in range(n):
        p1, p2 = pts[i], pts[(i + 1) % n]
        L = line_length(p1, p2)
        if L <= 5.0:
            continue
        u = unit_vector(p1, p2)
        n_in = [-u[1], u[0]]
        edges.append({"p1": p1, "p2": p2, "u": u, "n_in": n_in, "len": L})

    raw_limbs: list[dict[str, Any]] = []
    for i in range(len(edges)):
        ea = edges[i]
        for j in range(i + 1, len(edges)):
            eb = edges[j]
            # Opposite faces have anti-parallel edge vectors
            if dot(ea["u"], eb["u"]) > -PARALLEL_DOT_TOL:
                continue
            # Perpendicular distance from ea inward to eb
            dist = dot([eb["p1"][0] - ea["p1"][0], eb["p1"][1] - ea["p1"][1]], ea["n_in"])
            if dist < min_thickness - 5.0 or dist > max_thickness + 5.0:
                continue
            # Verify eb's inward normal also faces ea
            dist_rev = dot([ea["p1"][0] - eb["p1"][0], ea["p1"][1] - eb["p1"][1]], eb["n_in"])
            if dist_rev < min_thickness - 5.0:
                continue

            axis = normalize_direction(ea["u"])
            a0, a1 = sorted([dot(ea["p1"], axis), dot(ea["p2"], axis)])
            b0, b1 = sorted([dot(eb["p1"], axis), dot(eb["p2"], axis)])
            ov0, ov1 = max(a0, b0), min(a1, b1)
            if ov1 - ov0 < 40.0:
                continue

            # Build candidate centerline along overlap interval
            norm = normal_vector(axis)
            off_a = dot(ea["p1"], norm)
            off_b = dot(eb["p1"], norm)
            mid_off = (off_a + off_b) * 0.5
            s = round_point([axis[0] * ov0 + norm[0] * mid_off, axis[1] * ov0 + norm[1] * mid_off])
            e = round_point([axis[0] * ov1 + norm[0] * mid_off, axis[1] * ov1 + norm[1] * mid_off])

            # Ensure centerline lies strictly inside the shear-wall polygon (rejects shaft gaps!)
            inside_hits = 0
            for t in (0.2, 0.5, 0.8):
                sample = [s[0] + (e[0] - s[0]) * t, s[1] + (e[1] - s[1]) * t]
                if point_in_polygon(sample, pts, include_boundary=False):
                    inside_hits += 1
            if inside_hits < 2:
                continue

            raw_limbs.append(
                {
                    "start": s,
                    "end": e,
                    "thickness": _round_thickness(dist),
                    "direction": axis,
                    "length": round(ov1 - ov0, 1),
                    "polygon_id": polygon_id,
                }
            )

    if not raw_limbs:
        return []

    # Prune phantom thicker limbs generated by pairing end-caps across a short flange/return stub
    # (e.g., 400mm wide x 200mm thick return stub producing a spurious 400mm-thick x 200mm-long limb
    # perpendicular to the true 200mm-thick flange).
    pruned_raw: list[dict[str, Any]] = []
    for i, cand in enumerate(raw_limbs):
        c_len = float(cand["length"])
        c_thk = float(cand["thickness"])
        is_phantom = False
        if c_len <= c_thk * 1.05:
            cmid = midpoint(cand["start"], cand["end"])
            for j, other in enumerate(raw_limbs):
                if i == j:
                    continue
                if abs(dot(cand["direction"], other["direction"])) > 0.3:
                    continue
                o_thk = float(other["thickness"])
                if o_thk >= c_thk - 20.0:
                    continue
                # Phantom crosses or lies right alongside the thinner perpendicular limb
                if (
                    segment_intersection(cand["start"], cand["end"], other["start"], other["end"], tol=20.0) is not None
                    or point_on_segment(cmid, other["start"], other["end"], tol=c_thk * 0.55)
                ):
                    is_phantom = True
                    break
        if not is_phantom:
            pruned_raw.append(cand)
    if pruned_raw:
        raw_limbs = pruned_raw

    limbs = _merge_collinear_limbs(raw_limbs, offset_tol=18.0, gap_tol=40.0)
    # Close L / T / + junctions inside this shear-wall polygon by extending endpoints up to junction_extend_tol
    limbs = _close_junctions_in_group(limbs, max_extend=junction_extend_tol, clip_polygon=pts)
    limbs = _merge_collinear_limbs(limbs, offset_tol=15.0, gap_tol=30.0)
    return limbs


def _close_junctions_in_group(
    limbs: list[dict[str, Any]],
    max_extend: float = 260.0,
    clip_polygon: list[list[float]] | None = None,
) -> list[dict[str, Any]]:
    """Extend shear-wall limb endpoints within max_extend to meet perpendicular/angled limbs cleanly."""
    if len(limbs) <= 1:
        return limbs
    updated = [dict(lb) for lb in limbs]
    for i in range(len(updated)):
        li = updated[i]
        di = li["direction"]
        t_i = float(li["thickness"])
        for end_key, other_key in (("start", "end"), ("end", "start")):
            pt = li[end_key]
            other = li[other_key]
            out_dir = unit_vector(other, pt)
            best_pt = None
            best_dist = max_extend + 1.0
            for j in range(len(updated)):
                if i == j:
                    continue
                lj = updated[j]
                if abs(dot(di, lj["direction"])) > 0.95:
                    continue
                inter = line_intersection(li["start"], li["end"], lj["start"], lj["end"])
                if inter is None:
                    continue
                # Check inter lies in the outward extension direction of pt (or slightly inside)
                vec = [inter[0] - pt[0], inter[1] - pt[1]]
                proj = dot(vec, out_dir)
                dist = line_length(pt, inter)
                limit = min(max_extend, max(t_i, float(lj["thickness"])) * 1.15)
                if proj < -10.0 or dist > limit:
                    continue
                # Check inter lies on lj or within limit of lj's endpoints
                lj_len = max(line_length(lj["start"], lj["end"]), 1.0)
                r_j = projection_ratio(inter, lj["start"], lj["end"])
                margin = limit / lj_len
                if r_j < -margin or r_j > 1.0 + margin:
                    continue
                if clip_polygon is not None and not point_in_polygon(inter, clip_polygon, include_boundary=True):
                    continue
                if dist < best_dist:
                    best_dist = dist
                    best_pt = inter
            if best_pt is not None and best_dist > 0.5:
                li[end_key] = round_point(best_pt)
                li["length"] = round(line_length(li["start"], li["end"]), 1)
    return updated


def _pair_raw_shear_wall_lines(
    raw_lines: list[dict[str, Any]],
    min_thickness: float = 120.0,
    max_thickness: float = 450.0,
) -> list[dict[str, Any]]:
    """Fallback pairing when shear walls are drawn as individual double lines instead of closed polylines."""
    segs = []
    for line in raw_lines or []:
        s, e = round_point(line["start"]), round_point(line["end"])
        L = line_length(s, e)
        if L < 100.0:
            continue
        d = normalize_direction(s, e)
        segs.append({"start": s, "end": e, "dir": d, "norm": normal_vector(d), "len": L})

    limbs = []
    used = set()
    segs.sort(key=lambda x: -x["len"])
    for i, a in enumerate(segs):
        if i in used:
            continue
        best_j = None
        best_ov = 0.0
        best_dist = 0.0
        a0, a1 = sorted([dot(a["start"], a["dir"]), dot(a["end"], a["dir"])])
        off_a = dot(a["start"], a["norm"])
        for j, b in enumerate(segs):
            if j == i or j in used:
                continue
            if abs(dot(a["dir"], b["dir"])) < PARALLEL_DOT_TOL:
                continue
            off_b = dot(b["start"], a["norm"])
            dist = abs(off_b - off_a)
            if dist < min_thickness - 5.0 or dist > max_thickness + 5.0:
                continue
            b0, b1 = sorted([dot(b["start"], a["dir"]), dot(b["end"], a["dir"])])
            ov = min(a1, b1) - max(a0, b0)
            if ov > max(150.0, best_ov):
                best_ov = ov
                best_j = j
                best_dist = dist
        if best_j is not None:
            b = segs[best_j]
            used.add(i)
            used.add(best_j)
            b0, b1 = sorted([dot(b["start"], a["dir"]), dot(b["end"], a["dir"])])
            ov0, ov1 = max(a0, b0), min(a1, b1)
            mid_off = (off_a + dot(b["start"], a["norm"])) * 0.5
            s = round_point([a["dir"][0] * ov0 + a["norm"][0] * mid_off, a["dir"][1] * ov0 + a["norm"][1] * mid_off])
            e = round_point([a["dir"][0] * ov1 + a["norm"][0] * mid_off, a["dir"][1] * ov1 + a["norm"][1] * mid_off])
            limbs.append(
                {
                    "start": s,
                    "end": e,
                    "thickness": _round_thickness(best_dist),
                    "direction": a["dir"],
                    "length": round(ov1 - ov0, 1),
                    "polygon_id": -1,
                }
            )
    return _merge_collinear_limbs(limbs)


def _deduplicate_shear_walls(limbs: list[dict[str, Any]], offset_tol: float = 25.0) -> list[dict[str, Any]]:
    """Deduplicate overlapping shear-wall centerlines (e.g., 0-S_WALL and AI-剪力墙 on the same sheet)."""
    if not limbs:
        return []
    ordered = sorted(limbs, key=lambda x: (-float(x["length"]), -float(x["thickness"])))
    kept: list[dict[str, Any]] = []
    for cand in ordered:
        d = cand["direction"]
        n = normal_vector(d)
        off_c = dot(cand["start"], n)
        c0, c1 = sorted([dot(cand["start"], d), dot(cand["end"], d)])
        duplicate = False
        for existing in kept:
            if abs(dot(d, existing["direction"])) < PARALLEL_DOT_TOL:
                continue
            off_e = dot(existing["start"], n)
            if abs(off_c - off_e) > offset_tol:
                continue
            e0, e1 = sorted([dot(existing["start"], d), dot(existing["end"], d)])
            ov = min(c1, e1) - max(c0, e0)
            if ov >= 0.75 * max(c1 - c0, 1.0):
                duplicate = True
                break
        if not duplicate:
            kept.append(cand)
    return kept


def _split_intersecting_shear_walls(limbs: list[dict[str, Any]], min_piece_len: float = 100.0) -> list[dict[str, Any]]:
    """Split shear-wall centerlines at T/+ intersections so all wall segments terminate at exact FE nodes."""
    if len(limbs) <= 1:
        return limbs
    split_pts = defaultdict(list)
    for i in range(len(limbs)):
        li = limbs[i]
        for j in range(i + 1, len(limbs)):
            lj = limbs[j]
            if abs(dot(li["direction"], lj["direction"])) > 0.95:
                continue
            inter = segment_intersection(li["start"], li["end"], lj["start"], lj["end"], tol=1e-4)
            if inter is not None:
                split_pts[i].append(inter)
                split_pts[j].append(inter)

    result = []
    for i, lb in enumerate(limbs):
        pts = [lb["start"], lb["end"]] + split_pts.get(i, [])
        d = lb["direction"]
        # Dedup & sort along direction
        uniq = []
        for p in sorted(pts, key=lambda pt: dot(pt, d)):
            if uniq and line_length(uniq[-1], p) <= 5.0:
                continue
            uniq.append(round_point(p))
        for a, b in zip(uniq, uniq[1:]):
            L = line_length(a, b)
            if L < min_piece_len:
                continue
            piece = dict(lb)
            piece["start"] = a
            piece["end"] = b
            piece["length"] = round(L, 1)
            result.append(piece)
    return result


def retrieve_shear_walls_and_columns(
    geometry: dict[str, Any],
    floor_prefix: str = "1F",
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage 1 entry point: retrieve shear-wall centerlines, outlines, support nodes, and RC columns."""
    p = params or {}
    min_thk = float(p.get("min_thickness_mm", 120.0))
    max_thk = float(p.get("max_thickness_mm", 450.0))
    min_wall_len = float(p.get("min_wall_length_mm", 350.0))
    junc_tol = float(p.get("junction_extend_tol_mm", 260.0))
    col_min_dim = float(p.get("column_min_dim_mm", 150.0))
    col_max_aspect = float(p.get("column_max_aspect_ratio", 4.0))
    col_max_dim = float(p.get("column_max_dim_mm", 2000.0))
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix)

    raw_sw_polys = list(geometry.get("shear_wall_polylines") or [])
    raw_sw_lines = list(geometry.get("shear_wall_lines") or [])
    explicit_columns = list(geometry.get("columns") or [])

    extracted_limbs: list[dict[str, Any]] = []
    wall_outlines: list[dict[str, Any]] = []
    extracted_columns: list[dict[str, Any]] = list(explicit_columns)

    for poly_idx, poly in enumerate(raw_sw_polys):
        pts = clean_polygon_vertices(poly.get("points") or [], tol=1.0)
        if len(pts) < 4 or not poly.get("closed", True):
            continue
        if polygon_area(pts) < 20000.0:
            continue
        # Check if rectangular pier with L/B < 4.0 -> Column, NOT shear wall
        col = _is_compact_column_rect(pts, max_aspect=col_max_aspect, max_dim=col_max_dim, min_dim=col_min_dim)
        if col is not None:
            col["source_layer"] = poly.get("layer", "")
            extracted_columns.append(col)
            continue

        limbs = decompose_shear_wall_polygon(
            pts,
            min_thickness=min_thk,
            max_thickness=max_thk,
            polygon_id=poly_idx,
            junction_extend_tol=junc_tol,
        )
        if limbs:
            wall_outlines.append({"polygon_id": poly_idx, "layer": poly.get("layer", ""), "points": pts})
            extracted_limbs.extend(limbs)
            # Also detect any enlarged end-columns (端柱, e.g. 600x600 / 500x800) fused at wall limb ends
            end_cols = extract_embedded_end_columns(
                pts,
                limbs,
                source_layer=poly.get("layer", ""),
                max_col_dim=1100.0,
            )
            if end_cols:
                extracted_columns.extend(end_cols)

    # Also pair raw lines on shear_wall layers if any weren't already covered by polylines
    if raw_sw_lines:
        extracted_limbs.extend(_pair_raw_shear_wall_lines(raw_sw_lines, min_thickness=min_thk, max_thickness=max_thk))

    # Deduplicate overlapping wall layers (e.g. 0-S_WALL vs AI-剪力墙) and close inter-polygon junctions
    deduped = _deduplicate_shear_walls(extracted_limbs, offset_tol=25.0)
    deduped = _close_junctions_in_group(deduped, max_extend=junc_tol * 0.75, clip_polygon=None)
    deduped = _merge_collinear_limbs(deduped, offset_tol=15.0, gap_tol=30.0)
    split_walls = _split_intersecting_shear_walls(deduped, min_piece_len=100.0)

    # Keep any wall >= min_wall_len, OR any connected flange/return stub (>= 150mm) attached to another wall
    def _pt_key(pt):
        return (round(float(pt[0]) / 15.0), round(float(pt[1]) / 15.0))

    endpoint_deg = defaultdict(int)
    for w in split_walls:
        endpoint_deg[_pt_key(w["start"])] += 1
        endpoint_deg[_pt_key(w["end"])] += 1

    filtered_walls = [
        w
        for w in split_walls
        if float(w["length"]) >= min_wall_len
        or (
            float(w["length"]) >= 150.0
            and (endpoint_deg[_pt_key(w["start"])] >= 2 or endpoint_deg[_pt_key(w["end"])] >= 2)
        )
        or len(split_walls) <= 4
    ]
    if not filtered_walls:
        filtered_walls = split_walls

    # Promote any completely isolated single-limb wall with L/B < column_max_aspect (< 4.0) to a Column
    # (connected L/T/U/C shear-wall limbs stay part of their shear-wall assembly).
    def _is_connected_wall(idx_w: int) -> bool:
        wa = filtered_walls[idx_w]
        for idx_o, wb in enumerate(filtered_walls):
            if idx_o == idx_w:
                continue
            for pa in (wa["start"], wa["end"]):
                if point_on_segment(pa, wb["start"], wb["end"], tol=30.0):
                    return True
                if line_length(pa, wb["start"]) <= 30.0 or line_length(pa, wb["end"]) <= 30.0:
                    return True
        return False

    kept_walls: list[dict[str, Any]] = []
    for idx_w, w in enumerate(filtered_walls):
        w_len = float(w["length"])
        w_thk = float(w["thickness"])
        if (not _is_connected_wall(idx_w)) and w_thk >= col_min_dim and (w_len / max(w_thk, 1.0)) < col_max_aspect and w_len <= col_max_dim:
            d = normalize_direction(w["start"], w["end"])
            n = normal_vector(d)
            half_t = 0.5 * w_thk
            s, e = w["start"], w["end"]
            outline = [
                round_point([s[0] - n[0] * half_t, s[1] - n[1] * half_t]),
                round_point([e[0] - n[0] * half_t, e[1] - n[1] * half_t]),
                round_point([e[0] + n[0] * half_t, e[1] + n[1] * half_t]),
                round_point([s[0] + n[0] * half_t, s[1] + n[1] * half_t]),
            ]
            c = midpoint(s, e)
            if abs(d[0]) >= 0.99 or abs(d[1]) >= 0.99:
                xs = [p[0] for p in outline]
                ys = [p[1] for p in outline]
                cw, ch = round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)
            else:
                cw, ch = round(w_len, 1), round(w_thk, 1)
            extracted_columns.append(
                {
                    "outline": outline,
                    "center": c,
                    "actual_center": c,
                    "ecc_x": 0.0,
                    "ecc_y": 0.0,
                    "width": cw,
                    "height": ch,
                    "promoted_from_short_wall": True,
                }
            )
            continue
        kept_walls.append(w)
    filtered_walls = [w for w in kept_walls if line_length(w["start"], w["end"]) >= 100.0]

    # E1: Promote short thick stair/core limbs (L <= 1000mm, T >= 400mm, L/T <= 2.0, e.g. Q450x800) to RC columns.
    # Never touches thin doorway stubs (T = 200mm < 400mm).
    if bool(p.get("promote_short_thick_limb_as_column", True)):
        stl_max_len = float(p.get("short_thick_limb_max_len_mm", 1000.0))
        stl_min_thk = float(p.get("short_thick_limb_min_thk_mm", 400.0))
        stl_max_ratio = float(p.get("short_thick_limb_max_ratio", 2.0))
        remaining_walls: list[dict[str, Any]] = []
        promoted_limbs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for w in filtered_walls:
            w_len = float(w["length"])
            w_thk = float(w["thickness"])
            if w_len <= stl_max_len and w_thk >= stl_min_thk and (w_len / max(w_thk, 1.0)) <= stl_max_ratio:
                d = normalize_direction(w["start"], w["end"])
                n = normal_vector(d)
                half_t = 0.5 * w_thk
                s, e = w["start"], w["end"]
                outline = [
                    round_point([s[0] - n[0] * half_t, s[1] - n[1] * half_t]),
                    round_point([e[0] - n[0] * half_t, e[1] - n[1] * half_t]),
                    round_point([e[0] + n[0] * half_t, e[1] + n[1] * half_t]),
                    round_point([s[0] + n[0] * half_t, s[1] + n[1] * half_t]),
                ]
                c = midpoint(s, e)
                if abs(d[0]) >= 0.99 or abs(d[1]) >= 0.99:
                    xs = [pt[0] for pt in outline]
                    ys = [pt[1] for pt in outline]
                    cw, ch = round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)
                else:
                    cw, ch = round(w_len, 1), round(w_thk, 1)
                col_rec = {
                    "outline": outline,
                    "center": c,
                    "actual_center": c,
                    "ecc_x": 0.0,
                    "ecc_y": 0.0,
                    "width": cw,
                    "height": ch,
                    "is_end_column": True,
                    "promoted_from_short_thick_limb": True,
                }
                extracted_columns.append(col_rec)
                promoted_limbs.append((w, col_rec))
            else:
                remaining_walls.append(w)
        # Re-anchor any purely collinear neighbor wall endpoint directly onto the promoted column center
        for pw, col_rec in promoted_limbs:
            cc = col_rec["center"]
            for rw in remaining_walls:
                for ek, ok in (("start", "end"), ("end", "start")):
                    if line_length(rw[ek], pw["start"]) <= 35.0 or line_length(rw[ek], pw["end"]) <= 35.0:
                        if line_length(rw[ok], cc) >= 100.0:
                            old_d = unit_vector(rw[ok], rw[ek])
                            new_d = unit_vector(rw[ok], cc)
                            if abs(dot(old_d, new_d)) >= 0.99:
                                rw[ek] = round_point(cc)
                                rw["length"] = round(line_length(rw["start"], rw["end"]), 1)
        filtered_walls = remaining_walls

    # Optional: snap wall ends along their own axis onto nearby column centres / grid axes, so that
    # beams framing into a wall end terminate on the column/grid node and stay orthogonal.
    snap_col = float(p.get("wall_end_column_snap_mm", 0.0))
    snap_axis = float(p.get("wall_end_axis_snap_mm", 0.0))
    snap_grid = float(p.get("wall_end_grid_snap_mm", 0.0))
    if (snap_col > 0 or snap_axis > 0 or snap_grid > 0) and filtered_walls:
        col_centers = [c["center"] for c in extracted_columns]
        col_xs = sorted({round(float(c[0]), 1) for c in col_centers})
        col_ys = sorted({round(float(c[1]), 1) for c in col_centers})
        axis_segs = []
        for ax in geometry.get("axes") or []:
            s, e = ax["start"], ax["end"]
            if abs(e[0] - s[0]) <= 1.0:          # vertical axis
                axis_segs.append(("v", s[0], min(s[1], e[1]), max(s[1], e[1])))
            elif abs(e[1] - s[1]) <= 1.0:        # horizontal axis
                axis_segs.append(("h", s[1], min(s[0], e[0]), max(s[0], e[0])))

        for w in filtered_walls:
            vertical = abs(w["end"][0] - w["start"][0]) <= abs(w["end"][1] - w["start"][1])
            for key in ("start", "end"):
                pt = w[key]
                cur = pt[1] if vertical else pt[0]
                best = None

                def _offer(delta, target, limit):
                    nonlocal best
                    if delta <= limit and (best is None or delta < best[0]):
                        best = (delta, target)

                for cc in col_centers:
                    if math.hypot(pt[0] - cc[0], pt[1] - cc[1]) <= snap_col:
                        _offer(abs((cc[1] if vertical else cc[0]) - cur), (cc[1] if vertical else cc[0]), snap_col)
                if snap_grid > 0:
                    for coord in (col_ys if vertical else col_xs):
                        _offer(abs(coord - cur), coord, snap_grid)
                if snap_axis > 0:
                    for kind, coord, lo, hi in axis_segs:
                        if vertical and kind != "h":
                            continue
                        if (not vertical) and kind != "v":
                            continue
                        if not (lo - 1.0 <= (pt[1] if vertical else pt[0]) <= hi + 1.0):
                            continue
                        _offer(abs(coord - cur), coord, snap_axis)

                if best and best[0] > 1.0:
                    cand_pt = [pt[0], round(best[1], 3)] if vertical else [round(best[1], 3), pt[1]]
                    other_pt = w["end"] if key == "start" else w["start"]
                    if line_length(cand_pt, other_pt) >= 100.0:
                        w[key] = cand_pt
                        w["start"], w["end"] = sorted([w["start"], w["end"]], key=(lambda q: q[1]) if vertical else (lambda q: q[0]))
                        w["length"] = round(line_length(w["start"], w["end"]), 3)
                        w["centerline"] = [w["start"], w["end"]]

    filtered_walls = [w for w in filtered_walls if line_length(w["start"], w["end"]) >= 100.0]
    filtered_walls.sort(key=lambda w: (round(w["start"][0], 1), round(w["start"][1], 1), round(w["end"][0], 1)))
    shear_walls: list[dict[str, Any]] = []
    for idx, w in enumerate(filtered_walls, start=1):
        sw_id = build_member_id(prefix, "SW", idx)
        thk = int(round(float(w["thickness"])))
        shear_walls.append(
            {
                "id": sw_id,
                "element_type": "shear_wall",
                "start": w["start"],
                "end": w["end"],
                "centerline": [w["start"], w["end"]],
                "length": round(line_length(w["start"], w["end"]), 1),
                "thickness": thk,
                "direction": normalize_direction(w["start"], w["end"]),
                "angle_deg": axis_angle_deg(w["start"], w["end"]),
                "section": {"thickness": thk, "label": f"Q{thk}"},
            }
        )

    # Deduplicate columns by center (within 50mm)
    dedup_cols: list[dict[str, Any]] = []
    for col in extracted_columns:
        c = col.get("center") or col.get("actual_center")
        if not c:
            continue
        if any(line_length(c, existing["center"]) <= 50.0 for existing in dedup_cols):
            continue
        rec = dict(col)
        rec["center"] = round_point(c)
        rec["actual_center"] = round_point(col.get("actual_center") or c)
        dedup_cols.append(rec)
    dedup_cols.sort(key=lambda c: (round(c["center"][0], 1), round(c["center"][1], 1)))
    for idx, col in enumerate(dedup_cols, start=1):
        col["id"] = f"C{idx:03d}"

    support_nodes = extract_wall_support_nodes(shear_walls, dedup_cols)
    return {
        "shear_walls": shear_walls,
        "shear_wall_outlines": wall_outlines,
        "columns": dedup_cols,
        "support_nodes": support_nodes,
    }


def extract_wall_support_nodes(
    shear_walls: list[dict[str, Any]],
    columns: list[dict[str, Any]],
    merge_tol: float = 20.0,
) -> list[dict[str, Any]]:
    """Build unified structural vertical support nodes (wall free ends, wall L/T corners, and RC columns)."""
    nodes: list[dict[str, Any]] = []

    def get_or_create(pt):
        for nd in nodes:
            if line_length(nd["point"], pt) <= merge_tol:
                return nd
        nd = {
            "id": f"SN{len(nodes) + 1:03d}",
            "point": round_point(pt),
            "kind": "wall_end",
            "wall_ids": [],
            "column_ids": [],
            "incident_wall_angles": [],
            "max_wall_thickness": 0,
        }
        nodes.append(nd)
        return nd

    for sw in shear_walls:
        s, e = sw["start"], sw["end"]
        ang_se = math.degrees(math.atan2(e[1] - s[1], e[0] - s[0])) % 360.0
        ang_es = (ang_se + 180.0) % 360.0
        for pt, out_ang in ((s, ang_se), (e, ang_es)):
            nd = get_or_create(pt)
            if sw["id"] not in nd["wall_ids"]:
                nd["wall_ids"].append(sw["id"])
            nd["incident_wall_angles"].append(round(out_ang, 2))
            nd["max_wall_thickness"] = max(nd["max_wall_thickness"], int(sw.get("thickness") or 200))

    for col in columns:
        nd = get_or_create(col["center"])
        nd["column_ids"].append(col["id"])
        w_col = float(col.get("width") or 400.0)
        h_col = float(col.get("height") or 400.0)
        nd["col_max_dim"] = max(float(nd.get("col_max_dim", 0.0)), max(w_col, h_col))
        nd["support_half_width"] = max(float(nd.get("support_half_width", 0.0)), 0.5 * max(w_col, h_col))
        nd["max_wall_thickness"] = max(nd["max_wall_thickness"], int(min(w_col, h_col)))

    for nd in nodes:
        if "support_half_width" not in nd:
            nd["support_half_width"] = 0.5 * float(nd.get("max_wall_thickness") or 200.0)
        if nd["column_ids"] and not nd["wall_ids"]:
            nd["kind"] = "column"
        elif len(nd["wall_ids"]) >= 2:
            nd["kind"] = "wall_junction"
        else:
            nd["kind"] = "wall_end"
    return nodes


def generate_shear_wall_axes(
    shear_walls: list[dict[str, Any]],
    existing_axes: list[dict[str, Any]] | None = None,
    columns: list[dict[str, Any]] | None = None,
    merge_offset_tol: float = 60.0,
    existing_axis_tol: float = 120.0,
    min_wall_cluster_len: float = 400.0,
    extend_margin: float = 400.0,
) -> list[dict[str, Any]]:
    """Generate structural grid axes along shear-wall centerlines so walls & columns share unified axes.

    Collinear shear walls are clustered into structural wall axes (SWAX-###) that span all collinear
    walls and aligned columns/walls along that track (clamped to the overall plan extent). Any wall
    track already covered by an architectural axis within existing_axis_tol is skipped to avoid
    duplicating grid lines.
    """
    if not shear_walls:
        return []

    # Overall structural extent from axes + shear walls + columns
    all_pts: list[list[float]] = []
    for ax in existing_axes or []:
        all_pts.append(ax["start"])
        all_pts.append(ax["end"])
    for sw in shear_walls:
        all_pts.append(sw["start"])
        all_pts.append(sw["end"])
    for col in columns or []:
        c = col.get("center")
        if c:
            all_pts.append(c)

    # Cluster collinear shear-wall limbs by (direction, normal offset)
    clusters: list[dict[str, Any]] = []
    for sw in sorted(shear_walls, key=lambda w: -float(w.get("length") or 0.0)):
        d = normalize_direction(sw["start"], sw["end"])
        n = normal_vector(d)
        off = dot(sw["start"], n)
        matched = None
        for cl in clusters:
            if abs(dot(d, cl["dir"])) < PARALLEL_DOT_TOL:
                continue
            if abs(dot(sw["start"], cl["norm"]) - cl["off"]) <= merge_offset_tol:
                matched = cl
                break
        if matched is None:
            clusters.append(
                {
                    "dir": d,
                    "norm": n,
                    "off": off,
                    "weight": float(sw.get("length") or 1.0),
                    "walls": [sw],
                }
            )
        else:
            w_len = float(sw.get("length") or 1.0)
            new_w = matched["weight"] + w_len
            matched["off"] = (matched["off"] * matched["weight"] + dot(sw["start"], matched["norm"]) * w_len) / new_w
            matched["weight"] = new_w
            matched["walls"].append(sw)

    # Precompute existing architectural axis tracks
    arch_tracks = []
    for ax in existing_axes or []:
        ad = normalize_direction(ax["start"], ax["end"])
        an = normal_vector(ad)
        arch_tracks.append({"dir": ad, "norm": an, "off": dot(ax["start"], an)})

    wall_axes: list[dict[str, Any]] = []
    for cl in clusters:
        if cl["weight"] < min_wall_cluster_len:
            continue
        d = cl["dir"]
        n = cl["norm"]
        off = cl["off"]
        # Skip if an architectural axis already lies along this exact wall track
        sample_pt = [n[0] * off, n[1] * off]
        if any(
            abs(dot(d, tr["dir"])) >= PARALLEL_DOT_TOL and abs(dot(sample_pt, tr["norm"]) - tr["off"]) <= existing_axis_tol
            for tr in arch_tracks
        ):
            continue
        # Span along d: cover all walls in this cluster + any aligned columns/other walls near this line
        projs = [dot(p, d) for sw in cl["walls"] for p in (sw["start"], sw["end"])]
        for col in columns or []:
            c = col.get("center")
            if c and abs(dot(c, n) - off) <= max(350.0, 0.5 * max(float(col.get("width") or 400.0), float(col.get("height") or 400.0)) + 150.0):
                projs.append(dot(c, d))
        for sw in shear_walls:
            for p in (sw["start"], sw["end"]):
                if abs(dot(p, n) - off) <= 350.0:
                    projs.append(dot(p, d))
        if all_pts:
            # Also extend to the overall orthogonal plan bounds if walls + columns align across the bay
            min_plan = min(dot(p, d) for p in all_pts)
            max_plan = max(dot(p, d) for p in all_pts)
            p0 = max(min_plan, min(projs) - extend_margin)
            p1 = min(max_plan, max(projs) + extend_margin)
        else:
            p0, p1 = min(projs) - extend_margin, max(projs) + extend_margin
        if p1 - p0 < 600.0:
            continue
        start = round_point([d[0] * p0 + n[0] * off, d[1] * p0 + n[1] * off])
        end = round_point([d[0] * p1 + n[0] * off, d[1] * p1 + n[1] * off])
        wall_axes.append(
            {
                "id": f"SWAX-{len(wall_axes) + 1:03d}",
                "source": "shear_wall_axis",
                "start": start,
                "end": end,
                "length": round(line_length(start, end), 1),
                "angle_deg": axis_angle_deg(start, end),
                "wall_ids": [sw["id"] for sw in cl["walls"]],
            }
        )
    return wall_axes


def classify_shear_wall_assemblies(
    shear_walls: list[dict[str, Any]],
    columns: list[dict[str, Any]] | None = None,
    junction_tol: float = 35.0,
) -> list[dict[str, Any]]:
    """Group connected shear-wall limbs into structural assemblies (I / L / T / U / Z / + / core) and link end-columns.

    Annotates each limb in `shear_walls` with `assembly_id` and `assembly_shape`, and each linked end-column
    in `columns` with `assembly_id`.
    """
    if not shear_walls:
        return []

    n = len(shear_walls)
    adj: dict[int, set[int]] = defaultdict(set)
    for i in range(n):
        wi = shear_walls[i]
        for j in range(i + 1, n):
            wj = shear_walls[j]
            connected = False
            for pi in (wi["start"], wi["end"]):
                if line_length(pi, wj["start"]) <= junction_tol or line_length(pi, wj["end"]) <= junction_tol:
                    connected = True
                    break
                if point_on_segment(pi, wj["start"], wj["end"], tol=junction_tol):
                    connected = True
                    break
            if not connected:
                for pj in (wj["start"], wj["end"]):
                    if point_on_segment(pj, wi["start"], wi["end"], tol=junction_tol):
                        connected = True
                        break
            if connected:
                adj[i].add(j)
                adj[j].add(i)

    visited = [False] * n
    assemblies: list[dict[str, Any]] = []
    col_by_id = {c["id"]: c for c in (columns or [])}

    for start_idx in range(n):
        if visited[start_idx]:
            continue
        comp_indices = []
        stack = [start_idx]
        visited[start_idx] = True
        while stack:
            cur = stack.pop()
            comp_indices.append(cur)
            for nb in sorted(adj[cur]):
                if not visited[nb]:
                    visited[nb] = True
                    stack.append(nb)
        comp_indices.sort()
        limbs = [shear_walls[i] for i in comp_indices]

        # Cluster endpoint nodes within junction_tol to classify corners, T-junctions, and +-crossings
        node_clusters: list[dict[str, Any]] = []
        for lb in limbs:
            for end_key, other_key in (("start", "end"), ("end", "start")):
                pt = lb[end_key]
                out_u = unit_vector(pt, lb[other_key])
                matched = None
                for nc in node_clusters:
                    if line_length(nc["point"], pt) <= junction_tol:
                        matched = nc
                        break
                if matched is None:
                    node_clusters.append({"point": round_point(pt), "limbs": [lb["id"]], "dirs": [out_u]})
                else:
                    matched["limbs"].append(lb["id"])
                    matched["dirs"].append(out_u)

        l_corners = []
        t_junctions = []
        cross_junctions = []
        for nc in node_clusters:
            deg = len(nc["limbs"])
            if deg == 2:
                if abs(dot(nc["dirs"][0], nc["dirs"][1])) < 0.85:
                    l_corners.append(nc)
            elif deg == 3:
                # 3 limbs at one node (typically 2 collinear + 1 perpendicular = T-junction)
                t_junctions.append(nc)
            elif deg >= 4:
                cross_junctions.append(nc)

        # Also detect T-junction where a limb endpoint meets the interior of another limb in this component
        for lb in limbs:
            for pt in (lb["start"], lb["end"]):
                if any(line_length(pt, j["point"]) <= junction_tol for j in t_junctions + cross_junctions):
                    continue
                for other in limbs:
                    if other["id"] == lb["id"]:
                        continue
                    if (
                        point_on_segment(pt, other["start"], other["end"], tol=junction_tol)
                        and line_length(pt, other["start"]) > junction_tol
                        and line_length(pt, other["end"]) > junction_tol
                        and abs(dot(lb["direction"], other["direction"])) < 0.85
                    ):
                        t_junctions.append({"point": round_point(pt), "limbs": [lb["id"], other["id"]], "dirs": []})
                        break

        # Count distinct collinear tracks (conceptual wall arms)
        arm_tracks = []
        for lb in limbs:
            d = lb["direction"]
            nv = normal_vector(d)
            off = dot(lb["start"], nv)
            if not any(abs(dot(d, tr[0])) >= 0.96 and abs(dot(lb["start"], tr[1]) - tr[2]) <= 40.0 for tr in arm_tracks):
                arm_tracks.append((d, nv, off))
        arm_count = len(arm_tracks)

        if cross_junctions and arm_count == 2 and not l_corners:
            shape = "+"
        elif t_junctions and not l_corners and arm_count == 2:
            shape = "T"
        elif t_junctions and l_corners:
            shape = "T" if arm_count <= 3 else "core"
        elif l_corners and not t_junctions:
            if len(l_corners) == 1 and arm_count == 2:
                shape = "L"
            elif len(l_corners) == 2 and arm_count == 3:
                # Distinguish U-shape (both legs on same side of middle web) vs Z-shape (opposite sides)
                # Find the shared web limb whose endpoints are the two L-corners
                web = None
                for lb in limbs:
                    if (
                        line_length(lb["start"], l_corners[0]["point"]) <= junction_tol
                        and line_length(lb["end"], l_corners[1]["point"]) <= junction_tol
                    ) or (
                        line_length(lb["end"], l_corners[0]["point"]) <= junction_tol
                        and line_length(lb["start"], l_corners[1]["point"]) <= junction_tol
                    ):
                        web = lb
                        break
                if web is not None:
                    wn = normal_vector(web["direction"])
                    leg_sides = []
                    for lb in limbs:
                        if lb["id"] == web["id"]:
                            continue
                        mid_off = dot([midpoint(lb["start"], lb["end"])[0] - web["start"][0], midpoint(lb["start"], lb["end"])[1] - web["start"][1]], wn)
                        leg_sides.append(1 if mid_off >= 0 else -1)
                    shape = "U" if (len(leg_sides) >= 2 and leg_sides[0] == leg_sides[1]) else "Z"
                else:
                    shape = "U"
            else:
                shape = "core"
        elif arm_count == 1:
            shape = "I"
        else:
            shape = "core"

        end_col_ids: list[str] = []
        for lb in limbs:
            for cid in lb.get("end_column_ids") or []:
                if cid not in end_col_ids:
                    end_col_ids.append(cid)

        asm_id = f"SWA-{len(assemblies) + 1:03d}"
        for lb in limbs:
            lb["assembly_id"] = asm_id
            lb["assembly_shape"] = shape
        for cid in end_col_ids:
            if cid in col_by_id:
                col_by_id[cid]["assembly_id"] = asm_id

        assemblies.append(
            {
                "id": asm_id,
                "shape_type": shape,
                "has_end_column": len(end_col_ids) > 0,
                "limb_ids": [lb["id"] for lb in limbs],
                "end_column_ids": end_col_ids,
                "total_length_mm": round(sum(float(lb.get("length") or 0.0) for lb in limbs), 1),
                "max_thickness_mm": max(int(lb.get("thickness") or 200) for lb in limbs),
                "junction_points": [j["point"] for j in (l_corners + t_junctions + cross_junctions)],
            }
        )
    return assemblies


HABITABLE_ROOM_KEYWORDS = (
    "卧室", "主卧", "次卧", "客厅", "起居", "餐厅", "厨房", "卫生间", "阳台",
    "衣帽间", "前室", "电梯厅", "门厅", "走道", "走廊", "玄关", "书房", "设备平台",
)
SHAFT_ROOM_KEYWORDS = ("电梯井", "电井", "强电井", "弱电井", "水井", "暖井", "风井", "排烟井", "管井", "烟道", "中庭", "上空", "挑空", "洞口", "采光井")


def detect_core_shaft_openings(
    shear_walls: list[dict[str, Any]],
    link_beams: list[dict[str, Any]],
    room_texts: list[dict[str, Any]] | None = None,
    existing_openings: list[dict[str, Any]] | None = None,
    stair_regions: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Detect elevator/core-wall shaft pockets enclosed by >= 60% shear walls + coupling beams.

    Runs right after Stage 2.1 (link beams) and BEFORE Stage 2.2 (main beams) so main beams never cut
    across elevator shafts inside concrete core walls.
    """
    from slab_topology import build_slabs_from_supports
    from geometry_utils import estimate_polygon_overlap_ratio

    if not shear_walls:
        return []
    faces = build_slabs_from_supports(list(shear_walls) + list(link_beams))
    detected: list[dict[str, Any]] = []
    for face in faces:
        poly = face["polygon"]
        area = float(face["area"])
        short_s = float(face["short_span"])
        long_s = float(face["long_span"])
        # Typical elevator / core shaft pocket: 0.8 m^2 .. 12 m^2, spans 800..4200 mm
        if area < 800_000.0 or area > 12_000_000.0:
            continue
        if short_s < 750.0 or short_s > 3600.0 or long_s > 4200.0:
            continue
        # Skip if already covered by a stair or explicit opening
        if any(
            estimate_polygon_overlap_ratio(poly, reg["polygon"]) >= 0.5
            for reg in (existing_openings or []) + (stair_regions or [])
            if len(reg.get("polygon") or []) >= 3
        ):
            continue
        # Check room text inside pocket: skip habitable rooms, boost explicit shaft labels
        texts_inside = [
            rt["text"]
            for rt in (room_texts or [])
            if point_in_polygon(rt["point"], poly, include_boundary=False)
        ]
        if any(any(hk in t for hk in HABITABLE_ROOM_KEYWORDS) for t in texts_inside):
            continue
        explicit_shaft_text = any(any(sk in t for sk in SHAFT_ROOM_KEYWORDS) for t in texts_inside)

        # Measure fraction of perimeter lying directly on structural shear walls
        total_perim = 0.0
        wall_perim = 0.0
        n = len(poly)
        for i in range(n):
            p1, p2 = poly[i], poly[(i + 1) % n]
            elen = line_length(p1, p2)
            total_perim += elen
            emid = midpoint(p1, p2)
            if any(point_on_segment(emid, sw["start"], sw["end"], tol=30.0) for sw in shear_walls):
                wall_perim += elen
        wall_ratio = wall_perim / max(total_perim, 1.0)
        if wall_ratio >= 0.60 or (explicit_shaft_text and wall_ratio >= 0.40):
            detected.append(
                {
                    "polygon": poly,
                    "center": face["center"],
                    "area": round(area, 1),
                    "source": "shear_wall_core_shaft",
                    "wall_perimeter_ratio": round(wall_ratio, 3),
                }
            )
    return detected
