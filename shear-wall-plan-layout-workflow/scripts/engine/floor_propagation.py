# -*- coding: utf-8 -*-
"""Cross-floor shear-wall continuity check, column upward propagation, and roof sub-beam projection."""

from __future__ import annotations

from typing import Any

from floor_alignment import compute_axis_alignment_translation
from floor_naming import build_member_id, resolve_floor_prefix
from geometry_utils import (
    dot,
    line_length,
    midpoint,
    normal_vector,
    normalize_direction,
    point_in_polygon,
    round_point,
    segment_intersects_polygon_interior,
)


def _wall_matched_in_upper(lower_sw: dict[str, Any], upper_walls: list[dict[str, Any]], dx: float, dy: float, tol: float = 150.0) -> bool:
    ls = [lower_sw["start"][0] - dx, lower_sw["start"][1] - dy]
    le = [lower_sw["end"][0] - dx, lower_sw["end"][1] - dy]
    ld = normalize_direction(ls, le)
    ln = normal_vector(ld)
    loff = dot(ls, ln)
    a0, a1 = sorted([dot(ls, ld), dot(le, ld)])
    llen = max(a1 - a0, 1.0)
    for uw in upper_walls:
        ud = normalize_direction(uw["start"], uw["end"])
        if abs(dot(ld, ud)) < 0.985:
            continue
        if abs(dot(uw["start"], ln) - loff) > tol:
            continue
        b0, b1 = sorted([dot(uw["start"], ld), dot(uw["end"], ld)])
        if min(a1, b1) - max(a0, b0) >= 0.45 * llen:
            return True
    return False


def propagate_columns_and_check_walls_upward(floor_states: list[dict[str, Any]], col_match_tol: float = 60.0) -> list[dict[str, Any]]:
    """Run low -> high across floors: align columns with ecc_x/ecc_y, clone missing columns upward, audit wall continuity."""
    if not floor_states:
        return []
    out: list[dict[str, Any]] = []
    prev_state = None
    for idx, state in enumerate(floor_states):
        rec = {
            "floor_name": state["floor_name"],
            "axes": list(state.get("axes") or []),
            "columns": [dict(c) for c in (state.get("columns") or [])],
            "shear_walls": list(state.get("shear_walls") or []),
            "inherited_columns": 0,
            "wall_continuity_ratio": 1.0,
            "discontinued_lower_walls": 0,
        }
        if prev_state is not None:
            tf = compute_axis_alignment_translation(prev_state["axes"], rec["axes"])
            dx, dy = float(tf["dx"]), float(tf["dy"])

            # Column matching & upward propagation
            matched_lower = set()
            for col in rec["columns"]:
                c_aligned = [col["center"][0] + dx, col["center"][1] + dy]
                best_j = None
                best_d = col_match_tol + 1.0
                for j, lcol in enumerate(prev_state["columns"]):
                    if j in matched_lower:
                        continue
                    d = line_length(c_aligned, lcol["center"])
                    if d <= col_match_tol and d < best_d:
                        best_d = d
                        best_j = j
                if best_j is not None:
                    matched_lower.add(best_j)
                    lcol = prev_state["columns"][best_j]
                    col["ecc_x"] = round(c_aligned[0] - lcol["center"][0], 1)
                    col["ecc_y"] = round(c_aligned[1] - lcol["center"][1], 1)
                    col["center"] = round_point([lcol["center"][0] - dx, lcol["center"][1] - dy])
                    col["inherited_column"] = False
                else:
                    col.setdefault("ecc_x", 0.0)
                    col.setdefault("ecc_y", 0.0)
                    col["inherited_column"] = False

            # Propagate unmatched lower columns upward.
            # On the roof plan (is_roof=True), architectural roof drawings typically show 0 columns above the roof
            # slab because top-story columns terminate beneath the roof slab; inherit lower-story columns inside
            # the roof plan whenever the roof itself drew no columns (or fewer than half the lower columns).
            should_inherit_cols = (not state.get("is_roof")) or (len(rec["columns"]) < max(1, len(prev_state["columns"]) // 2))
            if should_inherit_cols:
                for j, lcol in enumerate(prev_state["columns"]):
                    if j in matched_lower:
                        continue
                    shifted_c = round_point([lcol["center"][0] - dx, lcol["center"][1] - dy])
                    cloned = dict(lcol)
                    cloned["center"] = shifted_c
                    cloned["actual_center"] = shifted_c
                    if cloned.get("outline"):
                        cloned["outline"] = [round_point([p[0] - dx, p[1] - dy]) for p in cloned["outline"]]
                    cloned["inherited_column"] = True
                    rec["columns"].append(cloned)
                    rec["inherited_columns"] += 1

            rec["columns"].sort(key=lambda c: (round(c["center"][0], 1), round(c["center"][1], 1)))
            for ci, col in enumerate(rec["columns"], start=1):
                col["id"] = f"C{ci:03d}"

            # Shear-wall vertical continuity diagnostic
            lower_walls = prev_state.get("shear_walls") or []
            if lower_walls:
                matched_w = sum(1 for lw in lower_walls if _wall_matched_in_upper(lw, rec["shear_walls"], dx, dy))
                rec["wall_continuity_ratio"] = round(matched_w / float(len(lower_walls)), 3)
                rec["discontinued_lower_walls"] = len(lower_walls) - matched_w

        out.append(rec)
        prev_state = rec
    return out


def project_lower_secondary_beams_to_roof(
    roof_layout: dict[str, Any],
    lower_layout: dict[str, Any],
    opening_regions=None,
) -> list[dict[str, Any]]:
    """Project lower-floor secondary beams onto roof primary slabs when roof lacks architectural partition walls."""
    if not lower_layout or not lower_layout.get("secondary_beams"):
        return list(roof_layout.get("secondary_beams") or [])
    if roof_layout.get("secondary_beams"):
        return list(roof_layout["secondary_beams"])

    tf = compute_axis_alignment_translation(roof_layout.get("axes") or [], lower_layout.get("axes") or [])
    dx, dy = float(tf["dx"]), float(tf["dy"])
    boundary = roof_layout.get("boundary_polygon") or []
    projected = []
    for idx, bm in enumerate(lower_layout["secondary_beams"], start=1):
        s = round_point([bm["start"][0] + dx, bm["start"][1] + dy])
        e = round_point([bm["end"][0] + dx, bm["end"][1] + dy])
        m = midpoint(s, e)
        if boundary and len(boundary) >= 3 and not point_in_polygon(m, boundary, include_boundary=True):
            continue
        if any(point_in_polygon(m, r["polygon"], include_boundary=False) for r in (opening_regions or []) if len(r.get("polygon") or []) >= 3):
            continue
        nb = dict(bm)
        nb["start"] = s
        nb["end"] = e
        nb["centerline"] = [s, e]
        nb["generation_source"] = "roof_projected_lower_subbeam"
        projected.append(nb)
    return projected


def _assign_roof_wall_beam_section(span: float, wall_thickness: float = 200.0) -> dict[str, Any]:
    w = max(200, min(350, int(round(float(wall_thickness) / 50.0) * 50)))
    if span <= 4200.0:
        d = 450
    elif span <= 5700.0:
        d = 500
    elif span <= 7200.0:
        d = 550
    else:
        w = max(w, 250)
        d = 650
    return {"width": w, "depth": d, "label": f"{w}x{d}"}


def review_lower_walls_for_roof(
    roof_axes: list[dict[str, Any]],
    roof_shear_walls: list[dict[str, Any]],
    roof_infill_walls: list[dict[str, Any]],
    roof_boundary: list[list[float]] | None,
    lower_layout: dict[str, Any] | None,
    floor_prefix: str = "RF",
    opening_regions: list[dict[str, Any]] | None = None,
    stair_regions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Roof principle: when there are no walls above the roof level, review structural & partition walls below.

    1. Structural walls below (lower_layout['shear_walls']): for every lower shear wall inside the roof
       footprint that does NOT continue above the roof level, generate a roof beam directly above that
       wall centerline (generation_source='roof_beam_above_lower_shear_wall') and expose its endpoints
       as vertical support locations.
    2. Partition/infill walls below: when roof_infill_walls is empty (no walls standing on the roof),
       align lower_layout's partition walls (active + beam-replaced) into the roof coordinate system
       as reference wall centerlines (from_lower_floor_reference=True) so roof secondary beams align
       above the walls below without charging partition dead load onto the roof slab.
    3. When no reference walls exist at all, the pipeline falls back cleanly to open-slab patterns
       (十字梁 cross / 单次梁 one_way / 双次梁 double / auto).
    """
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix)
    roof_beams_above_sw: list[dict[str, Any]] = []
    reference_infill_walls: list[dict[str, Any]] = []
    lower_support_points: list[dict[str, Any]] = []

    if not lower_layout:
        return {
            "roof_beams_above_lower_walls": [],
            "reference_infill_walls": [],
            "lower_support_points": [],
            "audit": {
                "has_walls_above_roof": bool(roof_shear_walls or roof_infill_walls),
                "lower_shear_walls_reviewed": 0,
                "beams_placed_above_lower_shear_walls": 0,
                "reference_infill_walls_from_lower": 0,
                "used_open_slab_only_fallback": not bool(roof_shear_walls or roof_infill_walls),
            },
        }

    # Alignment from lower_layout coords -> roof coords
    tf = compute_axis_alignment_translation(roof_axes or [], lower_layout.get("axes") or [])
    dx, dy = float(tf["dx"]), float(tf["dy"])
    forbidden = list(opening_regions or []) + list(stair_regions or [])

    def _inside_roof(pt: list[float]) -> bool:
        if not roof_boundary or len(roof_boundary) < 3:
            return True
        return point_in_polygon(pt, roof_boundary, include_boundary=True)

    def _hits_forbidden(s: list[float], e: list[float]) -> bool:
        for reg in forbidden:
            poly = reg.get("polygon") or []
            if len(poly) >= 3 and segment_intersects_polygon_interior(s, e, poly):
                return True
        return False

    # 1. Review structural shear walls below roof level
    lower_sws = list(lower_layout.get("shear_walls") or [])
    reviewed_sw = 0
    for lw in lower_sws:
        s = round_point([lw["start"][0] + dx, lw["start"][1] + dy])
        e = round_point([lw["end"][0] + dx, lw["end"][1] + dy])
        L = line_length(s, e)
        if L < 350.0:
            continue
        m = midpoint(s, e)
        if not _inside_roof(m):
            continue
        reviewed_sw += 1
        thk = float(lw.get("thickness") or 200.0)
        # Expose lower wall endpoints as vertical supports under the roof
        lower_support_points.append({"point": s, "wall_id": lw.get("id", "?"), "thickness": thk})
        lower_support_points.append({"point": e, "wall_id": lw.get("id", "?"), "thickness": thk})

        # If this structural wall does NOT continue above the roof level, place a roof beam directly above it
        if _wall_matched_in_upper(lw, roof_shear_walls or [], -dx, -dy, tol=150.0):
            continue
        if _hits_forbidden(s, e):
            continue
        bid = build_member_id(prefix, "RMB", len(roof_beams_above_sw) + 1)
        roof_beams_above_sw.append(
            {
                "id": bid,
                "beam_type": "main_beam_body",
                "generation_source": "roof_beam_above_lower_shear_wall",
                "lower_wall_id": lw.get("id", ""),
                "start": s,
                "end": e,
                "centerline": [s, e],
                "span": round(L, 1),
                "section": _assign_roof_wall_beam_section(L, thk),
            }
        )

    # 2. Review partition/infill wall distributions below when there are no walls above the roof level
    if not roof_infill_walls:
        lower_infill = list(lower_layout.get("infill_wall_centerlines") or []) + list(
            lower_layout.get("replaced_infill_wall_centerlines") or []
        )
        for idx_w, w in enumerate(lower_infill, start=1):
            s = round_point([w["start"][0] + dx, w["start"][1] + dy])
            e = round_point([w["end"][0] + dx, w["end"][1] + dy])
            L = line_length(s, e)
            if L < 500.0:
                continue
            if not _inside_roof(midpoint(s, e)):
                continue
            ref_w = dict(w)
            ref_w["id"] = f"REF-{w.get('id') or f'WALL-{idx_w:03d}'}"
            ref_w["start"] = s
            ref_w["end"] = e
            ref_w["centerline"] = [s, e]
            ref_w["direction"] = normalize_direction(s, e)
            ref_w["length"] = round(L, 1)
            ref_w["from_lower_floor_reference"] = True
            reference_infill_walls.append(ref_w)

    return {
        "roof_beams_above_lower_walls": roof_beams_above_sw,
        "reference_infill_walls": reference_infill_walls,
        "lower_support_points": lower_support_points,
        "audit": {
            "has_walls_above_roof": bool(roof_shear_walls or roof_infill_walls),
            "lower_shear_walls_reviewed": reviewed_sw,
            "beams_placed_above_lower_shear_walls": len(roof_beams_above_sw),
            "reference_infill_walls_from_lower": len(reference_infill_walls),
            "used_open_slab_only_fallback": not bool(
                roof_shear_walls or roof_infill_walls or roof_beams_above_sw or reference_infill_walls
            ),
        },
    }
