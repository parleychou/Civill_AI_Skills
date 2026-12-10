# -*- coding: utf-8 -*-
"""Cross-floor axis alignment and whole-floor translation for shear-wall layouts."""

from __future__ import annotations

import math
from statistics import median


def _axis_signature(axis):
    s, e = axis["start"], axis["end"]
    dx = float(e[0]) - float(s[0])
    dy = float(e[1]) - float(s[1])
    length = math.hypot(dx, dy)
    angle = math.degrees(math.atan2(dy, dx)) % 180.0
    if angle >= 179.5:
        angle = 0.0
    mid = [(float(s[0]) + float(e[0])) * 0.5, (float(s[1]) + float(e[1])) * 0.5]
    return {"angle": round(angle, 1), "length": length, "mid": mid}


def _angle_diff_180(a: float, b: float) -> float:
    d = abs(float(a) - float(b)) % 180.0
    return min(d, 180.0 - d)


def _consensus_offset(ref_vals: list[float], tgt_vals: list[float], tol: float = 20.0) -> tuple[float, int]:
    """Find the modal translation offset d = ref - tgt with maximum matching coordinate consensus.

    Completely invariant to axis line lengths or extra/missing perimeter axes across floors.
    """
    if not ref_vals or not tgt_vals:
        return 0.0, 0
    # Dedup coordinate tracks within 10mm
    def _uniq(vals):
        out = []
        for v in sorted(vals):
            if not out or abs(v - out[-1]) > 10.0:
                out.append(v)
        return out

    r_u = _uniq(ref_vals)
    t_u = _uniq(tgt_vals)
    # Candidate offsets from all pairs (bucketed to 5mm for O(N*M) voting)
    buckets: dict[int, list[float]] = {}
    for rv in r_u:
        for tv in t_u:
            diff = rv - tv
            b = int(round(diff / 5.0))
            buckets.setdefault(b, []).append(diff)

    best_count = 0
    best_offset = 0.0
    for b, vals in buckets.items():
        # Combine neighboring buckets within +-tol to avoid boundary splitting
        cand = median(vals)
        matched_diffs = []
        for tv in t_u:
            shifted = tv + cand
            nearest = min(r_u, key=lambda rv: abs(rv - shifted))
            if abs(nearest - shifted) <= tol:
                matched_diffs.append(nearest - tv)
        if len(matched_diffs) > best_count or (
            len(matched_diffs) == best_count and abs(cand) < abs(best_offset)
        ):
            best_count = len(matched_diffs)
            best_offset = float(median(matched_diffs)) if matched_diffs else cand
    return round(best_offset, 3), best_count


def compute_axis_alignment_translation(reference_axes, target_axes, angle_tol=2.0, length_tol=50.0):
    """Compute exact (dx, dy) translating target_axes onto reference_axes (target + (dx, dy) == reference).

    Uses length-invariant orthogonal axis coordinate consensus (vertical axes -> dx, horizontal axes -> dy)
    first, falling back to exact length-signature matching / midpoint median for non-orthogonal grids.
    """
    if not reference_axes or not target_axes:
        return {"dx": 0.0, "dy": 0.0, "matched_axes": 0}
    ref_sigs = [_axis_signature(a) for a in reference_axes]
    tgt_sigs = [_axis_signature(a) for a in target_axes]

    ref_vx = [s["mid"][0] for s in ref_sigs if abs(s["angle"] - 90.0) <= angle_tol]
    tgt_vx = [s["mid"][0] for s in tgt_sigs if abs(s["angle"] - 90.0) <= angle_tol]
    ref_hy = [s["mid"][1] for s in ref_sigs if s["angle"] <= angle_tol or s["angle"] >= 180.0 - angle_tol]
    tgt_hy = [s["mid"][1] for s in tgt_sigs if s["angle"] <= angle_tol or s["angle"] >= 180.0 - angle_tol]

    dx_val, vx_matches = _consensus_offset(ref_vx, tgt_vx, tol=25.0)
    dy_val, hy_matches = _consensus_offset(ref_hy, tgt_hy, tol=25.0)
    if vx_matches >= 2 and hy_matches >= 2:
        return {
            "dx": dx_val,
            "dy": dy_val,
            "matched_axes": vx_matches + hy_matches,
        }

    # Fallback for skewed/non-orthogonal grids: length-matched axis signatures
    dxs, dys = [], []
    used = set()
    for t in tgt_sigs:
        best_i = None
        best_err = None
        for idx, r in enumerate(ref_sigs):
            if idx in used:
                continue
            if _angle_diff_180(t["angle"], r["angle"]) > angle_tol:
                continue
            lerr = abs(t["length"] - r["length"])
            if lerr > length_tol:
                continue
            if best_err is None or lerr < best_err:
                best_err = lerr
                best_i = idx
        if best_i is not None:
            used.add(best_i)
            r = ref_sigs[best_i]
            dxs.append(r["mid"][0] - t["mid"][0])
            dys.append(r["mid"][1] - t["mid"][1])
    if dxs:
        return {
            "dx": round(float(median(dxs)), 3),
            "dy": round(float(median(dys)), 3),
            "matched_axes": len(dxs),
        }

    # Final fallback: median midpoint translation
    return {
        "dx": round(float(median([s["mid"][0] for s in ref_sigs]) - median([s["mid"][0] for s in tgt_sigs])), 3),
        "dy": round(float(median([s["mid"][1] for s in ref_sigs]) - median([s["mid"][1] for s in tgt_sigs])), 3),
        "matched_axes": min(len(ref_sigs), len(tgt_sigs)),
    }


def _shift_pt(pt, dx: float, dy: float):
    return [round(float(pt[0]) + dx, 3), round(float(pt[1]) + dy, 3)]


def _shift_seg(item, dx: float, dy: float):
    out = dict(item)
    if "start" in out:
        out["start"] = _shift_pt(out["start"], dx, dy)
    if "end" in out:
        out["end"] = _shift_pt(out["end"], dx, dy)
    if "centerline" in out and len(out["centerline"]) == 2:
        out["centerline"] = [_shift_pt(out["centerline"][0], dx, dy), _shift_pt(out["centerline"][1], dx, dy)]
    if "outline" in out and out["outline"]:
        out["outline"] = [_shift_pt(p, dx, dy) for p in out["outline"]]
    return out


def translate_floor_layout(layout, transform):
    dx = float(transform.get("dx", 0.0))
    dy = float(transform.get("dy", 0.0))
    if abs(dx) <= 1e-6 and abs(dy) <= 1e-6:
        return layout
    out = dict(layout)
    for key in (
        "axes",
        "shear_walls",
        "link_beams",
        "main_beams",
        "validation_beams",
        "cantilever_beams",
        "edge_beams",
        "secondary_beams",
        "beams",
        "infill_wall_centerlines",
        "broken_support_segments",
    ):
        if key in out and isinstance(out[key], list):
            out[key] = [_shift_seg(item, dx, dy) for item in out[key]]
    if "columns" in out:
        cols = []
        for col in out["columns"]:
            c = dict(col)
            if "center" in c:
                c["center"] = _shift_pt(c["center"], dx, dy)
            if "actual_center" in c:
                c["actual_center"] = _shift_pt(c["actual_center"], dx, dy)
            if "outline" in c:
                c["outline"] = [_shift_pt(p, dx, dy) for p in c["outline"]]
            cols.append(c)
        out["columns"] = cols
    if "boundary_polygon" in out and out["boundary_polygon"]:
        out["boundary_polygon"] = [_shift_pt(p, dx, dy) for p in out["boundary_polygon"]]
    if "slabs" in out:
        slabs = []
        for slab in out["slabs"]:
            s = dict(slab)
            if "polygon" in s:
                s["polygon"] = [_shift_pt(p, dx, dy) for p in s["polygon"]]
            if "center" in s:
                s["center"] = _shift_pt(s["center"], dx, dy)
            if "interior_point" in s:
                s["interior_point"] = _shift_pt(s["interior_point"], dx, dy)
            slabs.append(s)
        out["slabs"] = slabs
    return out
