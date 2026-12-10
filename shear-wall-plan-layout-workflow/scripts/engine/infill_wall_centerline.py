# -*- coding: utf-8 -*-
"""Stage 5: Non-structural infill/partition wall centerlines for shear-wall structures.

Extracts infill wall centerlines from both closed polylines (e.g. 0-AE-WALL) and raw double-line pairs
(e.g. 建-结构-砌体 / AI-墙线), bridges collinear segments across door/window openings, and removes
segments already occupied by structural shear walls.
"""

from __future__ import annotations

import math
from typing import Any

from geometry_utils import (
    clean_polygon_vertices,
    dot,
    line_length,
    midpoint,
    normal_vector,
    normalize_direction,
    point_in_polygon,
    round_point,
    signed_polygon_area,
    unit_vector,
)

MIN_WALL_THICKNESS = 80.0
MAX_WALL_THICKNESS = 320.0
PARALLEL_DOT_TOL = 0.992
BRIDGE_MAX_SPAN = 2300.0
BRIDGE_TRACK_TOL = 80.0


def _extract_centerlines_from_wall_polylines(polylines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fast & accurate extraction when infill walls are closed polylines (like 0-AE-WALL)."""
    centerlines = []
    for poly in polylines or []:
        pts = clean_polygon_vertices(poly.get("points") or [], tol=1.0)
        if len(pts) < 4 or not poly.get("closed", True):
            continue
        if signed_polygon_area(pts) < 0:
            pts = list(reversed(pts))
        n = len(pts)
        edges = []
        for i in range(n):
            p1, p2 = pts[i], pts[(i + 1) % n]
            L = line_length(p1, p2)
            if L <= 10.0:
                continue
            u = unit_vector(p1, p2)
            edges.append({"p1": p1, "p2": p2, "u": u, "n_in": [-u[1], u[0]], "len": L})

        for i in range(len(edges)):
            ea = edges[i]
            for j in range(i + 1, len(edges)):
                eb = edges[j]
                if dot(ea["u"], eb["u"]) > -PARALLEL_DOT_TOL:
                    continue
                dist = dot([eb["p1"][0] - ea["p1"][0], eb["p1"][1] - ea["p1"][1]], ea["n_in"])
                if dist < MIN_WALL_THICKNESS - 5.0 or dist > MAX_WALL_THICKNESS + 5.0:
                    continue
                axis = normalize_direction(ea["u"])
                a0, a1 = sorted([dot(ea["p1"], axis), dot(ea["p2"], axis)])
                b0, b1 = sorted([dot(eb["p1"], axis), dot(eb["p2"], axis)])
                ov0, ov1 = max(a0, b0), min(a1, b1)
                if ov1 - ov0 < 120.0:
                    continue
                norm = normal_vector(axis)
                mid_off = (dot(ea["p1"], norm) + dot(eb["p1"], norm)) * 0.5
                s = round_point([axis[0] * ov0 + norm[0] * mid_off, axis[1] * ov0 + norm[1] * mid_off])
                e = round_point([axis[0] * ov1 + norm[0] * mid_off, axis[1] * ov1 + norm[1] * mid_off])
                if not point_in_polygon(midpoint(s, e), pts, include_boundary=False):
                    continue
                centerlines.append(
                    {
                        "start": s,
                        "end": e,
                        "thickness": round(dist, 1),
                        "direction": axis,
                    }
                )
    return centerlines


def _extract_centerlines_from_wall_lines(raw_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pair opposite parallel raw lines into infill wall centerlines."""
    segs = []
    for line in raw_lines or []:
        s, e = round_point(line["start"]), round_point(line["end"])
        L = line_length(s, e)
        if L < 80.0:
            continue
        d = normalize_direction(s, e)
        segs.append({"start": s, "end": e, "dir": d, "norm": normal_vector(d), "len": L})

    segs.sort(key=lambda x: -x["len"])
    used = set()
    centerlines = []
    for i, a in enumerate(segs):
        if i in used:
            continue
        a0, a1 = sorted([dot(a["start"], a["dir"]), dot(a["end"], a["dir"])])
        off_a = dot(a["start"], a["norm"])
        best = None
        for j, b in enumerate(segs):
            if j == i or j in used:
                continue
            if abs(dot(a["dir"], b["dir"])) < PARALLEL_DOT_TOL:
                continue
            off_b = dot(b["start"], a["norm"])
            dist = abs(off_b - off_a)
            if dist < MIN_WALL_THICKNESS - 5.0 or dist > MAX_WALL_THICKNESS + 5.0:
                continue
            b0, b1 = sorted([dot(b["start"], a["dir"]), dot(b["end"], a["dir"])])
            ov = min(a1, b1) - max(a0, b0)
            if ov >= 150.0 and (best is None or ov > best[0]):
                best = (ov, j, dist, max(a0, b0), min(a1, b1), (off_a + off_b) * 0.5)
        if best is not None:
            _, j, dist, ov0, ov1, mid_off = best
            used.add(i)
            used.add(j)
            s = round_point([a["dir"][0] * ov0 + a["norm"][0] * mid_off, a["dir"][1] * ov0 + a["norm"][1] * mid_off])
            e = round_point([a["dir"][0] * ov1 + a["norm"][0] * mid_off, a["dir"][1] * ov1 + a["norm"][1] * mid_off])
            centerlines.append({"start": s, "end": e, "thickness": round(dist, 1), "direction": a["dir"]})
    return centerlines


def _merge_collinear_centerlines(
    centerlines: list[dict[str, Any]],
    offset_tol: float = 20.0,
    gap_tol: float = 250.0,
) -> list[dict[str, Any]]:
    if not centerlines:
        return []
    merged = list(centerlines)
    changed = True
    while changed:
        changed = False
        used = [False] * len(merged)
        nxt = []
        for i in range(len(merged)):
            if used[i]:
                continue
            grp = [merged[i]]
            used[i] = True
            d = merged[i]["direction"]
            n = normal_vector(d)
            off = dot(merged[i]["start"], n)
            for j in range(i + 1, len(merged)):
                if used[j]:
                    continue
                if abs(dot(d, merged[j]["direction"])) < PARALLEL_DOT_TOL:
                    continue
                if abs(dot(merged[j]["start"], n) - off) > offset_tol:
                    continue
                projs_g = [dot(p, d) for g in grp for p in (g["start"], g["end"])]
                a0, a1 = min(projs_g), max(projs_g)
                b0, b1 = sorted([dot(merged[j]["start"], d), dot(merged[j]["end"], d)])
                if b0 <= a1 + gap_tol and a0 <= b1 + gap_tol:
                    grp.append(merged[j])
                    used[j] = True
                    changed = True
            if len(grp) == 1:
                nxt.append(grp[0])
            else:
                projs = [dot(p, d) for g in grp for p in (g["start"], g["end"])]
                p0, p1 = min(projs), max(projs)
                tot = sum(max(line_length(g["start"], g["end"]), 1.0) for g in grp)
                avg_off = sum(dot(g["start"], n) * max(line_length(g["start"], g["end"]), 1.0) for g in grp) / tot
                avg_thk = sum(float(g["thickness"]) * max(line_length(g["start"], g["end"]), 1.0) for g in grp) / tot
                s = round_point([d[0] * p0 + n[0] * avg_off, d[1] * p0 + n[1] * avg_off])
                e = round_point([d[0] * p1 + n[0] * avg_off, d[1] * p1 + n[1] * avg_off])
                nxt.append({"start": s, "end": e, "thickness": round(avg_thk, 1), "direction": d})
        merged = nxt
    return merged


def _bridge_across_openings(
    centerlines: list[dict[str, Any]],
    door_window_segments: list[dict[str, Any]],
    max_bridge_span: float = BRIDGE_MAX_SPAN,
) -> list[dict[str, Any]]:
    """Iteratively bridge collinear infill wall centerlines separated by a door or window opening."""
    if len(centerlines) <= 1 or not door_window_segments:
        return centerlines
    cur = list(centerlines)
    for _ in range(5):
        changed = False
        used = [False] * len(cur)
        nxt = []
        for i in range(len(cur)):
            if used[i]:
                continue
            a = cur[i]
            d = a["direction"]
            n = normal_vector(d)
            off_a = dot(a["start"], n)
            a0, a1 = sorted([dot(a["start"], d), dot(a["end"], d)])
            merged_any = False
            for j in range(i + 1, len(cur)):
                if used[j]:
                    continue
                b = cur[j]
                if abs(dot(d, b["direction"])) < PARALLEL_DOT_TOL:
                    continue
                if abs(dot(b["start"], n) - off_a) > 35.0:
                    continue
                b0, b1 = sorted([dot(b["start"], d), dot(b["end"], d)])
                gap_start = min(a1, b1)
                gap_end = max(a0, b0)
                gap = gap_end - gap_start
                if gap <= 10.0 or gap > max_bridge_span:
                    continue
                # Verify a door/window entity exists in the gap
                has_dw = False
                for dw in door_window_segments:
                    m = midpoint(dw["start"], dw["end"])
                    if abs(dot(m, n) - off_a) <= BRIDGE_TRACK_TOL + 80.0:
                        mp = dot(m, d)
                        if gap_start - 120.0 <= mp <= gap_end + 120.0:
                            has_dw = True
                            break
                if has_dw:
                    p0, p1 = min(a0, b0), max(a1, b1)
                    avg_off = (off_a + dot(b["start"], n)) * 0.5
                    s = round_point([d[0] * p0 + n[0] * avg_off, d[1] * p0 + n[1] * avg_off])
                    e = round_point([d[0] * p1 + n[0] * avg_off, d[1] * p1 + n[1] * avg_off])
                    nxt.append(
                        {
                            "start": s,
                            "end": e,
                            "thickness": round((float(a["thickness"]) + float(b["thickness"])) * 0.5, 1),
                            "direction": d,
                        }
                    )
                    used[i] = True
                    used[j] = True
                    merged_any = True
                    changed = True
                    break
            if not merged_any:
                used[i] = True
                nxt.append(a)
        cur = _merge_collinear_centerlines(nxt, offset_tol=20.0, gap_tol=250.0)
        if not changed:
            break
    return cur


def _exclude_shear_wall_overlaps(
    infill_walls: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    lateral_tol: float = 160.0,
) -> list[dict[str, Any]]:
    """Trim or remove infill wall intervals that coincide with structural shear walls."""
    if not shear_walls:
        return infill_walls
    kept = []
    for w in infill_walls:
        s, e = w["start"], w["end"]
        d = w["direction"]
        n = normal_vector(d)
        off = dot(s, n)
        p0, p1 = dot(s, d), dot(e, d)
        if p0 > p1:
            p0, p1 = p1, p0
        cuts = []
        for sw in shear_walls:
            if abs(dot(d, sw["direction"])) < 0.98:
                continue
            if abs(dot(sw["start"], n) - off) > lateral_tol:
                continue
            b0, b1 = sorted([dot(sw["start"], d), dot(sw["end"], d)])
            ov0, ov1 = max(p0, b0), min(p1, b1)
            if ov1 - ov0 > 10.0:
                cuts.append((ov0, ov1))
        if not cuts:
            kept.append(w)
            continue
        cuts.sort()
        merged = [list(cuts[0])]
        for a, b in cuts[1:]:
            if a <= merged[-1][1] + 5.0:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        cur = p0
        for a, b in merged:
            if a - cur >= 350.0:
                ps = round_point([d[0] * cur + n[0] * off, d[1] * cur + n[1] * off])
                pe = round_point([d[0] * a + n[0] * off, d[1] * a + n[1] * off])
                kept.append({"start": ps, "end": pe, "thickness": w["thickness"], "direction": d})
            cur = max(cur, b)
        if p1 - cur >= 350.0:
            ps = round_point([d[0] * cur + n[0] * off, d[1] * cur + n[0] * off])
            pe = round_point([d[0] * p1 + n[0] * off, d[1] * p1 + n[0] * off])
            kept.append({"start": ps, "end": pe, "thickness": w["thickness"], "direction": d})
    return kept


def build_infill_wall_centerlines(
    geometry: dict[str, Any],
    shear_walls: list[dict[str, Any]] | None = None,
    boundary_polygon=None,
) -> list[dict[str, Any]]:
    """Stage 5 entry point: build continuous non-structural infill wall centerlines inside floor boundary."""
    raw_polys = list(geometry.get("infill_wall_polylines") or [])
    raw_lines = list(geometry.get("infill_wall_lines") or [])
    door_window_segs = list(geometry.get("door_window_segments") or [])

    poly_cls = _extract_centerlines_from_wall_polylines(raw_polys)
    line_cls = _extract_centerlines_from_wall_lines(raw_lines) if not poly_cls else []
    merged = _merge_collinear_centerlines(poly_cls + line_cls, offset_tol=20.0, gap_tol=250.0)
    bridged = _bridge_across_openings(merged, door_window_segs)
    non_shear = _exclude_shear_wall_overlaps(bridged, shear_walls or [])

    result = []
    for idx, w in enumerate(non_shear, start=1):
        L = line_length(w["start"], w["end"])
        if L < 350.0:
            continue
        if boundary_polygon and len(boundary_polygon) >= 3:
            if not point_in_polygon(midpoint(w["start"], w["end"]), boundary_polygon, include_boundary=True):
                continue
        result.append(
            {
                "id": f"WALL-{idx:03d}",
                "start": w["start"],
                "end": w["end"],
                "length": round(L, 1),
                "thickness": round(float(w["thickness"]), 1),
                "direction": w["direction"],
            }
        )
    return result
