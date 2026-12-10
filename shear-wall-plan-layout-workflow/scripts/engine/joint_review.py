# -*- coding: utf-8 -*-
"""Final-layout joint proximity review/merging and overlapping beam/wall prevention."""

from __future__ import annotations

import math
from typing import Any

from geometry_utils import (
    axis_angle_deg,
    convex_hull,
    dot,
    line_intersection,
    line_length,
    midpoint,
    normal_vector,
    normalize_direction,
    point_line_distance,
    point_on_segment,
    polygon_area,
    round_point,
    segment_intersects_polygon_interior,
    unit_vector,
)

PARALLEL_OVERLAP_DOT = 0.96
BEAM_GROUP_PRIORITY = (
    "link_beams",
    "main_beams",
    "validation_beams",
    "edge_beams",
    "cantilever_beams",
    "secondary_beams",
)


def _beam_width_mm(beam: dict[str, Any]) -> float:
    sec = beam.get("section") or {}
    if sec.get("width"):
        return float(sec["width"])
    label = str(sec.get("label") or "")
    if "x" in label.lower():
        try:
            return float(label.lower().split("x")[0])
        except Exception:
            pass
    return 200.0


def _refresh_segment(seg: dict[str, Any]) -> None:
    s, e = round_point(seg["start"]), round_point(seg["end"])
    seg["start"] = s
    seg["end"] = e
    seg["centerline"] = [s, e]
    L = round(line_length(s, e), 1)
    if "span" in seg:
        seg["span"] = L
    if "length" in seg:
        seg["length"] = L
    if "direction" in seg:
        seg["direction"] = normalize_direction(s, e)
    if "angle_deg" in seg:
        seg["angle_deg"] = axis_angle_deg(s, e)
    if "axis_angle_deg" in seg:
        seg["axis_angle_deg"] = axis_angle_deg(s, e)


def _subtract_shadow_intervals(
    seg: dict[str, Any],
    blockers: list[dict[str, Any]],
    min_clearance: float,
    width_fn,
    min_overlap_abs: float = 250.0,
    min_overlap_ratio: float = 0.30,
) -> tuple[list[tuple[list[float], list[float]]], bool]:
    """Subtract longitudinal intervals of seg shadowed by parallel blockers within clearance.

    Returns (remaining_subsegments, was_modified).
    """
    s, e = round_point(seg["start"]), round_point(seg["end"])
    L = line_length(s, e)
    if L <= 1.0:
        return [], True
    d = normalize_direction(s, e)
    n = normal_vector(d)
    t0, t1 = dot(s, d), dot(e, d)
    if t0 > t1:
        s, e = e, s
        t0, t1 = t1, t0
    off_seg = dot(s, n)
    w_seg = _beam_width_mm(seg)

    blocked: list[tuple[float, float]] = []
    for blk in blockers:
        bs, be = blk["start"], blk["end"]
        Lb = line_length(bs, be)
        if Lb <= 1.0:
            continue
        bd = normalize_direction(bs, be)
        if abs(dot(d, bd)) < PARALLEL_OVERLAP_DOT:
            continue
        lat1 = abs(dot(bs, n) - off_seg)
        lat2 = abs(dot(be, n) - off_seg)
        lat_avg = 0.5 * (lat1 + lat2)
        w_blk = float(width_fn(blk))
        eff_clear = max(min_clearance, 0.5 * w_seg + 0.5 * w_blk + 100.0)
        if lat_avg >= eff_clear:
            continue
        b0, b1 = sorted([dot(bs, d), dot(be, d)])
        ov0, ov1 = max(t0, b0), min(t1, b1)
        ov = ov1 - ov0
        if ov >= min(min_overlap_abs, min_overlap_ratio * min(L, Lb)):
            blocked.append((ov0, ov1))

    if not blocked:
        return [(s, e)], False

    # Merge blocked intervals and subtract from [t0, t1]
    blocked.sort()
    merged = [list(blocked[0])]
    for a, b in blocked[1:]:
        if a <= merged[-1][1] + 5.0:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])

    rem: list[tuple[list[float], list[float]]] = []
    cur = t0
    for a, b in merged:
        if a - cur > 10.0:
            ps = round_point([d[0] * cur + n[0] * off_seg, d[1] * cur + n[1] * off_seg])
            pe = round_point([d[0] * a + n[0] * off_seg, d[1] * a + n[1] * off_seg])
            rem.append((ps, pe))
        cur = max(cur, b)
    if t1 - cur > 10.0:
        ps = round_point([d[0] * cur + n[0] * off_seg, d[1] * cur + n[1] * off_seg])
        pe = round_point([d[0] * t1 + n[0] * off_seg, d[1] * t1 + n[1] * off_seg])
        rem.append((ps, pe))
    return rem, True


def prevent_overlapping_beams_and_walls(
    shear_walls: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    params: dict[str, Any] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    """Eliminate or trim any beam overlapping or running too close parallel to a shear wall or higher-priority beam."""
    p = params or {}
    min_bw_clear = float(p.get("min_beam_wall_clearance_mm", 350.0))
    min_bb_clear = float(p.get("min_beam_beam_clearance_mm", 350.0))
    min_rem_by_group = {
        "link_beams": 400.0,
        "main_beams": 600.0,
        "validation_beams": 600.0,
        "edge_beams": 500.0,
        "cantilever_beams": 500.0,
        "secondary_beams": 600.0,
    }

    cleaned: dict[str, list[dict[str, Any]]] = {g: [] for g in BEAM_GROUP_PRIORITY}
    accepted_beams: list[dict[str, Any]] = []
    stats = {"trimmed_vs_wall": 0, "dropped_vs_wall": 0, "trimmed_vs_beam": 0, "dropped_vs_beam": 0}

    for gname in BEAM_GROUP_PRIORITY:
        min_rem = min_rem_by_group[gname]
        # Within the same beam group, keep longer / axis-hosted beams first
        group_list = sorted(
            list(beam_groups.get(gname) or []),
            key=lambda b: (0 if b.get("host_grid_id") else 1, -float(b.get("span") or line_length(b["start"], b["end"]))),
        )
        for beam in group_list:
            # 1. Subtract overlaps against shear walls (walls always take precedence)
            rem_wall, mod_wall = _subtract_shadow_intervals(
                beam,
                shear_walls,
                min_clearance=min_bw_clear,
                width_fn=lambda w: float(w.get("thickness") or 200.0),
            )
            if mod_wall:
                # Re-anchor any trimmed endpoint that lands right next to a blocking shear wall endpoint
                # so trimming never opens a tiny 100..250mm gap in a stairwell or slab boundary.
                reanchored = []
                for ps, pe in rem_wall:
                    if line_length(ps, pe) < min_rem:
                        continue
                    for w in shear_walls:
                        for wp in (w["start"], w["end"]):
                            if 1.0 < line_length(ps, wp) <= 220.0 and line_length(wp, pe) >= min_rem:
                                ps = round_point(wp)
                            elif 1.0 < line_length(pe, wp) <= 220.0 and line_length(ps, wp) >= min_rem:
                                pe = round_point(wp)
                    reanchored.append((ps, pe))
                valid_w = reanchored
                if not valid_w:
                    stats["dropped_vs_wall"] += 1
                    continue
                stats["trimmed_vs_wall"] += 1
            else:
                valid_w = rem_wall

            # 2. Subtract overlaps against already-accepted higher-priority beams
            for idx_w, (ws, we) in enumerate(valid_w):
                cand = dict(beam)
                cand["start"], cand["end"] = ws, we
                _refresh_segment(cand)
                rem_beam, mod_beam = _subtract_shadow_intervals(
                    cand,
                    accepted_beams,
                    min_clearance=min_bb_clear,
                    width_fn=_beam_width_mm,
                )
                if mod_beam:
                    valid_b = [(ps, pe) for ps, pe in rem_beam if line_length(ps, pe) >= min_rem]
                    if not valid_b:
                        stats["dropped_vs_beam"] += 1
                        continue
                    stats["trimmed_vs_beam"] += 1
                else:
                    valid_b = rem_beam

                for idx_b, (bs, be) in enumerate(valid_b):
                    nb = dict(cand)
                    nb["start"], nb["end"] = bs, be
                    _refresh_segment(nb)
                    if len(valid_w) > 1 or len(valid_b) > 1:
                        tag = chr(ord("a") + (idx_w + idx_b) % 26)
                        nb["id"] = f"{beam['id']}-{tag}"
                    cleaned[gname].append(nb)
                    accepted_beams.append(nb)

    return cleaned, stats


def audit_beam_wall_overlaps(
    shear_walls: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    params: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Verify final layout has zero overlapped / too-close parallel beam-wall or beam-beam pairs."""
    p = params or {}
    min_bw_clear = float(p.get("min_beam_wall_clearance_mm", 350.0))
    min_bb_clear = float(p.get("min_beam_beam_clearance_mm", 350.0))

    def _check_pair(a, b, clear_mm, wa, wb):
        L1 = line_length(a["start"], a["end"])
        L2 = line_length(b["start"], b["end"])
        if L1 <= 1.0 or L2 <= 1.0:
            return None
        d1 = normalize_direction(a["start"], a["end"])
        d2 = normalize_direction(b["start"], b["end"])
        if abs(dot(d1, d2)) < PARALLEL_OVERLAP_DOT:
            return None
        n1 = normal_vector(d1)
        off1 = dot(a["start"], n1)
        lat = 0.5 * (abs(dot(b["start"], n1) - off1) + abs(dot(b["end"], n1) - off1))
        eff_clear = max(clear_mm, 0.5 * wa + 0.5 * wb + 100.0)
        if lat >= eff_clear:
            return None
        a0, a1 = sorted([dot(a["start"], d1), dot(a["end"], d1)])
        b0, b1 = sorted([dot(b["start"], d1), dot(b["end"], d1)])
        ov = min(a1, b1) - max(a0, b0)
        if ov >= min(250.0, 0.30 * min(L1, L2)):
            return {"lateral_mm": round(lat, 1), "overlap_mm": round(ov, 1)}
        return None

    bw_hits = []
    for b in all_beams:
        wb = _beam_width_mm(b)
        for w in shear_walls:
            r = _check_pair(b, w, min_bw_clear, wb, float(w.get("thickness") or 200.0))
            if r is not None:
                bw_hits.append({"beam_id": b["id"], "wall_id": w["id"], **r})

    bb_hits = []
    for i in range(len(all_beams)):
        bi = all_beams[i]
        wi = _beam_width_mm(bi)
        for j in range(i + 1, len(all_beams)):
            bj = all_beams[j]
            wj = _beam_width_mm(bj)
            r = _check_pair(bi, bj, min_bb_clear, wi, wj)
            if r is not None:
                bb_hits.append({"beam_a": bi["id"], "beam_b": bj["id"], **r})

    return bw_hits, bb_hits


def review_and_merge_close_joints(
    columns: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    axes: list[dict[str, Any]] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Review plan joints and merge close wall/beam endpoints near columns while preserving directions & offsets.

    - Column-anchored check: if a beam endpoint or wall endpoint lies within < 2 * max(col_width, col_height)
      (capped at joint_merge_max_mm) of a column's location point (and the element's OTHER end is not at that
      same column), merge them into one joint while preserving element direction (via axial extension or parallel
      track shift + recorded offset/eccentricity).
    - Non-column check: reports any remaining close endpoints (<= 250mm) for transparent engineer review.
    """
    p = params or {}
    col_factor = float(p.get("joint_merge_col_factor", 2.0))
    max_merge_mm = float(p.get("joint_merge_max_mm", 1200.0))
    non_col_tol = float(p.get("close_joint_review_tol_mm", 250.0))

    all_beam_refs: list[tuple[str, dict[str, Any]]] = []
    for gname in BEAM_GROUP_PRIORITY:
        for b in beam_groups.get(gname) or []:
            all_beam_refs.append((gname, b))

    col_centers = [c["center"] for c in columns]

    def _is_pinned_to_other_column(pt, ignore_col_id: str) -> bool:
        return any(
            c["id"] != ignore_col_id and line_length(pt, c["center"]) <= 35.0
            for c in columns
        )

    merges: list[dict[str, Any]] = []

    # Pass 1: Column-anchored close-joint review & direction-preserving merge
    for col in columns:
        loc = round_point(col["center"])
        cw = float(col.get("width") or 400.0)
        ch = float(col.get("height") or 400.0)
        merge_rad = min(col_factor * max(cw, ch), max_merge_mm)
        max_perp_shift = min(0.75 * max(cw, ch), 350.0)
        col_merges: list[dict[str, Any]] = []

        # Collect candidate elements (shear walls + beams) with one endpoint close to col["center"]
        candidates: list[tuple[str, dict[str, Any], str, str]] = []
        for sw in shear_walls:
            ds = line_length(sw["start"], loc)
            de = line_length(sw["end"], loc)
            if 1.0 < ds < merge_rad and de >= merge_rad:
                candidates.append(("shear_wall", sw, "start", "end"))
            elif 1.0 < de < merge_rad and ds >= merge_rad:
                candidates.append(("shear_wall", sw, "end", "start"))
        for gname, bm in all_beam_refs:
            ds = line_length(bm["start"], loc)
            de = line_length(bm["end"], loc)
            if 1.0 < ds < merge_rad and de >= merge_rad:
                candidates.append((gname, bm, "start", "end"))
            elif 1.0 < de < merge_rad and ds >= merge_rad:
                candidates.append((gname, bm, "end", "start"))

        # Check if column itself is NOT locked to 2 architectural axes AND has no primary wall/beam already anchored
        has_primary_anchor = any(
            line_length(seg["start"], loc) <= 25.0 or line_length(seg["end"], loc) <= 25.0
            for seg in (list(shear_walls) + list(beam_groups.get("link_beams") or []) + list(beam_groups.get("main_beams") or []))
        )
        primary_cands = [c for c in candidates if c[0] in ("shear_wall", "link_beams", "main_beams")]
        if len(col.get("snapped_axes") or []) < 2 and (not has_primary_anchor) and len(primary_cands) >= 2:
            actual = col.get("actual_center") or loc
            for i in range(len(primary_cands)):
                _, ea, _, _ = primary_cands[i]
                da = normalize_direction(ea["start"], ea["end"])
                for j in range(i + 1, len(primary_cands)):
                    _, eb, _, _ = primary_cands[j]
                    db = normalize_direction(eb["start"], eb["end"])
                    if abs(dot(da, db)) > 0.2:
                        continue
                    inter = line_intersection(ea["start"], ea["end"], eb["start"], eb["end"])
                    if inter is None:
                        continue
                    if (
                        abs(inter[0] - actual[0]) <= 0.5 * cw + 150.0
                        and abs(inter[1] - actual[1]) <= 0.5 * ch + 150.0
                    ):
                        loc = round_point(inter)
                        col["center"] = loc
                        col["ecc_x"] = round(actual[0] - loc[0], 1)
                        col["ecc_y"] = round(actual[1] - loc[1], 1)
                        break

        for kind, elem, end_key, other_key in candidates:
            q = round_point(elem[end_key])
            other = round_point(elem[other_key])
            L = line_length(q, other)
            if L <= 10.0:
                continue
            d = normalize_direction(other, q)
            n = normal_vector(d)
            # Signed perpendicular distance from element centerline to loc
            perp = dot([loc[0] - q[0], loc[1] - q[1]], n)
            abs_perp = abs(perp)
            axial_dist = dot([loc[0] - q[0], loc[1] - q[1]], unit_vector(other, q))

            # Reject if merging would reverse/collapse the element
            if line_length(other, loc) < max(300.0, 0.4 * L):
                continue

            if abs_perp <= 30.0:
                # Pure axial extension/trim -> preserves exact element direction (0 deg tilt)
                elem[end_key] = loc
                _refresh_segment(elem)
                col_merges.append(
                    {
                        "member_id": elem["id"],
                        "member_kind": kind,
                        "mode": "axial_merge",
                        "dist_before_mm": round(line_length(q, loc), 1),
                        "offset_mm": round(-perp, 1),
                    }
                )
            elif abs_perp <= max_perp_shift:
                # Preserve exact element direction by shifting parallel track if other end isn't pinned to another column
                if not _is_pinned_to_other_column(other, col["id"]):
                    shift = [n[0] * perp, n[1] * perp]
                    new_other = round_point([other[0] + shift[0], other[1] + shift[1]])
                    # Ensure shifted other end still lands on a support or stays valid for cantilever
                    elem[end_key] = loc
                    elem[other_key] = new_other
                    ecc_field = "wall_ecc" if kind == "shear_wall" else "beam_ecc"
                    elem[ecc_field] = round(float(elem.get(ecc_field) or 0.0) - perp, 1)
                    _refresh_segment(elem)
                    col_merges.append(
                        {
                            "member_id": elem["id"],
                            "member_kind": kind,
                            "mode": "parallel_track_align",
                            "dist_before_mm": round(line_length(q, loc), 1),
                            "offset_mm": round(-perp, 1),
                        }
                    )
                else:
                    # Other end pinned to another column: only merge directly if angle distortion <= 3.5 deg
                    new_dir = unit_vector(other, loc)
                    old_dir = unit_vector(other, q)
                    cos_ang = max(-1.0, min(1.0, dot(old_dir, new_dir)))
                    ang_deg = math.degrees(math.acos(cos_ang))
                    if ang_deg <= 3.5:
                        elem[end_key] = loc
                        ecc_field = "wall_ecc" if kind == "shear_wall" else "beam_ecc"
                        elem[ecc_field] = round(float(elem.get(ecc_field) or 0.0) - 0.5 * perp, 1)
                        _refresh_segment(elem)
                        col_merges.append(
                            {
                                "member_id": elem["id"],
                                "member_kind": kind,
                                "mode": "small_angle_merge",
                                "dist_before_mm": round(line_length(q, loc), 1),
                                "angle_change_deg": round(ang_deg, 2),
                                "offset_mm": round(-0.5 * perp, 1),
                            }
                        )

        if col_merges:
            merges.append(
                {
                    "anchor_column_id": col["id"],
                    "joint_point": loc,
                    "column_ecc": [col.get("ecc_x", 0.0), col.get("ecc_y", 0.0)],
                    "merged_members": col_merges,
                }
            )

    # Pass 2: Audit remaining close joints across columns, walls, and beams for transparent reporting
    remaining_close: list[dict[str, Any]] = []
    # Check remaining unmerged close endpoints near columns
    for col in columns:
        loc = col["center"]
        merge_rad = min(col_factor * max(float(col.get("width") or 400.0), float(col.get("height") or 400.0)), max_merge_mm)
        for seg_kind, segs in [("shear_wall", shear_walls)] + [(g, beam_groups.get(g) or []) for g in BEAM_GROUP_PRIORITY]:
            for seg in segs:
                ds = line_length(seg["start"], loc)
                de = line_length(seg["end"], loc)
                if 1.0 < ds < merge_rad and de >= merge_rad:
                    remaining_close.append(
                        {"anchor": col["id"], "member_id": seg["id"], "kind": seg_kind, "end": "start", "distance_mm": round(ds, 1)}
                    )
                elif 1.0 < de < merge_rad and ds >= merge_rad:
                    remaining_close.append(
                        {"anchor": col["id"], "member_id": seg["id"], "kind": seg_kind, "end": "end", "distance_mm": round(de, 1)}
                    )

    # Also check non-column beam/wall endpoint pairs within non_col_tol (<= 250mm, distinct elements)
    all_pts: list[tuple[str, str, list[float]]] = []
    for sw in shear_walls:
        all_pts.append((sw["id"], "start", sw["start"]))
        all_pts.append((sw["id"], "end", sw["end"]))
    for gname, bm in all_beam_refs:
        all_pts.append((bm["id"], "start", bm["start"]))
        all_pts.append((bm["id"], "end", bm["end"]))

    seen_pairs = set()
    for i in range(len(all_pts)):
        id_a, end_a, pa = all_pts[i]
        for j in range(i + 1, len(all_pts)):
            id_b, end_b, pb = all_pts[j]
            if id_a == id_b:
                continue
            d = line_length(pa, pb)
            if 1.0 < d <= non_col_tol:
                key = tuple(sorted(((round(pa[0], 0), round(pa[1], 0)), (round(pb[0], 0), round(pb[1], 0)))))
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                remaining_close.append(
                    {"anchor": f"{id_a}:{end_a}", "member_id": f"{id_b}:{end_b}", "kind": "near_endpoints", "distance_mm": round(d, 1)}
                )

    return {
        "merged_joints_count": sum(len(m["merged_members"]) for m in merges),
        "merged_column_clusters": len(merges),
        "merges": merges,
        "remaining_close_joints_count": len(remaining_close),
        "remaining_close_joints": remaining_close[:50],
    }


def unify_column_nodes(
    columns: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    node_tol: float = 300.0,
) -> dict[str, Any]:
    """Strict final column-node unification pass right before slab topology reconstruction (E2).

    - Beams: if an endpoint lies within 0.5 < dist <= node_tol of a column center (and the other end
      is >= node_tol away), snap both coordinates of that endpoint onto the column center.
    - Shear walls: if an endpoint lies within 0.5 < dist <= node_tol of a column center (and the other
      end is >= node_tol away), snap axially along the wall's own centerline (exact column center if
      perpendicular offset <= 25 mm, or orthogonal projection onto wall line) so walls never tilt.
    """
    snapped_beams: list[dict[str, Any]] = []
    snapped_walls: list[dict[str, Any]] = []
    if not columns or node_tol <= 0.5:
        return {"snapped_beam_ends": 0, "snapped_wall_ends": 0, "details": []}

    ordered_cols = sorted(
        columns,
        key=lambda c: (str(c.get("id") or ""), round(float(c["center"][0]), 1), round(float(c["center"][1]), 1)),
    )

    for gname in BEAM_GROUP_PRIORITY:
        for bm in beam_groups.get(gname) or []:
            for end_key, other_key in (("start", "end"), ("end", "start")):
                pt = bm[end_key]
                other = bm[other_key]
                best_col = None
                best_dist = node_tol + 1.0
                for col in ordered_cols:
                    loc = round_point(col["center"])
                    d_end = line_length(pt, loc)
                    if 0.5 < d_end <= node_tol and line_length(other, loc) >= node_tol and d_end < best_dist:
                        best_dist = d_end
                        best_col = col
                if best_col is not None:
                    loc = round_point(best_col["center"])
                    if line_length(other, loc) >= 300.0:
                        # Preserve exact beam orthogonality if snapping causes > 0.5 deg tilt AND `other`
                        # is NOT pinned to another column (shift `other` parallel along its hosting support).
                        old_d = normalize_direction(other, pt)
                        old_n = normal_vector(old_d)
                        perp = dot([loc[0] - pt[0], loc[1] - pt[1]], old_n)
                        other_pinned_to_col = any(
                            c is not best_col and line_length(other, c["center"]) <= 25.0
                            for c in ordered_cols
                        )
                        if abs(perp) > 15.0 and not other_pinned_to_col:
                            cand_other = round_point([other[0] + old_n[0] * perp, other[1] + old_n[1] * perp])
                            # Check cand_other stays on an existing beam or shear wall (watertight)
                            all_sup = list(shear_walls or []) + [
                                ob for g2 in BEAM_GROUP_PRIORITY for ob in (beam_groups.get(g2) or []) if ob is not bm
                            ]
                            if any(point_on_segment(cand_other, sup["start"], sup["end"], tol=25.0) for sup in all_sup):
                                bm[other_key] = cand_other
                                bm["beam_ecc"] = round(float(bm.get("beam_ecc") or 0.0) - perp, 1)
                        bm[end_key] = loc
                        _refresh_segment(bm)
                        snapped_beams.append(
                            {
                                "member_id": bm.get("id", "?"),
                                "group": gname,
                                "end": end_key,
                                "column_id": best_col.get("id", "?"),
                                "dist_before_mm": round(best_dist, 1),
                            }
                        )

    for sw in shear_walls or []:
        for end_key, other_key in (("start", "end"), ("end", "start")):
            pt = sw[end_key]
            other = sw[other_key]
            L = line_length(pt, other)
            if L < 100.0:
                continue
            d = normalize_direction(other, pt)
            n = normal_vector(d)
            best_col = None
            best_dist = node_tol + 1.0
            for col in ordered_cols:
                loc = round_point(col["center"])
                d_end = line_length(pt, loc)
                if 0.5 < d_end <= node_tol and line_length(other, loc) >= node_tol and d_end < best_dist:
                    best_dist = d_end
                    best_col = col
            if best_col is not None:
                loc = round_point(best_col["center"])
                perp = abs(dot([loc[0] - pt[0], loc[1] - pt[1]], n))
                if perp <= 25.0:
                    target = loc
                else:
                    # Stretch axially along the wall's own centerline only (zero wall tilt)
                    proj_t = dot([loc[0] - other[0], loc[1] - other[1]], d)
                    target = round_point([other[0] + d[0] * proj_t, other[1] + d[1] * proj_t])
                if line_length(other, target) >= 100.0 and line_length(pt, target) > 0.5:
                    sw[end_key] = target
                    _refresh_segment(sw)
                    snapped_walls.append(
                        {
                            "member_id": sw.get("id", "?"),
                            "end": end_key,
                            "column_id": best_col.get("id", "?"),
                            "dist_before_mm": round(best_dist, 1),
                            "perp_mm": round(perp, 1),
                        }
                    )

    return {
        "snapped_beam_ends": len(snapped_beams),
        "snapped_wall_ends": len(snapped_walls),
        "details": (snapped_beams + snapped_walls)[:50],
    }


def audit_column_node_unification(
    columns: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    node_tol: float = 300.0,
) -> list[dict[str, Any]]:
    """Verify no beam endpoint sits un-unified within 0.5 < d <= node_tol of a column center (E2)."""
    hits: list[dict[str, Any]] = []
    for col in columns or []:
        loc = col["center"]
        for bm in all_beams or []:
            ds = line_length(bm["start"], loc)
            de = line_length(bm["end"], loc)
            if 0.5 < ds <= node_tol and de >= node_tol:
                hits.append({"column_id": col["id"], "member_id": bm["id"], "end": "start", "distance_mm": round(ds, 1)})
            elif 0.5 < de <= node_tol and ds >= node_tol:
                hits.append({"column_id": col["id"], "member_id": bm["id"], "end": "end", "distance_mm": round(de, 1)})
    return hits


def _project_point_to_segment(pt: list[float], a: list[float], b: list[float]) -> tuple[list[float], float, float]:
    """Return (closest_point, t_clamped, distance) from pt to segment [a, b]."""
    dx = float(b[0]) - float(a[0])
    dy = float(b[1]) - float(a[1])
    L2 = dx * dx + dy * dy
    if L2 <= 1e-9:
        return round_point(a), 0.0, line_length(pt, a)
    t = max(0.0, min(1.0, ((float(pt[0]) - float(a[0])) * dx + (float(pt[1]) - float(a[1])) * dy) / L2))
    proj = round_point([float(a[0]) + t * dx, float(a[1]) + t * dy])
    return proj, t, line_length(pt, proj)


def _enters_forbidden(s: list[float], e: list[float], forbidden_regions: list[dict[str, Any]] | None) -> bool:
    for r in forbidden_regions or []:
        poly = r.get("polygon") or []
        if len(poly) >= 3 and segment_intersects_polygon_interior(s, e, poly):
            return True
    return False


def _building_axis_directions(axes: list[dict[str, Any]] | None) -> list[tuple[list[float], list[dict[str, Any]]]]:
    """Extract unique normalized building axis directions (grouped within 0.5 deg), fallback orthogonal X/Y."""
    groups: list[tuple[list[float], list[dict[str, Any]]]] = []
    # Prefer architectural axes if tagged; otherwise use all axes
    arch = [a for a in (axes or []) if a.get("source") != "shear_wall_axis"]
    src_axes = arch if arch else list(axes or [])
    for ax in src_axes:
        if "start" not in ax or "end" not in ax or line_length(ax["start"], ax["end"]) <= 10.0:
            continue
        d = normalize_direction(ax["start"], ax["end"])
        matched = False
        for gd, gaxes in groups:
            cos_a = min(1.0, abs(dot(d, gd)))
            if math.degrees(math.acos(cos_a)) <= 0.5:
                gaxes.append(ax)
                matched = True
                break
        if not matched:
            groups.append((d, [ax]))
    if not groups:
        groups = [([1.0, 0.0], []), ([0.0, 1.0], [])]
    return groups


def _closest_axis_angle(seg_dir: list[float], axis_groups: list[tuple[list[float], list[dict[str, Any]]]]) -> tuple[float, list[float], list[dict[str, Any]]]:
    best_ang = 90.0
    best_d = [1.0, 0.0]
    best_axes: list[dict[str, Any]] = []
    for gd, gaxes in axis_groups:
        cos_a = min(1.0, abs(dot(seg_dir, gd)))
        ang = math.degrees(math.acos(cos_a))
        if ang < best_ang:
            best_ang = ang
            best_d = gd
            best_axes = gaxes
    return best_ang, best_d, best_axes


def enforce_axis_parallel_alignment(
    shear_walls: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    axes: list[dict[str, Any]] | None,
    columns: list[dict[str, Any]] | None = None,
    forbidden_regions: list[dict[str, Any]] | None = None,
    max_angle_deg: float = 5.0,
    strict_tol_deg: float = 0.02,
) -> dict[str, Any]:
    """HARD RULE: If the angle between any wall/beam axis and the closest building axis is < 5 deg,
    re-align the element strictly parallel (0.000 deg) to that building axis while preserving
    watertight perpendicular connections and updating eccentricities.
    """
    axis_groups = _building_axis_directions(axes)
    aligned_records: list[dict[str, Any]] = []

    all_beam_refs: list[tuple[str, dict[str, Any]]] = []
    for gname in BEAM_GROUP_PRIORITY:
        for b in beam_groups.get(gname) or []:
            all_beam_refs.append((gname, b))

    def _find_col_at(pt: list[float], tol: float = 15.0):
        for c in columns or []:
            if line_length(pt, c["center"]) <= tol:
                return c
        return None

    def _has_wall_end_at(pt: list[float], ignore_elem, tol: float = 15.0) -> bool:
        for w in shear_walls or []:
            if w is ignore_elem:
                continue
            if line_length(pt, w["start"]) <= tol or line_length(pt, w["end"]) <= tol:
                return True
        return False

    def _follow_perpendicular_ends(old_pt: list[float], new_pt: list[float], d_ax: list[float], ignore_elem) -> None:
        """If a perpendicular wall/beam previously terminated at old_pt, extend/trim it axially to new_pt (0 deg tilt)."""
        delta_d = line_length(old_pt, new_pt)
        if delta_d <= 0.5 or delta_d > 300.0:
            return
        for w in shear_walls or []:
            if w is ignore_elem:
                continue
            wd = normalize_direction(w["start"], w["end"])
            if abs(dot(wd, d_ax)) >= 0.25:
                continue
            for ek, ok in (("start", "end"), ("end", "start")):
                if line_length(w[ek], old_pt) <= 15.0:
                    # Project new_pt axially onto w's line so w stays 0 deg straight!
                    t_proj = dot([new_pt[0] - w[ok][0], new_pt[1] - w[ok][1]], unit_vector(w[ok], w[ek]))
                    if t_proj >= 100.0:
                        u_w = unit_vector(w[ok], w[ek])
                        cand = round_point([w[ok][0] + u_w[0] * t_proj, w[ok][1] + u_w[1] * t_proj])
                        if line_length(cand, new_pt) <= 20.0:
                            w[ek] = cand
                            _refresh_segment(w)
        for _, ob in all_beam_refs:
            if ob is ignore_elem:
                continue
            bd = normalize_direction(ob["start"], ob["end"])
            if abs(dot(bd, d_ax)) >= 0.25:
                continue
            for ek, ok in (("start", "end"), ("end", "start")):
                if line_length(ob[ek], old_pt) <= 15.0:
                    t_proj = dot([new_pt[0] - ob[ok][0], new_pt[1] - ob[ok][1]], unit_vector(ob[ok], ob[ek]))
                    if t_proj >= 300.0:
                        u_b = unit_vector(ob[ok], ob[ek])
                        cand = round_point([ob[ok][0] + u_b[0] * t_proj, ob[ok][1] + u_b[1] * t_proj])
                        ns, ne = (cand, ob[ok]) if ek == "start" else (ob[ok], cand)
                        if line_length(cand, new_pt) <= 20.0 and not _enters_forbidden(ns, ne, forbidden_regions):
                            ob[ek] = cand
                            _refresh_segment(ob)

    def _align_element(kind: str, elem: dict[str, Any]) -> None:
        s, e = round_point(elem["start"]), round_point(elem["end"])
        L = line_length(s, e)
        if L <= 10.0:
            return
        d_cur = normalize_direction(s, e)
        ang, d_ax, gaxes = _closest_axis_angle(d_cur, axis_groups)
        if ang <= strict_tol_deg or ang >= max_angle_deg:
            return

        n_ax = normal_vector(d_ax)
        off_s = dot(s, n_ax)
        off_e = dot(e, n_ax)
        off_mid = 0.5 * (off_s + off_e)
        span_off = abs(off_s - off_e)

        col_s = _find_col_at(s)
        col_e = _find_col_at(e)
        wall_s = _has_wall_end_at(s, elem)
        wall_e = _has_wall_end_at(e, elem)

        # Pick target normal offset off_target:
        # 1) Column-anchored end (preferring the column closer to a matching building axis)
        # 2) Shear-wall-anchored end
        # 3) Matching building axis line within span_off + 40 mm
        # 4) Midpoint offset (for unpinned beams/edge beams, or prefer cantilever-supported end)
        def _dist_to_gaxes(off_val: float) -> float:
            if not gaxes:
                return 1e9
            return min(abs(dot(ax["start"], n_ax) - off_val) for ax in gaxes)

        off_target = off_mid
        if col_s is not None and col_e is None:
            off_target = off_s
        elif col_e is not None and col_s is None:
            off_target = off_e
        elif col_s is not None and col_e is not None:
            off_target = off_s if _dist_to_gaxes(off_s) <= _dist_to_gaxes(off_e) else off_e
        elif wall_s and not wall_e:
            off_target = off_s
        elif wall_e and not wall_s:
            off_target = off_e
        else:
            # Check if a building axis runs right between/near s and e
            best_ax_off = None
            best_ax_d = span_off + 40.0
            for ax in gaxes:
                ao = dot(ax["start"], n_ax)
                d_m = abs(ao - off_mid)
                if d_m <= best_ax_d:
                    best_ax_d = d_m
                    best_ax_off = ao
            if best_ax_off is not None:
                off_target = best_ax_off
            else:
                # For edge/cantilever beams, prefer the end anchored on a cantilever/primary beam
                off_target = off_s if abs(off_s - off_mid) <= abs(off_e - off_mid) else off_e

        # Project s and e strictly onto dot(P, n_ax) == off_target
        s_new = round_point([s[0] + n_ax[0] * (off_target - off_s), s[1] + n_ax[1] * (off_target - off_s)])
        e_new = round_point([e[0] + n_ax[0] * (off_target - off_e), e[1] + n_ax[1] * (off_target - off_e)])
        if line_length(s_new, e_new) < max(100.0, 0.5 * L):
            return
        # If forbidden interior is hit by off_target, try the alternate endpoint offset before giving up
        if _enters_forbidden(s_new, e_new, forbidden_regions):
            alt_off = off_e if abs(off_target - off_s) < abs(off_target - off_e) else off_s
            s_alt = round_point([s[0] + n_ax[0] * (alt_off - off_s), s[1] + n_ax[1] * (alt_off - off_s)])
            e_alt = round_point([e[0] + n_ax[0] * (alt_off - off_e), e[1] + n_ax[1] * (alt_off - off_e)])
            if not _enters_forbidden(s_alt, e_alt, forbidden_regions):
                off_target, s_new, e_new = alt_off, s_alt, e_alt
            else:
                return

        # Apply alignment & record eccentricity
        elem["start"] = s_new
        elem["end"] = e_new
        ecc_field = "wall_ecc" if kind == "shear_wall" else "beam_ecc"
        elem[ecc_field] = round(float(elem.get(ecc_field) or 0.0) + (off_mid - off_target), 1)
        _refresh_segment(elem)

        # Follow perpendicular wall/beam endpoints that were previously anchored at s or e,
        # and co-align any collinear shear wall whose endpoint was at s or e when shift <= 0.5 * wall_thickness
        # (keeps the FE axis strictly inside the wall's physical concrete width and avoids 75mm step kinks).
        def _align_collinear_wall_at(old_pt: list[float], new_pt: list[float]):
            shift_d = line_length(old_pt, new_pt)
            if shift_d <= 0.5:
                return
            vec_s = [new_pt[0] - old_pt[0], new_pt[1] - old_pt[1]]
            for w in shear_walls or []:
                if w is elem:
                    continue
                wd = normalize_direction(w["start"], w["end"])
                if abs(dot(wd, d_ax)) < PARALLEL_OVERLAP_DOT:
                    continue
                if line_length(w["start"], old_pt) <= 15.0 or line_length(w["end"], old_pt) <= 15.0:
                    w_thk = float(w.get("thickness") or 200.0)
                    if shift_d <= 0.5 * w_thk + 5.0:
                        ws_old, we_old = round_point(w["start"]), round_point(w["end"])
                        w["start"] = round_point([ws_old[0] + vec_s[0], ws_old[1] + vec_s[1]])
                        w["end"] = round_point([we_old[0] + vec_s[0], we_old[1] + vec_s[1]])
                        w["wall_ecc"] = round(float(w.get("wall_ecc") or 0.0) - dot(vec_s, n_ax), 1)
                        _refresh_segment(w)
                        _follow_perpendicular_ends(ws_old, w["start"], d_ax, w)
                        _follow_perpendicular_ends(we_old, w["end"], d_ax, w)

        _align_collinear_wall_at(s, s_new)
        _align_collinear_wall_at(e, e_new)
        _follow_perpendicular_ends(s, s_new, d_ax, elem)
        _follow_perpendicular_ends(e, e_new, d_ax, elem)

        # If a non-anchor column was moved off by <= 0.5*dim + 150 mm (when BOTH ends were columns), co-align it
        for old_pt, new_pt, col in ((s, s_new, col_s), (e, e_new, col_e)):
            if col is not None and line_length(old_pt, new_pt) > 0.5:
                actual = col.get("actual_center") or col["center"]
                cw, ch = float(col.get("width") or 400.0), float(col.get("height") or 400.0)
                if abs(new_pt[0] - actual[0]) <= 0.5 * cw + 150.0 and abs(new_pt[1] - actual[1]) <= 0.5 * ch + 150.0:
                    if not _has_wall_end_at(old_pt, elem, tol=15.0):
                        col["center"] = new_pt
                        col["ecc_x"] = round(float(actual[0]) - float(new_pt[0]), 1)
                        col["ecc_y"] = round(float(actual[1]) - float(new_pt[1]), 1)

        aligned_records.append(
            {
                "member_id": elem.get("id", "?"),
                "kind": kind,
                "angle_before_deg": round(ang, 2),
                "shift_max_mm": round(max(line_length(s, s_new), line_length(e, e_new)), 1),
            }
        )

    # Align shear walls first, then beams in structural priority order
    for sw in shear_walls or []:
        _align_element("shear_wall", sw)
    for gname, bm in all_beam_refs:
        _align_element(gname, bm)

    return {
        "aligned_count": len(aligned_records),
        "records": aligned_records[:60],
    }


def audit_axis_parallel_alignment(
    shear_walls: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    axes: list[dict[str, Any]] | None,
    max_angle_deg: float = 5.0,
    strict_tol_deg: float = 0.05,
) -> list[dict[str, Any]]:
    """HARD RULE AUDIT: report any wall or beam whose angle to the closest building axis lies in (0.05 deg, 5.0 deg)."""
    axis_groups = _building_axis_directions(axes)
    violations: list[dict[str, Any]] = []
    for kind, items in (("shear_wall", shear_walls or []), ("beam", all_beams or [])):
        for it in items:
            if "start" not in it or "end" not in it or line_length(it["start"], it["end"]) <= 10.0:
                continue
            d = normalize_direction(it["start"], it["end"])
            ang, _, _ = _closest_axis_angle(d, axis_groups)
            if strict_tol_deg < ang < max_angle_deg:
                violations.append(
                    {
                        "member_id": it.get("id", "?"),
                        "kind": kind,
                        "beam_type": it.get("beam_type") if kind == "beam" else "shear_wall",
                        "angle_to_axis_deg": round(ang, 2),
                    }
                )
    return violations


def find_disconnected_joints(
    shear_walls: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    connect_tol: float = 10.0,
    max_report_gap: float = 650.0,
) -> list[dict[str, Any]]:
    """Find non-cantilever beam endpoints that do not touch any other structural segment within connect_tol."""
    segs: list[tuple[str, str, list[float], list[float]]] = [
        (str(w.get("id", "?")), "shear_wall", w["start"], w["end"]) for w in (shear_walls or [])
    ]
    for b in all_beams or []:
        segs.append((str(b.get("id", "?")), str(b.get("beam_type") or "beam"), b["start"], b["end"]))

    disconnected: list[dict[str, Any]] = []
    for i, (id_i, tp_i, s_i, e_i) in enumerate(segs):
        if tp_i in ("shear_wall", "cantilever_beam"):
            continue
        for ek, pt in (("start", s_i), ("end", e_i)):
            connected = False
            best_gap = 1e9
            best_target = None
            for j, (id_j, tp_j, s_j, e_j) in enumerate(segs):
                if i == j:
                    continue
                if point_on_segment(pt, s_j, e_j, tol=connect_tol):
                    connected = True
                    break
                _, _, dist = _project_point_to_segment(pt, s_j, e_j)
                if dist < best_gap:
                    best_gap = dist
                    best_target = id_j
            if not connected and best_gap <= max_report_gap:
                disconnected.append(
                    {
                        "member_id": id_i,
                        "beam_type": tp_i,
                        "end": ek,
                        "point": round_point(pt),
                        "nearest_member_id": best_target,
                        "gap_mm": round(best_gap, 1),
                    }
                )
    return disconnected


def close_disconnected_slab_loops(
    columns: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    forbidden_regions: list[dict[str, Any]] | None = None,
    axes: list[dict[str, Any]] | None = None,
    gap_tol: float = 350.0,
    snap_tol: float = 180.0,
    max_angle_deg: float = 4.0,
    max_passes: int = 3,
) -> dict[str, Any]:
    """Heal disconnected joints (open degree-1 beam endpoints) so boundary beams form closed slab loops.

    Preserves element directions first:
      1. Axial ray extension onto a perpendicular/crossing beam or shear wall (0 deg tilt).
      2. Two-way axial corner extension when two orthogonal beams stop slightly short of their corner.
      3. Collinear facing-endpoint bridge (0 deg tilt, lateral offset <= 40 mm).
      4. Small-angle snap onto nearest column/node/segment within snap_tol ONLY when it does NOT violate
         the < 5 deg axis-parallel hard rule.
    Never lets an extended beam penetrate forbidden hole/stair interiors and never tilts shear walls.
    """
    repairs: list[dict[str, Any]] = []
    connect_tol = 6.0
    axis_groups = _building_axis_directions(axes) if axes is not None else None

    for _pass in range(max_passes):
        all_beam_refs: list[tuple[str, dict[str, Any]]] = []
        for gname in BEAM_GROUP_PRIORITY:
            for b in beam_groups.get(gname) or []:
                all_beam_refs.append((gname, b))

        all_segs: list[tuple[str, dict[str, Any]]] = [("shear_wall", w) for w in (shear_walls or [])] + all_beam_refs
        changed_this_pass = False

        for gname, bm in all_beam_refs:
            if gname == "cantilever_beams":
                continue
            for end_key, other_key in (("start", "end"), ("end", "start")):
                pt = round_point(bm[end_key])
                other = round_point(bm[other_key])
                L = line_length(other, pt)
                if L < 100.0:
                    continue

                # Skip if already watertight onto another structural segment
                already_connected = False
                for kind_j, seg_j in all_segs:
                    if seg_j is bm:
                        continue
                    if point_on_segment(pt, seg_j["start"], seg_j["end"], tol=connect_tol):
                        already_connected = True
                        break
                if already_connected:
                    continue

                out_u = unit_vector(other, pt)
                d_bm = normalize_direction(other, pt)

                # Priority 1: Exact axial ray hit onto a non-parallel beam or shear wall (0 deg tilt!)
                best_axial = None  # (dist, target_pt, target_kind, target_seg, corner_end_key_or_None)
                for kind_j, seg_j in all_segs:
                    if seg_j is bm:
                        continue
                    s_j, e_j = seg_j["start"], seg_j["end"]
                    Lj = line_length(s_j, e_j)
                    if Lj < 50.0:
                        continue
                    d_j = normalize_direction(s_j, e_j)
                    if abs(dot(d_bm, d_j)) >= PARALLEL_OVERLAP_DOT:
                        continue
                    inter = line_intersection(other, pt, s_j, e_j)
                    if inter is None:
                        continue
                    inter = round_point(inter)
                    signed_ext = dot([inter[0] - pt[0], inter[1] - pt[1]], out_u)
                    dist_ext = line_length(pt, inter)
                    # Allow forward extension up to gap_tol or tiny overshoot trim up to 40 mm
                    if signed_ext < -40.0 or dist_ext > gap_tol or dist_ext <= 0.5:
                        continue
                    if line_length(other, inter) < max(300.0, 0.5 * L):
                        continue
                    # Check where inter lies on seg_j
                    proj_j, t_j, dist_to_seg_j = _project_point_to_segment(inter, s_j, e_j)
                    corner_key = None
                    if dist_to_seg_j <= 8.0:
                        cand_pt = inter
                    elif kind_j != "shear_wall" and dist_to_seg_j <= gap_tol:
                        # Corner intersection slightly beyond seg_j's endpoint -> extend seg_j axially too!
                        ds_j = line_length(inter, s_j)
                        de_j = line_length(inter, e_j)
                        corner_key = "start" if ds_j <= de_j else "end"
                        other_j = e_j if corner_key == "start" else s_j
                        # Only extend seg_j forward (not shrinking wildly)
                        if line_length(other_j, inter) < max(300.0, 0.5 * Lj):
                            continue
                        cand_pt = inter
                    elif kind_j == "shear_wall" and dist_to_seg_j <= 35.0:
                        # Snap directly to wall endpoint if very close
                        ds_j = line_length(inter, s_j)
                        de_j = line_length(inter, e_j)
                        cand_pt = round_point(s_j if ds_j <= de_j else e_j)
                    else:
                        continue

                    new_s, new_e = (cand_pt, other) if end_key == "start" else (other, cand_pt)
                    if _enters_forbidden(new_s, new_e, forbidden_regions):
                        continue
                    # Reject axial extension if it would run parallel overlapping a shear wall (< 350 mm)
                    cand_tmp = dict(bm, start=new_s, end=new_e)
                    if audit_beam_wall_overlaps(shear_walls, [cand_tmp])[0]:
                        continue
                    if corner_key is not None:
                        js_new, je_new = (cand_pt, seg_j["end"]) if corner_key == "start" else (seg_j["start"], cand_pt)
                        if _enters_forbidden(js_new, je_new, forbidden_regions):
                            continue
                    score = dist_ext + (0.25 * dist_to_seg_j if corner_key else 0.0)
                    if best_axial is None or score < best_axial[0]:
                        best_axial = (score, cand_pt, kind_j, seg_j, corner_key, dist_ext)

                if best_axial is not None:
                    _, cand_pt, kind_j, seg_j, corner_key, dist_ext = best_axial
                    # If pt is already pinned to a column, either co-relocate the column (updating EccX/EccY)
                    # when safe, or skip pulling the beam off a locked column node.
                    pinned_col = next(
                        (c for c in (columns or []) if line_length(pt, c["center"]) <= 10.0),
                        None,
                    )
                    if pinned_col is not None:
                        actual = pinned_col.get("actual_center") or pinned_col["center"]
                        cw = float(pinned_col.get("width") or 400.0)
                        ch = float(pinned_col.get("height") or 400.0)
                        wall_locked = any(
                            line_length(w["start"], pinned_col["center"]) <= 15.0
                            or line_length(w["end"], pinned_col["center"]) <= 15.0
                            for w in (shear_walls or [])
                        )
                        if (
                            (not wall_locked)
                            and abs(cand_pt[0] - actual[0]) <= 0.5 * cw + 150.0
                            and abs(cand_pt[1] - actual[1]) <= 0.5 * ch + 150.0
                        ):
                            old_col_pt = round_point(pinned_col["center"])
                            pinned_col["center"] = cand_pt
                            pinned_col["ecc_x"] = round(float(actual[0]) - float(cand_pt[0]), 1)
                            pinned_col["ecc_y"] = round(float(actual[1]) - float(cand_pt[1]), 1)
                            # Co-move any other beam endpoint pinned to that same column
                            for _, obm in all_beam_refs:
                                if obm is bm:
                                    continue
                                for oek in ("start", "end"):
                                    if line_length(obm[oek], old_col_pt) <= 10.0:
                                        obm[oek] = cand_pt
                                        _refresh_segment(obm)
                        else:
                            continue
                    bm[end_key] = cand_pt
                    _refresh_segment(bm)
                    mode = "axial_t_extension_with_col_align" if pinned_col is not None else "axial_t_extension"
                    if corner_key is not None:
                        seg_j[corner_key] = cand_pt
                        _refresh_segment(seg_j)
                        mode = "axial_corner_closure"
                    repairs.append(
                        {
                            "member_id": bm.get("id", "?"),
                            "end": end_key,
                            "target_id": seg_j.get("id", "?"),
                            "mode": mode,
                            "gap_closed_mm": round(dist_ext, 1),
                        }
                    )
                    changed_this_pass = True
                    continue

                # Priority 2: Collinear facing-endpoint bridge (0 deg tilt)
                n_bm = normal_vector(d_bm)
                best_collinear = None
                for kind_j, seg_j in all_segs:
                    if seg_j is bm:
                        continue
                    d_j = normalize_direction(seg_j["start"], seg_j["end"])
                    if abs(dot(d_bm, d_j)) < PARALLEL_OVERLAP_DOT:
                        continue
                    for ep_j in (seg_j["start"], seg_j["end"]):
                        dist_ep = line_length(pt, ep_j)
                        if dist_ep <= 0.5 or dist_ep > gap_tol:
                            continue
                        lat = abs(dot([ep_j[0] - pt[0], ep_j[1] - pt[1]], n_bm))
                        fwd = dot([ep_j[0] - pt[0], ep_j[1] - pt[1]], out_u)
                        if lat <= 40.0 and fwd > 0.0:
                            new_s, new_e = (round_point(ep_j), other) if end_key == "start" else (other, round_point(ep_j))
                            if _enters_forbidden(new_s, new_e, forbidden_regions):
                                continue
                            if best_collinear is None or dist_ep < best_collinear[0]:
                                best_collinear = (dist_ep, round_point(ep_j), seg_j)

                if best_collinear is not None:
                    dist_ep, cand_pt, seg_j = best_collinear
                    bm[end_key] = cand_pt
                    _refresh_segment(bm)
                    repairs.append(
                        {
                            "member_id": bm.get("id", "?"),
                            "end": end_key,
                            "target_id": seg_j.get("id", "?"),
                            "mode": "collinear_endpoint_bridge",
                            "gap_closed_mm": round(dist_ep, 1),
                        }
                    )
                    changed_this_pass = True
                    continue

                # Priority 3: Small-angle snap onto nearest structural node or segment projection within snap_tol
                best_snap = None
                for kind_j, seg_j in all_segs:
                    if seg_j is bm:
                        continue
                    proj, _, dist_p = _project_point_to_segment(pt, seg_j["start"], seg_j["end"])
                    if dist_p <= 0.5 or dist_p > snap_tol:
                        continue
                    if line_length(other, proj) < max(300.0, 0.5 * L):
                        continue
                    new_u = unit_vector(other, proj)
                    cos_a = max(-1.0, min(1.0, dot(out_u, new_u)))
                    ang = math.degrees(math.acos(cos_a))
                    if ang > max_angle_deg:
                        continue
                    new_s, new_e = (proj, other) if end_key == "start" else (other, proj)
                    if _enters_forbidden(new_s, new_e, forbidden_regions):
                        continue
                    # Never let small-angle snap violate the < 5 deg axis-parallel hard rule
                    if axis_groups is not None:
                        cand_ang, _, _ = _closest_axis_angle(normalize_direction(new_s, new_e), axis_groups)
                        if 0.05 < cand_ang < 5.0:
                            continue
                    if best_snap is None or dist_p < best_snap[0]:
                        best_snap = (dist_p, proj, seg_j, ang)

                if best_snap is not None:
                    dist_p, cand_pt, seg_j, ang = best_snap
                    bm[end_key] = cand_pt
                    _refresh_segment(bm)
                    repairs.append(
                        {
                            "member_id": bm.get("id", "?"),
                            "end": end_key,
                            "target_id": seg_j.get("id", "?"),
                            "mode": "small_angle_loop_snap",
                            "gap_closed_mm": round(dist_p, 1),
                            "angle_change_deg": round(ang, 2),
                        }
                    )
                    changed_this_pass = True

        if not changed_this_pass:
            break

    return {
        "repairs_count": len(repairs),
        "repairs": repairs[:60],
    }


def evaluate_slab_area_coverage(
    slabs: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    min_area_coverage_ratio: float = 0.85,
    min_frame_closure_ratio: float = 0.80,
) -> dict[str, Any]:
    """Confirm that generated slabs cover the majority of the plan surrounded by boundary beams & walls.

    Computes:
      - slab_area_m2: total area of closed planar slabs generated from the framing network.
      - reference_enclosed_area_m2: enclosed area obtained when any remaining near-gaps (<= 800 mm)
        in the framing network are virtually bridged (so missing bays caused by disconnected joints
        immediately lower slab_area_coverage_ratio below 0.85!).
      - closed_frame_length_ratio: fraction of non-cantilever beam length bounding at least one slab.
      - disconnected_joints: remaining open endpoints within <= 650 mm of another element.
    """
    from slab_topology import build_slabs_from_supports

    slab_area_mm2 = sum(float(s.get("area") or 0.0) for s in (slabs or []))
    slab_area_m2 = round(slab_area_mm2 / 1e6, 2)

    non_cant_beams = [b for b in (all_beams or []) if b.get("beam_type") != "cantilever_beam"]
    hull_pts = [p for w in (shear_walls or []) for p in (w["start"], w["end"])] + [
        p for b in non_cant_beams for p in (b["start"], b["end"])
    ]
    hull_area_m2 = round(polygon_area(convex_hull(hull_pts)) / 1e6, 2) if len(hull_pts) >= 3 else 0.0

    # Measure fraction of non-cantilever beam length that actually bounds a closed slab
    total_beam_len = 0.0
    closed_beam_len = 0.0
    for b in non_cant_beams:
        L = line_length(b["start"], b["end"])
        if L <= 1.0:
            continue
        total_beam_len += L
        mid = midpoint(b["start"], b["end"])
        bounds_slab = False
        for s in slabs or []:
            poly = s.get("polygon") or []
            for idx in range(len(poly)):
                p1, p2 = poly[idx], poly[(idx + 1) % len(poly)]
                if point_on_segment(mid, p1, p2, tol=25.0):
                    bounds_slab = True
                    break
            if bounds_slab:
                break
        if bounds_slab:
            closed_beam_len += L
    frame_closure_ratio = (closed_beam_len / total_beam_len) if total_beam_len > 1.0 else (1.0 if slabs else 0.0)

    # Virtual-bridged reference area: clone segments & bridge any remaining near-gaps up to 800 mm
    disconnected = find_disconnected_joints(shear_walls, all_beams, connect_tol=10.0, max_report_gap=650.0)
    ref_area_mm2 = slab_area_mm2
    if disconnected or (hull_area_m2 > 0.0 and slab_area_m2 < 0.50 * hull_area_m2):
        # Clone into temporary groups and run aggressive virtual closure (up to 800 mm) to reveal unclosed bays
        cloned_walls = [dict(w, start=list(w["start"]), end=list(w["end"])) for w in (shear_walls or [])]
        cloned_groups: dict[str, list[dict[str, Any]]] = {g: [] for g in BEAM_GROUP_PRIORITY}
        for b in all_beams or []:
            bt = b.get("beam_type")
            g = "cantilever_beams" if bt == "cantilever_beam" else "main_beams"
            cloned_groups[g].append(dict(b, start=list(b["start"]), end=list(b["end"])))
        close_disconnected_slab_loops(
            [],
            cloned_walls,
            cloned_groups,
            forbidden_regions=None,
            gap_tol=800.0,
            snap_tol=600.0,
            max_angle_deg=20.0,
            max_passes=3,
        )
        virt_beams = cloned_groups["main_beams"] + cloned_groups["cantilever_beams"]
        virt_slabs = build_slabs_from_supports(cloned_walls + virt_beams)
        virt_area_mm2 = sum(float(s.get("area") or 0.0) for s in virt_slabs)
        ref_area_mm2 = max(ref_area_mm2, virt_area_mm2)

    # Sanity floor when slabs completely failed to close despite a valid framing hull
    if ref_area_mm2 <= 1e-3 and hull_area_m2 > 1.0:
        ref_area_mm2 = 0.70 * hull_area_m2 * 1e6

    ref_area_m2 = round(ref_area_mm2 / 1e6, 2)
    area_coverage_ratio = (slab_area_mm2 / ref_area_mm2) if ref_area_mm2 > 1e-3 else 0.0

    errors: list[str] = []
    if ref_area_m2 > 0.0 and area_coverage_ratio < min_area_coverage_ratio:
        errors.append(
            f"Generated slab area ({slab_area_m2:.2f} m^2) covers only {area_coverage_ratio * 100:.1f}% "
            f"of enclosed framing area ({ref_area_m2:.2f} m^2 < {min_area_coverage_ratio * 100:.0f}% threshold); "
            f"check {len(disconnected)} disconnected joint(s)."
        )
    if total_beam_len > 1.0 and frame_closure_ratio < min_frame_closure_ratio:
        errors.append(
            f"Only {frame_closure_ratio * 100:.1f}% of non-cantilever beam length bounds closed slabs "
            f"(< {min_frame_closure_ratio * 100:.0f}% threshold); check disconnected boundary joints."
        )

    return {
        "slab_area_m2": slab_area_m2,
        "reference_enclosed_area_m2": ref_area_m2,
        "framing_hull_area_m2": hull_area_m2,
        "slab_area_coverage_ratio": round(area_coverage_ratio, 4),
        "closed_frame_length_ratio": round(frame_closure_ratio, 4),
        "remaining_disconnected_joints_count": len(disconnected),
        "remaining_disconnected_joints": disconnected[:30],
        "slab_coverage_errors": errors,
        "slab_coverage_passed": len(errors) == 0,
    }


def _round_up_step(val: float, step: int) -> int:
    return int(math.ceil(float(val) / float(step)) * step)


def harmonize_structural_sections(
    slabs: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    is_roof: bool = False,
) -> dict[str, Any]:
    """Structural-design section harmonization pass (GB 50010 / JGJ 3):

    1. Primary-vs-secondary depth hierarchy: every supporting primary/edge/cantilever beam must be at least
       as deep as (ideally >= 50 mm deeper than) any secondary beam framing into it (h_primary >= h_secondary).
    2. Cantilever span-to-depth control: h_CB >= max(450, ceil50(L_cb / 6.0)).
    3. Slab span-to-thickness & roof minimum control: h_slab >= ceil10(short_span / 35), roof >= 120 mm.
    """
    bumped_primary = 0
    bumped_cantilever = 0
    bumped_slabs = 0

    primary_list = (
        list(beam_groups.get("main_beams") or [])
        + list(beam_groups.get("validation_beams") or [])
        + list(beam_groups.get("edge_beams") or [])
        + list(beam_groups.get("cantilever_beams") or [])
    )
    secondary_list = list(beam_groups.get("secondary_beams") or [])

    # 1. Cantilever span-to-depth check (L / h <= 6.0)
    for cb in beam_groups.get("cantilever_beams") or []:
        span = float(cb.get("span") or line_length(cb["start"], cb["end"]))
        sec = cb.get("section") or {"width": 250, "depth": 500, "label": "250x500"}
        cur_d = int(sec.get("depth") or 500)
        req_d = max(450, min(850, _round_up_step(span / 6.0, 50)))
        if cur_d < req_d:
            sec["depth"] = req_d
            sec["label"] = f"{int(sec.get('width') or 250)}x{req_d}"
            cb["section"] = sec
            bumped_cantilever += 1

    # 2. Primary-vs-secondary depth hierarchy (supporting primary beam depth >= secondary beam depth + 50 mm)
    for sb in secondary_list:
        sb_sec = sb.get("section") or {}
        sb_d = int(sb_sec.get("depth") or 400)
        for pt in (sb["start"], sb["end"]):
            for pb in primary_list:
                if point_on_segment(pt, pb["start"], pb["end"], tol=25.0):
                    pb_sec = pb.get("section") or {"width": 250, "depth": 500, "label": "250x500"}
                    pb_d = int(pb_sec.get("depth") or 500)
                    if pb_d < sb_d:
                        new_d = min(850, _round_up_step(sb_d + 50, 50))
                        pb_sec["depth"] = new_d
                        pb_sec["label"] = f"{int(pb_sec.get('width') or 250)}x{new_d}"
                        pb["section"] = pb_sec
                        bumped_primary += 1

    # 3. Slab thickness code check (short_span / h <= 35, roof >= 120 mm)
    for sl in slabs or []:
        if sl.get("room_is_hole"):
            continue
        short_s = float(sl.get("short_span") or 0.0)
        cur_t = int(sl.get("thickness") or 110)
        req_t = max(120 if is_roof else 110, _round_up_step(short_s / 35.0, 10) if short_s > 0 else 110)
        if cur_t < req_t:
            sl["thickness"] = req_t
            bumped_slabs += 1

    return {
        "bumped_primary_beams": bumped_primary,
        "bumped_cantilever_beams": bumped_cantilever,
        "bumped_slabs": bumped_slabs,
    }


def run_engineering_design_audit(
    slabs: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    columns: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    load_summary: dict[str, Any] | None = None,
    is_roof: bool = False,
) -> dict[str, Any]:
    """Produce a pre-YJK structural engineer's design check summary (L/h, l0/h, hierarchy, gravity loads)."""
    prim = [b for b in (all_beams or []) if b.get("beam_type") in ("main_beam_body", "edge_beam", "cantilever_beam")]
    sec = [b for b in (all_beams or []) if b.get("beam_type") == "secondary_beam"]

    sec_deeper_hits = 0
    for sb in sec:
        sd = int((sb.get("section") or {}).get("depth") or 400)
        for pt in (sb["start"], sb["end"]):
            for pb in prim:
                if point_on_segment(pt, pb["start"], pb["end"], tol=25.0):
                    if sd > int((pb.get("section") or {}).get("depth") or 500):
                        sec_deeper_hits += 1
                        break

    main_lh = [
        round(line_length(b["start"], b["end"]) / max(float((b.get("section") or {}).get("depth") or 500.0), 1.0), 2)
        for b in prim
        if b.get("beam_type") == "main_beam_body"
    ]
    sec_lh = [
        round(line_length(b["start"], b["end"]) / max(float((b.get("section") or {}).get("depth") or 400.0), 1.0), 2)
        for b in sec
    ]

    non_hole = [s for s in (slabs or []) if not s.get("room_is_hole")]
    slab_l0_h = [
        round(float(s.get("short_span") or 0.0) / max(float(s.get("thickness") or 110.0), 1.0), 1)
        for s in non_hole
        if float(s.get("short_span") or 0.0) > 0
    ]
    total_area_m2 = sum(float(s.get("area") or 0.0) for s in non_hole) / 1e6
    total_dead_kn = sum((float(s.get("area") or 0.0) / 1e6) * float(s.get("dead") or 0.0) for s in non_hole)
    total_live_kn = sum((float(s.get("area") or 0.0) / 1e6) * float(s.get("live") or 0.0) for s in non_hole)
    beam_part_kn = float((load_summary or {}).get("beam_load_total_kn") or 0.0)

    min_roof_ok = (not is_roof) or all(int(s.get("thickness") or 0) >= 120 for s in non_hole)
    warnings: list[str] = []
    if sec_deeper_hits > 0:
        warnings.append(f"{sec_deeper_hits} secondary beam end(s) deeper than supporting primary beam.")
    if slab_l0_h and max(slab_l0_h) > 36.0:
        warnings.append(f"Max slab span/thickness ratio {max(slab_l0_h):.1f} exceeds 36.0.")
    if not min_roof_ok:
        warnings.append("One or more roof slabs have thickness < 120 mm.")

    return {
        "secondary_deeper_than_primary_count": sec_deeper_hits,
        "main_beam_span_depth_range": [min(main_lh), max(main_lh)] if main_lh else [0.0, 0.0],
        "secondary_beam_span_depth_range": [min(sec_lh), max(sec_lh)] if sec_lh else [0.0, 0.0],
        "max_slab_span_thickness_ratio": max(slab_l0_h) if slab_l0_h else 0.0,
        "min_roof_thickness_ok": min_roof_ok,
        "avg_floor_dead_kpa": round(total_dead_kn / total_area_m2, 2) if total_area_m2 > 0 else 0.0,
        "avg_floor_live_kpa": round(total_live_kn / total_area_m2, 2) if total_area_m2 > 0 else 0.0,
        "total_floor_gravity_kn": round(total_dead_kn + total_live_kn + beam_part_kn, 1),
        "warnings": warnings,
    }
