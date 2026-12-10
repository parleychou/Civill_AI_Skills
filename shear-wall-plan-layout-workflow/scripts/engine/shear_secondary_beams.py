# -*- coding: utf-8 -*-
"""Stage 6: Explicit recursive slab-driven secondary beam (次梁 SB) layout for shear-wall structures.

Algorithm per slab (recursive):
1. Generate closed slabs from current structural support network:
   shear_walls + link_beams + main_beams + validation_beams + cantilever_beams + edge_beams + secondary_beams.
2. Inspect structural/architectural elements on the current slab (`inspect_slab_elements`):
   - Holes / openings (`opening_regions`)
   - Stairs (`stair_regions`)
   - Non-structural infill / partition walls (`infill_wall_centerlines`)
3. Decide sub-beam action (`layout_slab_subbeams_recursive`):
   - Case 1 (Full Hole or Full Stair slab): STOP — lay NO beams inside; mark as hole/stair slab.
   - Case 2 (Partial Hole or Stair inside slab): Lay surrounding trimmer beam (`hole_perimeter_beam` /
     `stair_perimeter_beam`) along an unsupported hole/stair boundary edge, rebuild child slabs, and recurse!
   - Case 3 (Usable slab with infill walls): Pick highest-priority wall-aligned sub-beam (thickest wall
     -> longest overlap -> longest span; short-span preferred, long-span fallback), lay ONE beam,
     rebuild child slabs, and recurse!
   - Case 4 (Open usable slab with no remaining wall candidates): Apply configured open-slab beam pattern
     (`auto` | `one_way` | `double` | `one_way_multi` | `cross` | `grid` | `none`) when span exceeds trigger.
"""

from __future__ import annotations

import math
from typing import Any

from floor_naming import build_member_id, resolve_floor_prefix, strip_floor_prefix
from geometry_utils import (
    dot,
    estimate_polygon_overlap_ratio,
    line_intersection,
    line_length,
    midpoint,
    normal_vector,
    normalize_direction,
    point_in_polygon,
    point_line_distance,
    point_on_polygon_boundary,
    point_on_segment,
    polygon_bbox,
    polygon_intersects,
    round_point,
    segment_intersection,
    segment_intersects_polygon_interior,
)
from slab_topology import build_slabs_from_supports

ALIGN_TOL = 2.0
DIRECTION_ALIGN_COS = 0.94  # ~20 deg
WALL_THICKNESS_BUCKET = 5.0
MAX_RECURSION_DEPTH = 14

SLAB_BEAM_MODE_ALIASES = {
    "auto": "auto",
    "自适应": "auto",
    "one_way": "one_way",
    "single": "one_way",
    "单次梁": "one_way",
    "单向次梁": "one_way",
    "单向": "one_way",
    "double": "double",
    "双梁": "double",
    "双次梁": "double",
    "one_way_multi": "one_way_multi",
    "multi": "one_way_multi",
    "单向多次梁": "one_way_multi",
    "cross": "cross",
    "十字梁": "cross",
    "grid": "grid",
    "井字梁": "grid",
    "none": "none",
    "无": "none",
}


def beam_number_label(beam: dict[str, Any]) -> str:
    return strip_floor_prefix(beam.get("id"))


def assign_secondary_beam_section(span: float, is_trimmer: bool = False) -> dict[str, Any]:
    if span <= 3600.0:
        w, d = 200, 350
    elif span <= 4800.0:
        w, d = 200, 400
    elif span <= 6000.0:
        w, d = 200, 450
    elif span <= 7200.0:
        w, d = 250, 500
    elif span <= 8400.0:
        w, d = 250, 600
    else:
        w, d = 300, 650
    if is_trimmer:
        d = max(d, 400)
    return {"width": w, "depth": d, "label": f"{w}x{d}"}


def normalize_slab_beam_config(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = raw or {}
    mode_raw = str(raw.get("mode") or "auto").strip().lower()
    mode = SLAB_BEAM_MODE_ALIASES.get(mode_raw, SLAB_BEAM_MODE_ALIASES.get(str(raw.get("mode") or ""), "auto"))
    grid = raw.get("grid_counts", [2, 2])
    if isinstance(grid, str):
        parts = [int(p.strip()) for p in grid.lower().replace("x", ",").split(",") if p.strip()]
        grid_counts = [parts[0], parts[1]] if len(parts) >= 2 else ([parts[0], parts[0]] if parts else [2, 2])
    elif isinstance(grid, (list, tuple)) and len(grid) >= 2:
        grid_counts = [max(1, int(grid[0])), max(1, int(grid[1]))]
    else:
        grid_counts = [2, 2]
    return {
        "mode": mode,
        "direction": str(raw.get("direction") or "short_span").strip().lower(),
        "trigger_span_mm": float(raw.get("trigger_span_mm", 5400.0)),
        "target_slab_span_mm": float(raw.get("target_slab_span_mm", 3900.0)),
        "min_beam_length_mm": float(raw.get("min_beam_length_mm", 1500.0)),
        "min_beam_spacing_mm": float(raw.get("min_beam_spacing_mm", 900.0)),
        "aspect_ratio_one_way": float(raw.get("aspect_ratio_one_way", 1.5)),
        "double_count": max(1, int(raw.get("double_count", 2))),
        "count": int(raw["count"]) if raw.get("count") is not None else None,
        "grid_counts": grid_counts,
        "hole_skip_coverage": float(raw.get("hole_skip_coverage", 0.85)),
        "stair_skip_coverage": float(raw.get("stair_skip_coverage", 0.85)),
        "apply_to_roof": bool(raw.get("apply_to_roof", True)),
    }


def _beam_key(start, end) -> tuple:
    return tuple(sorted(((round(float(start[0]), 0), round(float(start[1]), 0)), (round(float(end[0]), 0), round(float(end[1]), 0)))))


def _clip_line_through_polygon(point, direction, polygon) -> list[list[float]] | None:
    """Intersect infinite line (point + t * direction) with polygon boundary and return longest interior chord."""
    d = normalize_direction(direction)
    p2 = [float(point[0]) + d[0] * 1000.0, float(point[1]) + d[1] * 1000.0]
    ts = []
    n = len(polygon)
    for i in range(n):
        a, b = polygon[i], polygon[(i + 1) % n]
        inter = line_intersection(point, p2, a, b)
        if inter is not None and point_on_segment(inter, a, b, tol=2.0):
            ts.append(dot([inter[0] - point[0], inter[1] - point[1]], d))
        else:
            # Collinear edge endpoint check
            if point_line_distance(a, point, p2) <= 2.0:
                ts.append(dot([a[0] - point[0], a[1] - point[1]], d))
            if point_line_distance(b, point, p2) <= 2.0:
                ts.append(dot([b[0] - point[0], b[1] - point[1]], d))
    if len(ts) < 2:
        return None
    ts.sort()
    uniq = []
    for t in ts:
        if uniq and abs(t - uniq[-1]) <= 2.0:
            continue
        uniq.append(t)
    if len(uniq) < 2:
        return None
    # Pick longest sub-interval whose midpoint lies inside or on boundary of polygon (and not just an exterior chord)
    best = None
    for t0, t1 in zip(uniq, uniq[1:]):
        if t1 - t0 <= 20.0:
            continue
        s = round_point([point[0] + d[0] * t0, point[1] + d[1] * t0])
        e = round_point([point[0] + d[0] * t1, point[1] + d[1] * t1])
        m = midpoint(s, e)
        if point_in_polygon(m, polygon, include_boundary=False):
            if best is None or (t1 - t0) > best[0]:
                best = (t1 - t0, [s, e])
    return best[1] if best is not None else None


def _clip_segment_avoiding_regions(start, end, forbidden_regions) -> list[tuple[list[float], list[float]]]:
    """Subtract forbidden-region interiors from segment [start, end], returning allowed sub-segments."""
    s, e = round_point(start), round_point(end)
    L = line_length(s, e)
    if L <= 10.0:
        return []
    d = normalize_direction(s, e)
    t0, t1 = dot(s, d), dot(e, d)
    if t0 > t1:
        s, e = e, s
        t0, t1 = t1, t0

    split_ts = [t0, t1]
    for reg in forbidden_regions or []:
        poly = reg.get("polygon") or []
        if len(poly) < 3:
            continue
        n = len(poly)
        for i in range(n):
            inter = segment_intersection(s, e, poly[i], poly[(i + 1) % n])
            if inter is not None:
                split_ts.append(dot(inter, d))

    split_ts.sort()
    uniq = []
    for t in split_ts:
        if uniq and abs(t - uniq[-1]) <= 2.0:
            continue
        uniq.append(t)

    allowed_intervals = []
    n_vec = normal_vector(d)
    off = dot(s, n_vec)
    for a, b in zip(uniq, uniq[1:]):
        if b - a <= 20.0:
            continue
        ps = round_point([d[0] * a + n_vec[0] * off, d[1] * a + n_vec[1] * off])
        pe = round_point([d[0] * b + n_vec[0] * off, d[1] * b + n_vec[1] * off])
        if any(
            segment_intersects_polygon_interior(ps, pe, reg["polygon"])
            for reg in (forbidden_regions or [])
            if len(reg.get("polygon") or []) >= 3
        ):
            continue
        if allowed_intervals and abs(a - allowed_intervals[-1][1]) <= 5.0:
            allowed_intervals[-1][1] = b
        else:
            allowed_intervals.append([a, b])

    allowed = []
    for a, b in allowed_intervals:
        ps = round_point([d[0] * a + n_vec[0] * off, d[1] * a + n_vec[1] * off])
        pe = round_point([d[0] * b + n_vec[0] * off, d[1] * b + n_vec[1] * off])
        allowed.append((ps, pe))
    return allowed


def _is_covered_by_existing(start, end, supports, lateral_tol: float = 30.0) -> bool:
    seg_len = line_length(start, end)
    if seg_len <= 1.0:
        return True
    d = normalize_direction(start, end)
    n = normal_vector(d)
    off = dot(start, n)
    a0, a1 = sorted([dot(start, d), dot(end, d)])
    for sup in supports or []:
        sd = normalize_direction(sup["start"], sup["end"])
        if abs(dot(d, sd)) < 0.99:
            continue
        if abs(dot(sup["start"], n) - off) > lateral_tol:
            continue
        b0, b1 = sorted([dot(sup["start"], d), dot(sup["end"], d)])
        if b0 - 15.0 <= a0 and b1 + 15.0 >= a1:
            return True
    return False


def _too_close_to_parallel_primary(start, end, primary_supports, min_spacing: float) -> bool:
    d = normalize_direction(start, end)
    n = normal_vector(d)
    off = dot(start, n)
    a0, a1 = sorted([dot(start, d), dot(end, d)])
    for sup in primary_supports or []:
        sd = normalize_direction(sup["start"], sup["end"])
        if abs(dot(d, sd)) < 0.985:
            continue
        dist = abs(dot(sup["start"], n) - off)
        if dist >= min_spacing:
            continue
        b0, b1 = sorted([dot(sup["start"], d), dot(sup["end"], d)])
        if min(a1, b1) - max(a0, b0) > 200.0:
            return True
    return False


def _endpoints_anchored(start, end, supports, tol: float = 25.0) -> bool:
    s_ok = any(point_on_segment(start, sup["start"], sup["end"], tol=tol) for sup in supports)
    if not s_ok:
        return False
    return any(point_on_segment(end, sup["start"], sup["end"], tol=tol) for sup in supports)


def inspect_slab_elements(
    slab: dict[str, Any],
    infill_walls: list[dict[str, Any]],
    stair_regions: list[dict[str, Any]],
    opening_regions: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Step B of recursive sub-beam engine: classify holes, stairs, and infill walls on this slab."""
    poly = slab["polygon"]
    s_bbox = polygon_bbox(poly)

    full_holes = []
    partial_holes = []
    for reg in opening_regions or []:
        rp = reg.get("polygon") or []
        if len(rp) < 3 or not polygon_intersects(poly, rp):
            continue
        cov = estimate_polygon_overlap_ratio(poly, rp)
        if cov >= cfg["hole_skip_coverage"]:
            full_holes.append({"region": reg, "coverage": round(cov, 3)})
        elif cov >= 0.015:
            partial_holes.append({"region": reg, "coverage": round(cov, 3)})

    full_stairs = []
    partial_stairs = []
    for reg in stair_regions or []:
        rp = reg.get("polygon") or []
        if len(rp) < 3 or not polygon_intersects(poly, rp):
            continue
        cov = estimate_polygon_overlap_ratio(poly, rp)
        if cov >= cfg["stair_skip_coverage"]:
            full_stairs.append({"region": reg, "coverage": round(cov, 3)})
        elif cov >= 0.015:
            partial_stairs.append({"region": reg, "coverage": round(cov, 3)})

    overlapping_walls = []
    for w in infill_walls or []:
        ws, we = w["start"], w["end"]
        wx0, wx1 = min(ws[0], we[0]), max(ws[0], we[0])
        wy0, wy1 = min(ws[1], we[1]), max(ws[1], we[1])
        if wx1 < s_bbox[0] - 5.0 or wx0 > s_bbox[2] + 5.0 or wy1 < s_bbox[1] - 5.0 or wy0 > s_bbox[3] + 5.0:
            continue
        if line_length(ws, we) < 800.0:
            continue
        clipped = _clip_line_through_polygon(midpoint(ws, we), w["direction"], poly)
        if clipped is None:
            continue
        d = w["direction"]
        w0, w1 = sorted([dot(ws, d), dot(we, d)])
        c0, c1 = sorted([dot(clipped[0], d), dot(clipped[1], d)])
        ov = min(w1, c1) - max(w0, c0)
        if ov >= 300.0:
            overlapping_walls.append({"wall": w, "overlap_length": round(ov, 1)})

    if full_holes:
        slab_class = "hole_slab"
    elif full_stairs:
        slab_class = "stair_slab"
    elif partial_holes or partial_stairs:
        slab_class = "needs_perimeter_framing"
    elif overlapping_walls:
        slab_class = "wall_loaded_slab"
    else:
        slab_class = "open_slab"

    return {
        "slab_class": slab_class,
        "full_holes": full_holes,
        "partial_holes": partial_holes,
        "full_stairs": full_stairs,
        "partial_stairs": partial_stairs,
        "overlapping_walls": overlapping_walls,
    }


def _pick_perimeter_trimmer_beam(
    slab: dict[str, Any],
    inspection: dict[str, Any],
    current_supports: list[dict[str, Any]],
    all_forbidden: list[dict[str, Any]],
    seen: set,
) -> dict[str, Any] | None:
    """Pick one unsupported boundary edge of a hole/stair inside this slab to place a surrounding trimmer beam."""
    poly = slab["polygon"]
    short_dir = slab["short_span_direction"]
    candidates = []

    target_items = [(item["region"], "stair_perimeter_beam") for item in inspection["partial_stairs"]] + [
        (item["region"], "hole_perimeter_beam") for item in inspection["partial_holes"]
    ]

    for reg, source_tag in target_items:
        rpoly = reg.get("polygon") or []
        n = len(rpoly)
        for i in range(n):
            p1, p2 = rpoly[i], rpoly[(i + 1) % n]
            edge_len = line_length(p1, p2)
            if edge_len < 250.0:
                continue
            edge_dir = normalize_direction(p1, p2)
            edge_mid = midpoint(p1, p2)
            # Only frame edges that pass inside the slab and are NOT already covered along their length
            # by a shear wall or primary beam (within 220mm lateral tolerance).
            if point_on_polygon_boundary(edge_mid, poly, tol=30.0):
                continue
            if _is_covered_by_existing(p1, p2, current_supports, lateral_tol=220.0):
                continue
            if not point_in_polygon(edge_mid, poly, include_boundary=False):
                continue

            clipped = _clip_line_through_polygon(edge_mid, edge_dir, poly)
            if clipped is None:
                continue
            # Ensure the extended trimmer beam avoids cutting through ANY hole or stair interior
            allowed = _clip_segment_avoiding_regions(clipped[0], clipped[1], all_forbidden)
            if not allowed:
                continue
            # Pick the allowed sub-segment that covers this hole/stair edge
            chosen_seg = None
            for seg_s, seg_e in allowed:
                if point_on_segment(edge_mid, seg_s, seg_e, tol=15.0):
                    chosen_seg = (seg_s, seg_e)
                    break
            if chosen_seg is None:
                continue
            s, e = chosen_seg
            span = round(line_length(s, e), 1)
            if span < 500.0:
                continue
            if _is_covered_by_existing(s, e, current_supports, lateral_tol=240.0):
                continue
            if not _endpoints_anchored(s, e, current_supports, tol=30.0):
                continue
            key = _beam_key(s, e)
            if key in seen:
                continue

            align_short = abs(dot(edge_dir, short_dir))
            candidates.append(
                {
                    "start": s,
                    "end": e,
                    "centerline": [s, e],
                    "span": span,
                    "beam_type": "secondary_beam",
                    "generation_source": source_tag,
                    "section": assign_secondary_beam_section(span, is_trimmer=True),
                    "_prio": (0 if align_short >= 0.9 else 1, -edge_len, span),
                }
            )

    if not candidates:
        return None
    candidates.sort(key=lambda c: c["_prio"])
    chosen = dict(candidates[0])
    chosen.pop("_prio", None)
    return chosen


def _pick_wall_subbeam(
    slab: dict[str, Any],
    inspection: dict[str, Any],
    current_supports: list[dict[str, Any]],
    primary_supports: list[dict[str, Any]],
    all_forbidden: list[dict[str, Any]],
    seen: set,
    cfg: dict[str, Any],
) -> dict[str, Any] | None:
    """Pick the single highest-priority infill-wall secondary beam in this slab (short-span first, long-span fallback)."""
    poly = slab["polygon"]
    min_len = cfg["min_beam_length_mm"]
    min_spacing = cfg["min_beam_spacing_mm"]

    for target_dir in (slab["short_span_direction"], slab["long_span_direction"]):
        candidates = []
        for item in inspection["overlapping_walls"]:
            w = item["wall"]
            wdir = w["direction"]
            if abs(dot(wdir, target_dir)) < DIRECTION_ALIGN_COS:
                continue
            clipped = _clip_line_through_polygon(midpoint(w["start"], w["end"]), wdir, poly)
            if clipped is None:
                continue
            allowed = _clip_segment_avoiding_regions(clipped[0], clipped[1], all_forbidden)
            if not allowed:
                continue
            # Choose allowed segment with largest overlap with the wall
            w0, w1 = sorted([dot(w["start"], wdir), dot(w["end"], wdir)])
            best_seg = None
            best_ov = 0.0
            for ps, pe in allowed:
                a0, a1 = sorted([dot(ps, wdir), dot(pe, wdir)])
                ov = min(w1, a1) - max(w0, a0)
                if ov > best_ov:
                    best_ov = ov
                    best_seg = (ps, pe)
            if best_seg is None or best_ov < 300.0:
                continue
            s, e = best_seg
            span = round(line_length(s, e), 1)
            if span < min_len:
                continue
            if _is_covered_by_existing(s, e, current_supports, lateral_tol=240.0):
                continue
            if _too_close_to_parallel_primary(s, e, current_supports, min(min_spacing, 750.0)):
                continue
            if not _endpoints_anchored(s, e, current_supports, tol=30.0):
                continue
            if _beam_key(s, e) in seen:
                continue
            thk = float(w.get("thickness") or 200.0)
            bucket = int(round(thk / WALL_THICKNESS_BUCKET))
            src_tag = "roof_wall_below_reference" if w.get("from_lower_floor_reference") else "wall_centerline"
            candidates.append(
                {
                    "start": s,
                    "end": e,
                    "centerline": [s, e],
                    "span": span,
                    "wall_thickness": thk,
                    "overlap_length": round(best_ov, 1),
                    "beam_type": "secondary_beam",
                    "generation_source": src_tag,
                    "section": assign_secondary_beam_section(span),
                    "_sort": (-bucket, -best_ov, -span, s[0], s[1]),
                }
            )
        if candidates:
            candidates.sort(key=lambda c: c["_sort"])
            chosen = dict(candidates[0])
            chosen.pop("_sort", None)
            return chosen
    return None


def _build_parallel_open_beams(
    slab: dict[str, Any],
    beam_dir,
    divide_dir,
    count: int,
    source_tag: str,
    current_supports: list[dict[str, Any]],
    primary_supports: list[dict[str, Any]],
    all_forbidden: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    poly = slab["polygon"]
    projs = [dot(p, divide_dir) for p in poly]
    pmin, pmax = min(projs), max(projs)
    div_span = pmax - pmin
    if div_span <= 100.0 or count <= 0:
        return []
    b_projs = [dot(p, beam_dir) for p in poly]
    b_mid = (min(b_projs) + max(b_projs)) * 0.5

    beams = []
    for k in range(1, count + 1):
        t = pmin + div_span * (k / float(count + 1))
        pt = [beam_dir[0] * b_mid + divide_dir[0] * t, beam_dir[1] * b_mid + divide_dir[1] * t]
        clipped = _clip_line_through_polygon(pt, beam_dir, poly)
        if clipped is None:
            continue
        for ps, pe in _clip_segment_avoiding_regions(clipped[0], clipped[1], all_forbidden):
            span = round(line_length(ps, pe), 1)
            if span < cfg["min_beam_length_mm"]:
                continue
            if _is_covered_by_existing(ps, pe, current_supports, lateral_tol=40.0):
                continue
            if _too_close_to_parallel_primary(ps, pe, primary_supports, cfg["min_beam_spacing_mm"]):
                continue
            if not _endpoints_anchored(ps, pe, current_supports, tol=30.0):
                continue
            beams.append(
                {
                    "start": ps,
                    "end": pe,
                    "centerline": [ps, pe],
                    "span": span,
                    "beam_type": "secondary_beam",
                    "generation_source": source_tag,
                    "section": assign_secondary_beam_section(span),
                }
            )
    return beams


def _build_open_slab_pattern_beams(
    slab: dict[str, Any],
    current_supports: list[dict[str, Any]],
    primary_supports: list[dict[str, Any]],
    all_forbidden: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    mode = cfg["mode"]
    if mode == "none":
        return []
    short_dir = slab["short_span_direction"]
    long_dir = slab["long_span_direction"]
    short_span = float(slab["short_span"])
    long_span = float(slab["long_span"])
    trigger = cfg["trigger_span_mm"]
    target = max(1500.0, cfg["target_slab_span_mm"])

    if cfg["direction"] == "long_span":
        beam_dir, divide_dir = long_dir, short_dir
    elif cfg["direction"] == "x":
        beam_dir, divide_dir = [1.0, 0.0], [0.0, 1.0]
    elif cfg["direction"] == "y":
        beam_dir, divide_dir = [0.0, 1.0], [1.0, 0.0]
    else:
        beam_dir, divide_dir = short_dir, long_dir
    div_span = max(dot(p, divide_dir) for p in slab["polygon"]) - min(dot(p, divide_dir) for p in slab["polygon"])

    if mode == "one_way":
        if div_span <= trigger:
            return []
        return _build_parallel_open_beams(slab, beam_dir, divide_dir, 1, "slab_one_way_beam", current_supports, primary_supports, all_forbidden, cfg)

    if mode == "double":
        if div_span <= trigger:
            return []
        return _build_parallel_open_beams(slab, beam_dir, divide_dir, cfg["double_count"], "slab_double_beam", current_supports, primary_supports, all_forbidden, cfg)

    if mode == "one_way_multi":
        if div_span <= trigger:
            return []
        cnt = cfg["count"] if cfg["count"] is not None else max(1, int(math.ceil(div_span / target)) - 1)
        tag = "slab_one_way_beam" if cnt == 1 else ("slab_double_beam" if cnt == 2 else "slab_multi_one_way_beam")
        return _build_parallel_open_beams(slab, beam_dir, divide_dir, cnt, tag, current_supports, primary_supports, all_forbidden, cfg)

    if mode == "cross":
        if short_span <= trigger or long_span <= trigger:
            return []
        out = _build_parallel_open_beams(slab, short_dir, long_dir, 1, "cross_beam", current_supports, primary_supports, all_forbidden, cfg)
        out.extend(_build_parallel_open_beams(slab, long_dir, short_dir, 1, "cross_beam", current_supports, primary_supports, all_forbidden, cfg))
        return out

    if mode == "grid":
        if short_span <= trigger and long_span <= trigger:
            return []
        nx, ny = cfg["grid_counts"]
        out = _build_parallel_open_beams(slab, short_dir, long_dir, nx, "slab_grid_beam", current_supports, primary_supports, all_forbidden, cfg)
        out.extend(_build_parallel_open_beams(slab, long_dir, short_dir, ny, "slab_grid_beam", current_supports, primary_supports, all_forbidden, cfg))
        return out

    # Auto mode
    if long_span <= trigger:
        return []
    aspect = long_span / max(short_span, 1.0)
    if short_span <= trigger or aspect >= cfg["aspect_ratio_one_way"]:
        cnt = max(1, int(math.ceil(long_span / target)) - 1)
        tag = "slab_one_way_beam" if cnt == 1 else ("slab_double_beam" if cnt == 2 else "slab_multi_one_way_beam")
        return _build_parallel_open_beams(slab, short_dir, long_dir, cnt, tag, current_supports, primary_supports, all_forbidden, cfg)
    nx = max(1, int(math.ceil(long_span / target)) - 1)
    ny = max(1, int(math.ceil(short_span / target)) - 1)
    tag = "cross_beam" if (nx == 1 and ny == 1) else "slab_grid_beam"
    out = _build_parallel_open_beams(slab, short_dir, long_dir, nx, tag, current_supports, primary_supports, all_forbidden, cfg)
    out.extend(_build_parallel_open_beams(slab, long_dir, short_dir, ny, tag, current_supports, primary_supports, all_forbidden, cfg))
    return out


def _slab_within_parent(child: dict[str, Any], parent: dict[str, Any]) -> bool:
    if not point_in_polygon(child["interior_point"], parent["polygon"], include_boundary=False):
        return False
    return float(child["area"]) < float(parent["area"]) - 50.0


def _beam_touches_slab_boundary(slab: dict[str, Any], beam: dict[str, Any]) -> bool:
    mid = midpoint(beam["start"], beam["end"])
    return point_on_polygon_boundary(mid, slab["polygon"], tol=10.0)


def layout_slab_subbeams_recursive(
    slab: dict[str, Any],
    infill_walls: list[dict[str, Any]],
    current_supports: list[dict[str, Any]],
    primary_supports: list[dict[str, Any]],
    stair_regions: list[dict[str, Any]],
    opening_regions: list[dict[str, Any]],
    generated: list[dict[str, Any]],
    seen: set,
    cfg: dict[str, Any],
    decision_trace: list[dict[str, Any]],
    depth: int = 0,
) -> None:
    """Explicit recursive function: inspect slab elements (holes/stairs/walls) -> place 1 sub-beam -> rebuild child slabs -> recurse."""
    if depth >= MAX_RECURSION_DEPTH:
        decision_trace.append({"depth": depth, "center": slab["center"], "decision": "stop_max_depth"})
        return

    all_forbidden = [r for r in (stair_regions or []) + (opening_regions or []) if len(r.get("polygon") or []) >= 3]
    inspection = inspect_slab_elements(slab, infill_walls, stair_regions, opening_regions, cfg)
    s_class = inspection["slab_class"]

    # Case 1: Full hole or full stair -> STOP immediately, ZERO beams inside
    if s_class in ("hole_slab", "stair_slab"):
        decision_trace.append(
            {
                "depth": depth,
                "center": slab["center"],
                "spans": [slab["short_span"], slab["long_span"]],
                "slab_class": s_class,
                "decision": f"skip_{s_class}",
            }
        )
        return

    chosen_beam = None
    decision_reason = None

    # Case 2: Partial hole or stair inside slab -> surround with perimeter trimmer beam first, then split & recurse!
    if s_class == "needs_perimeter_framing":
        chosen_beam = _pick_perimeter_trimmer_beam(slab, inspection, current_supports, all_forbidden, seen)
        if chosen_beam is not None:
            decision_reason = f"place_{chosen_beam['generation_source']}"

    # Case 3: Infill wall sub-beam (also tried if partial hole/stair edges were already framed)
    if chosen_beam is None and inspection["overlapping_walls"]:
        chosen_beam = _pick_wall_subbeam(slab, inspection, current_supports, primary_supports, all_forbidden, seen, cfg)
        if chosen_beam is not None:
            decision_reason = "place_wall_subbeam"

    if chosen_beam is not None:
        key = _beam_key(chosen_beam["start"], chosen_beam["end"])
        seen.add(key)
        generated.append(chosen_beam)
        current_supports.append(chosen_beam)
        decision_trace.append(
            {
                "depth": depth,
                "center": slab["center"],
                "spans": [slab["short_span"], slab["long_span"]],
                "slab_class": s_class,
                "decision": decision_reason,
                "beam_span": chosen_beam["span"],
            }
        )

        # Rebuild planar slab topology & recurse strictly into child slabs derived from this parent slab
        updated_slabs = build_slabs_from_supports(current_supports)
        children = [
            cand
            for cand in updated_slabs
            if _beam_touches_slab_boundary(cand, chosen_beam) and _slab_within_parent(cand, slab)
        ]
        children.sort(key=lambda c: (round(c["center"][0], 1), round(c["center"][1], 1)))
        if children:
            for child in children:
                layout_slab_subbeams_recursive(
                    child,
                    infill_walls,
                    current_supports,
                    primary_supports,
                    stair_regions,
                    opening_regions,
                    generated,
                    seen,
                    cfg,
                    decision_trace,
                    depth=depth + 1,
                )
        else:
            # Beam did not split face (e.g. trimmed partial beam); continue on same slab to avoid missing walls
            layout_slab_subbeams_recursive(
                slab,
                infill_walls,
                current_supports,
                primary_supports,
                stair_regions,
                opening_regions,
                generated,
                seen,
                cfg,
                decision_trace,
                depth=depth + 1,
            )
        return

    # Case 4: No hole/stair trimmer or infill wall beam needed -> open-slab pattern (if not obstructed by stair/hole)
    if inspection["partial_holes"] or inspection["partial_stairs"]:
        decision_trace.append(
            {
                "depth": depth,
                "center": slab["center"],
                "spans": [slab["short_span"], slab["long_span"]],
                "slab_class": s_class,
                "decision": "stop_obstructed_open_slab",
            }
        )
        return

    pattern_beams = _build_open_slab_pattern_beams(slab, current_supports, primary_supports, all_forbidden, cfg)
    added = 0
    for bm in pattern_beams:
        key = _beam_key(bm["start"], bm["end"])
        if key in seen:
            continue
        seen.add(key)
        generated.append(bm)
        current_supports.append(bm)
        added += 1

    decision_trace.append(
        {
            "depth": depth,
            "center": slab["center"],
            "spans": [slab["short_span"], slab["long_span"]],
            "slab_class": s_class,
            "decision": f"open_slab_pattern_{cfg['mode']}_added_{added}" if added else "open_slab_no_beam_needed",
        }
    )


def build_shear_secondary_beams(
    shear_walls: list[dict[str, Any]],
    primary_beams: list[dict[str, Any]],
    infill_wall_centerlines: list[dict[str, Any]],
    stair_regions=None,
    opening_regions=None,
    floor_prefix: str = "1F",
    slab_beam_config: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Stage 6 entry point: generate root slabs from shear walls + primary beams and run recursive sub-beam layout."""
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix)
    cfg = normalize_slab_beam_config(slab_beam_config)
    primary_supports = list(shear_walls) + list(primary_beams)
    current_supports = list(primary_supports)
    root_slabs = build_slabs_from_supports(current_supports)

    generated: list[dict[str, Any]] = []
    seen = {_beam_key(s["start"], s["end"]) for s in primary_supports}
    decision_trace: list[dict[str, Any]] = []

    for root in root_slabs:
        layout_slab_subbeams_recursive(
            root,
            infill_wall_centerlines or [],
            current_supports,
            primary_supports,
            stair_regions or [],
            opening_regions or [],
            generated,
            seen,
            cfg,
            decision_trace,
            depth=0,
        )

    secondary_beams: list[dict[str, Any]] = []
    for idx, bm in enumerate(generated, start=1):
        rec = dict(bm)
        rec["id"] = build_member_id(prefix, "SB", idx)
        secondary_beams.append(rec)
    return secondary_beams, decision_trace
