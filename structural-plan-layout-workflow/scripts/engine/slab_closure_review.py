# -*- coding: utf-8 -*-
"""Slab-area coverage confirmation and disconnected-joint loop closure for frame structures.

Ensures generated slabs cover the majority of the plan enclosed by boundary beams. When open/dangling
joints (close endpoints that fail to form a closed planar loop) are detected, automatically repairs
beam endpoints (axial T-extension, two-way axial corner closure, collinear bridge, or small-angle
snap with column co-alignment) while strictly respecting forbidden hole/stair interiors.
"""

from __future__ import annotations

import math
from typing import Any

from main_beam_layout import point_in_polygon
from slab_topology import build_slab_topology

PARALLEL_DOT = 0.96
FRAME_BEAM_GROUPS = ("main_beams", "validation_beams", "edge_beams", "cantilever_beams", "secondary_beams")


def _len(a, b) -> float:
    return math.hypot(float(b[0]) - float(a[0]), float(b[1]) - float(a[1]))


def _round_pt(p) -> list[float]:
    return [round(float(p[0]), 3), round(float(p[1]), 3)]


def _unit(a, b) -> list[float]:
    dx, dy = float(b[0]) - float(a[0]), float(b[1]) - float(a[1])
    L = math.hypot(dx, dy)
    return [dx / L, dy / L] if L > 1e-9 else [0.0, 0.0]


def _norm_dir(a, b) -> list[float]:
    u = _unit(a, b)
    if u[0] < -1e-9 or (abs(u[0]) <= 1e-9 and u[1] < 0):
        return [-u[0], -u[1]]
    return u


def _dot(a, b) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1])


def _mid(a, b) -> list[float]:
    return [0.5 * (float(a[0]) + float(b[0])), 0.5 * (float(a[1]) + float(b[1]))]


def _proj_seg(pt, a, b) -> tuple[list[float], float, float]:
    dx, dy = float(b[0]) - float(a[0]), float(b[1]) - float(a[1])
    L2 = dx * dx + dy * dy
    if L2 <= 1e-9:
        return _round_pt(a), 0.0, _len(pt, a)
    t = max(0.0, min(1.0, ((float(pt[0]) - float(a[0])) * dx + (float(pt[1]) - float(a[1])) * dy) / L2))
    proj = _round_pt([float(a[0]) + t * dx, float(a[1]) + t * dy])
    return proj, t, _len(pt, proj)


def _point_on_seg(pt, a, b, tol: float = 10.0) -> bool:
    _, _, d = _proj_seg(pt, a, b)
    return d <= tol


def _line_intersection(p1, p2, p3, p4) -> list[float] | None:
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    x3, y3 = float(p3[0]), float(p3[1])
    x4, y4 = float(p4[0]), float(p4[1])
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return _round_pt([px, py])


def _point_on_poly_edge(pt, poly, tol: float = 5.0) -> bool:
    n = len(poly)
    for i in range(n):
        if _point_on_seg(pt, poly[i], poly[(i + 1) % n], tol=tol):
            return True
    return False


def _enters_forbidden(s, e, forbidden_regions: list[dict[str, Any]] | None) -> bool:
    for r in forbidden_regions or []:
        poly = r.get("polygon") or []
        if len(poly) < 3:
            continue
        m = _mid(s, e)
        if _point_on_poly_edge(s, poly) and _point_on_poly_edge(e, poly) and _point_on_poly_edge(m, poly):
            continue
        for step in range(1, 9):
            t = step / 9.0
            q = [float(s[0]) + (float(e[0]) - float(s[0])) * t, float(s[1]) + (float(e[1]) - float(s[1])) * t]
            if point_in_polygon(q, poly) and not _point_on_poly_edge(q, poly):
                return True
    return False


def _poly_area(poly) -> float:
    if len(poly) < 3:
        return 0.0
    area = 0.0
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        area += float(p[0]) * float(q[1]) - float(q[0]) * float(p[1])
    return abs(area) * 0.5


def _convex_hull(points: list[list[float]]) -> list[list[float]]:
    pts = sorted({(round(float(p[0]), 2), round(float(p[1]), 2)) for p in points})
    if len(pts) <= 2:
        return [[p[0], p[1]] for p in pts]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return [[p[0], p[1]] for p in (lower[:-1] + upper[:-1])]


def _refresh_beam(bm: dict[str, Any]) -> None:
    s, e = _round_pt(bm["start"]), _round_pt(bm["end"])
    bm["start"] = s
    bm["end"] = e
    bm["centerline"] = [s, e]
    L = round(_len(s, e), 1)
    if "span" in bm:
        bm["span"] = L
    if "length" in bm:
        bm["length"] = L


def find_disconnected_frame_joints(
    all_beams: list[dict[str, Any]],
    connect_tol: float = 10.0,
    max_report_gap: float = 650.0,
) -> list[dict[str, Any]]:
    """Find non-cantilever beam endpoints that do not meet any other beam within connect_tol."""
    disconnected: list[dict[str, Any]] = []
    beams = list(all_beams or [])
    for i, bi in enumerate(beams):
        if bi.get("beam_type") == "cantilever_beam":
            continue
        for ek in ("start", "end"):
            pt = bi[ek]
            connected = False
            best_gap = 1e9
            best_target = None
            for j, bj in enumerate(beams):
                if i == j:
                    continue
                if _point_on_seg(pt, bj["start"], bj["end"], tol=connect_tol):
                    connected = True
                    break
                _, _, dist = _proj_seg(pt, bj["start"], bj["end"])
                if dist < best_gap:
                    best_gap = dist
                    best_target = str(bj.get("id", "?"))
            if not connected and best_gap <= max_report_gap:
                disconnected.append(
                    {
                        "member_id": str(bi.get("id", "?")),
                        "beam_type": str(bi.get("beam_type") or "beam"),
                        "end": ek,
                        "point": _round_pt(pt),
                        "nearest_member_id": best_target,
                        "gap_mm": round(best_gap, 1),
                    }
                )
    return disconnected


def _building_axis_directions(axes: list[dict[str, Any]] | None) -> list[tuple[list[float], list[dict[str, Any]]]]:
    groups: list[tuple[list[float], list[dict[str, Any]]]] = []
    for ax in axes or []:
        if "start" not in ax or "end" not in ax or _len(ax["start"], ax["end"]) <= 10.0:
            continue
        d = _norm_dir(ax["start"], ax["end"])
        matched = False
        for gd, gaxes in groups:
            if math.degrees(math.acos(min(1.0, abs(_dot(d, gd))))) <= 0.5:
                gaxes.append(ax)
                matched = True
                break
        if not matched:
            groups.append((d, [ax]))
    return groups or [([1.0, 0.0], []), ([0.0, 1.0], [])]


def _closest_axis_angle(seg_dir: list[float], axis_groups: list[tuple[list[float], list[dict[str, Any]]]]) -> tuple[float, list[float], list[dict[str, Any]]]:
    best_ang, best_d, best_axes = 90.0, [1.0, 0.0], []
    for gd, gaxes in axis_groups:
        ang = math.degrees(math.acos(min(1.0, abs(_dot(seg_dir, gd)))))
        if ang < best_ang:
            best_ang, best_d, best_axes = ang, gd, gaxes
    return best_ang, best_d, best_axes


def enforce_frame_axis_parallel_alignment(
    beam_groups: dict[str, list[dict[str, Any]]],
    axes: list[dict[str, Any]] | None,
    columns: list[dict[str, Any]] | None = None,
    forbidden_regions: list[dict[str, Any]] | None = None,
    max_angle_deg: float = 5.0,
    strict_tol_deg: float = 0.02,
) -> dict[str, Any]:
    """HARD RULE (< 5 deg): Align every frame beam within < 5 deg of the closest building axis strictly parallel."""
    axis_groups = _building_axis_directions(axes)
    records: list[dict[str, Any]] = []
    all_refs = [(g, b) for g in FRAME_BEAM_GROUPS for b in (beam_groups.get(g) or [])]

    def _find_col(pt, tol=15.0):
        return next((c for c in (columns or []) if c.get("center") and _len(pt, c["center"]) <= tol), None)

    def _follow_perp(old_pt, new_pt, d_ax, ignore_bm):
        if _len(old_pt, new_pt) <= 0.5 or _len(old_pt, new_pt) > 300.0:
            return
        for _, ob in all_refs:
            if ob is ignore_bm:
                continue
            if abs(_dot(_norm_dir(ob["start"], ob["end"]), d_ax)) >= 0.25:
                continue
            for ek, ok in (("start", "end"), ("end", "start")):
                if _len(ob[ek], old_pt) <= 15.0:
                    u = _unit(ob[ok], ob[ek])
                    t_p = _dot([new_pt[0] - ob[ok][0], new_pt[1] - ob[ok][1]], u)
                    if t_p >= 300.0:
                        cand = _round_pt([ob[ok][0] + u[0] * t_p, ob[ok][1] + u[1] * t_p])
                        ns, ne = (cand, ob[ok]) if ek == "start" else (ob[ok], cand)
                        if _len(cand, new_pt) <= 20.0 and not _enters_forbidden(ns, ne, forbidden_regions):
                            ob[ek] = cand
                            _refresh_beam(ob)

    for gname, bm in all_refs:
        if "start" not in bm or "end" not in bm:
            continue
        s, e = _round_pt(bm["start"]), _round_pt(bm["end"])
        L = _len(s, e)
        if L <= 10.0:
            continue
        ang, d_ax, gaxes = _closest_axis_angle(_norm_dir(s, e), axis_groups)
        if ang <= strict_tol_deg or ang >= max_angle_deg:
            continue
        n_ax = [-d_ax[1], d_ax[0]]
        off_s, off_e = _dot(s, n_ax), _dot(e, n_ax)
        off_mid = 0.5 * (off_s + off_e)
        col_s, col_e = _find_col(s), _find_col(e)
        def _dist_ax(v):
            return min((abs(_dot(ax["start"], n_ax) - v) for ax in gaxes), default=1e9)
        if col_s and not col_e:
            off_t = off_s
        elif col_e and not col_s:
            off_t = off_e
        elif col_s and col_e:
            off_t = off_s if _dist_ax(off_s) <= _dist_ax(off_e) else off_e
        else:
            best_ao, best_d = None, abs(off_s - off_e) + 40.0
            for ax in gaxes:
                ao = _dot(ax["start"], n_ax)
                if abs(ao - off_mid) <= best_d:
                    best_d, best_ao = abs(ao - off_mid), ao
            off_t = best_ao if best_ao is not None else off_mid
        s_new = _round_pt([s[0] + n_ax[0] * (off_t - off_s), s[1] + n_ax[1] * (off_t - off_s)])
        e_new = _round_pt([e[0] + n_ax[0] * (off_t - off_e), e[1] + n_ax[1] * (off_t - off_e)])
        if _len(s_new, e_new) < max(100.0, 0.5 * L):
            continue
        if _enters_forbidden(s_new, e_new, forbidden_regions):
            alt = off_e if abs(off_t - off_s) < abs(off_t - off_e) else off_s
            sa = _round_pt([s[0] + n_ax[0] * (alt - off_s), s[1] + n_ax[1] * (alt - off_s)])
            ea = _round_pt([e[0] + n_ax[0] * (alt - off_e), e[1] + n_ax[1] * (alt - off_e)])
            if not _enters_forbidden(sa, ea, forbidden_regions):
                off_t, s_new, e_new = alt, sa, ea
            else:
                continue
        bm["start"], bm["end"] = s_new, e_new
        bm["beam_ecc"] = round(float(bm.get("beam_ecc") or 0.0) + (off_mid - off_t), 1)
        _refresh_beam(bm)
        _follow_perp(s, s_new, d_ax, bm)
        _follow_perp(e, e_new, d_ax, bm)
        for old_pt, new_pt, col in ((s, s_new, col_s), (e, e_new, col_e)):
            if col is not None and _len(old_pt, new_pt) > 0.5:
                actual = col.get("actual_center") or col["center"]
                cw, ch = float(col.get("width") or 400.0), float(col.get("height") or 400.0)
                if abs(new_pt[0] - actual[0]) <= 0.5 * cw + 150.0 and abs(new_pt[1] - actual[1]) <= 0.5 * ch + 150.0:
                    col["center"] = new_pt
                    col["ecc_x"] = round(float(actual[0]) - float(new_pt[0]), 1)
                    col["ecc_y"] = round(float(actual[1]) - float(new_pt[1]), 1)
        records.append({"member_id": bm.get("id", "?"), "group": gname, "angle_before_deg": round(ang, 2)})
    return {"aligned_count": len(records), "records": records[:60]}


def audit_frame_axis_parallel_alignment(
    all_beams: list[dict[str, Any]],
    axes: list[dict[str, Any]] | None,
    max_angle_deg: float = 5.0,
    strict_tol_deg: float = 0.05,
) -> list[dict[str, Any]]:
    """HARD RULE AUDIT: report any frame beam whose angle to the closest building axis lies in (0.05 deg, 5.0 deg)."""
    axis_groups = _building_axis_directions(axes)
    hits: list[dict[str, Any]] = []
    for bm in all_beams or []:
        if "start" not in bm or "end" not in bm or _len(bm["start"], bm["end"]) <= 10.0:
            continue
        ang, _, _ = _closest_axis_angle(_norm_dir(bm["start"], bm["end"]), axis_groups)
        if strict_tol_deg < ang < max_angle_deg:
            hits.append({"member_id": bm.get("id", "?"), "beam_type": bm.get("beam_type", "beam"), "angle_to_axis_deg": round(ang, 2)})
    return hits


def close_disconnected_frame_loops(
    columns: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    forbidden_regions: list[dict[str, Any]] | None = None,
    axes: list[dict[str, Any]] | None = None,
    gap_tol: float = 350.0,
    snap_tol: float = 180.0,
    max_angle_deg: float = 4.0,
    max_passes: int = 3,
) -> dict[str, Any]:
    """Repair disconnected joints on frame beams (axial T-extension, axial corner closure, collinear bridge, small-angle snap)."""
    repairs: list[dict[str, Any]] = []
    connect_tol = 6.0
    axis_groups = _building_axis_directions(axes) if axes is not None else None

    for _ in range(max_passes):
        all_refs: list[tuple[str, dict[str, Any]]] = []
        for gname in FRAME_BEAM_GROUPS:
            for b in beam_groups.get(gname) or []:
                all_refs.append((gname, b))

        changed = False
        for gname, bm in all_refs:
            if gname == "cantilever_beams":
                continue
            for end_key, other_key in (("start", "end"), ("end", "start")):
                pt = _round_pt(bm[end_key])
                other = _round_pt(bm[other_key])
                L = _len(other, pt)
                if L < 100.0:
                    continue
                if any(obm is not bm and _point_on_seg(pt, obm["start"], obm["end"], tol=connect_tol) for _, obm in all_refs):
                    continue

                out_u = _unit(other, pt)
                d_bm = _norm_dir(other, pt)
                n_bm = [-d_bm[1], d_bm[0]]

                # Priority 1: Axial ray hit onto non-parallel beam (including two-way corner closure)
                best_axial = None
                for _, obm in all_refs:
                    if obm is bm:
                        continue
                    s_j, e_j = obm["start"], obm["end"]
                    Lj = _len(s_j, e_j)
                    if Lj < 50.0:
                        continue
                    d_j = _norm_dir(s_j, e_j)
                    if abs(_dot(d_bm, d_j)) >= PARALLEL_DOT:
                        continue
                    inter = _line_intersection(other, pt, s_j, e_j)
                    if inter is None:
                        continue
                    signed_ext = _dot([inter[0] - pt[0], inter[1] - pt[1]], out_u)
                    dist_ext = _len(pt, inter)
                    if signed_ext < -40.0 or dist_ext > gap_tol or dist_ext <= 0.5:
                        continue
                    if _len(other, inter) < max(300.0, 0.5 * L):
                        continue
                    _, _, dist_j = _proj_seg(inter, s_j, e_j)
                    corner_key = None
                    if dist_j <= 8.0:
                        cand = inter
                    elif dist_j <= gap_tol:
                        corner_key = "start" if _len(inter, s_j) <= _len(inter, e_j) else "end"
                        other_j = e_j if corner_key == "start" else s_j
                        if _len(other_j, inter) < max(300.0, 0.5 * Lj):
                            continue
                        cand = inter
                    else:
                        continue
                    ns, ne = (cand, other) if end_key == "start" else (other, cand)
                    if _enters_forbidden(ns, ne, forbidden_regions):
                        continue
                    if corner_key is not None:
                        js, je = (cand, obm["end"]) if corner_key == "start" else (obm["start"], cand)
                        if _enters_forbidden(js, je, forbidden_regions):
                            continue
                    score = dist_ext + (0.25 * dist_j if corner_key else 0.0)
                    if best_axial is None or score < best_axial[0]:
                        best_axial = (score, cand, obm, corner_key, dist_ext)

                if best_axial is not None:
                    _, cand, obm, corner_key, dist_ext = best_axial
                    pinned_col = next((c for c in (columns or []) if _len(pt, c["center"]) <= 10.0), None)
                    if pinned_col is not None:
                        actual = pinned_col.get("actual_center") or pinned_col["center"]
                        cw = float(pinned_col.get("width") or 400.0)
                        ch = float(pinned_col.get("height") or 400.0)
                        if abs(cand[0] - actual[0]) <= 0.5 * cw + 150.0 and abs(cand[1] - actual[1]) <= 0.5 * ch + 150.0:
                            old_pt = _round_pt(pinned_col["center"])
                            pinned_col["center"] = cand
                            pinned_col["ecc_x"] = round(float(actual[0]) - float(cand[0]), 1)
                            pinned_col["ecc_y"] = round(float(actual[1]) - float(cand[1]), 1)
                            for _, xbm in all_refs:
                                if xbm is bm:
                                    continue
                                for oek in ("start", "end"):
                                    if _len(xbm[oek], old_pt) <= 10.0:
                                        xbm[oek] = cand
                                        _refresh_beam(xbm)
                        else:
                            continue
                    bm[end_key] = cand
                    _refresh_beam(bm)
                    mode = "axial_t_extension"
                    if corner_key is not None:
                        obm[corner_key] = cand
                        _refresh_beam(obm)
                        mode = "axial_corner_closure"
                    repairs.append({"member_id": bm.get("id", "?"), "end": end_key, "target_id": obm.get("id", "?"), "mode": mode, "gap_closed_mm": round(dist_ext, 1)})
                    changed = True
                    continue

                # Priority 2: Collinear facing-endpoint bridge
                best_col = None
                for _, obm in all_refs:
                    if obm is bm:
                        continue
                    if abs(_dot(d_bm, _norm_dir(obm["start"], obm["end"]))) < PARALLEL_DOT:
                        continue
                    for ep in (obm["start"], obm["end"]):
                        d_ep = _len(pt, ep)
                        if d_ep <= 0.5 or d_ep > gap_tol:
                            continue
                        lat = abs(_dot([ep[0] - pt[0], ep[1] - pt[1]], n_bm))
                        fwd = _dot([ep[0] - pt[0], ep[1] - pt[1]], out_u)
                        if lat <= 40.0 and fwd > 0.0:
                            ns, ne = (_round_pt(ep), other) if end_key == "start" else (other, _round_pt(ep))
                            if not _enters_forbidden(ns, ne, forbidden_regions) and (best_col is None or d_ep < best_col[0]):
                                best_col = (d_ep, _round_pt(ep), obm)
                if best_col is not None:
                    d_ep, cand, obm = best_col
                    bm[end_key] = cand
                    _refresh_beam(bm)
                    repairs.append({"member_id": bm.get("id", "?"), "end": end_key, "target_id": obm.get("id", "?"), "mode": "collinear_endpoint_bridge", "gap_closed_mm": round(d_ep, 1)})
                    changed = True
                    continue

                # Priority 3: Small-angle snap within snap_tol
                best_snap = None
                for _, obm in all_refs:
                    if obm is bm:
                        continue
                    proj, _, dp = _proj_seg(pt, obm["start"], obm["end"])
                    if dp <= 0.5 or dp > snap_tol or _len(other, proj) < max(300.0, 0.5 * L):
                        continue
                    cos_a = max(-1.0, min(1.0, _dot(out_u, _unit(other, proj))))
                    ang = math.degrees(math.acos(cos_a))
                    if ang > max_angle_deg:
                        continue
                    ns, ne = (proj, other) if end_key == "start" else (other, proj)
                    if axis_groups is not None:
                        cand_ang, _, _ = _closest_axis_angle(_norm_dir(ns, ne), axis_groups)
                        if 0.05 < cand_ang < 5.0:
                            continue
                    if not _enters_forbidden(ns, ne, forbidden_regions) and (best_snap is None or dp < best_snap[0]):
                        best_snap = (dp, proj, obm, ang)
                if best_snap is not None:
                    dp, cand, obm, ang = best_snap
                    bm[end_key] = cand
                    _refresh_beam(bm)
                    repairs.append({"member_id": bm.get("id", "?"), "end": end_key, "target_id": obm.get("id", "?"), "mode": "small_angle_loop_snap", "gap_closed_mm": round(dp, 1), "angle_change_deg": round(ang, 2)})
                    changed = True

        if not changed:
            break

    return {"repairs_count": len(repairs), "repairs": repairs[:60]}


def evaluate_frame_slab_area_coverage(
    slabs: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    min_area_coverage_ratio: float = 0.85,
    min_frame_closure_ratio: float = 0.80,
) -> dict[str, Any]:
    """Confirm that generated slabs cover the majority of the frame plan surrounded by boundary beams."""
    slab_area_mm2 = sum(float(s.get("area") or _poly_area(s.get("polygon") or [])) for s in (slabs or []))
    slab_area_m2 = round(slab_area_mm2 / 1e6, 2)
    non_cant = [b for b in (all_beams or []) if b.get("beam_type") != "cantilever_beam"]
    hull_pts = [p for b in non_cant for p in (b["start"], b["end"])]
    hull_area_m2 = round(_poly_area(_convex_hull(hull_pts)) / 1e6, 2) if len(hull_pts) >= 3 else 0.0

    total_len = 0.0
    closed_len = 0.0
    for b in non_cant:
        L = _len(b["start"], b["end"])
        if L <= 1.0:
            continue
        total_len += L
        m = _mid(b["start"], b["end"])
        if any(
            _point_on_seg(m, poly[i], poly[(i + 1) % len(poly)], tol=25.0)
            for s in (slabs or [])
            for poly in [s.get("polygon") or []]
            for i in range(len(poly))
        ):
            closed_len += L
    frame_ratio = (closed_len / total_len) if total_len > 1.0 else (1.0 if slabs else 0.0)

    disconnected = find_disconnected_frame_joints(all_beams, connect_tol=10.0, max_report_gap=650.0)
    ref_area_mm2 = slab_area_mm2
    if disconnected or (hull_area_m2 > 0.0 and slab_area_m2 < 0.50 * hull_area_m2):
        cloned: dict[str, list[dict[str, Any]]] = {g: [] for g in FRAME_BEAM_GROUPS}
        for b in all_beams or []:
            g = "cantilever_beams" if b.get("beam_type") == "cantilever_beam" else "main_beams"
            cloned[g].append(dict(b, start=list(b["start"]), end=list(b["end"])))
        close_disconnected_frame_loops([], cloned, forbidden_regions=None, gap_tol=800.0, snap_tol=600.0, max_angle_deg=20.0, max_passes=3)
        virt_slabs = build_slab_topology(cloned["main_beams"] + cloned["cantilever_beams"]).get("slabs") or []
        virt_area_mm2 = sum(float(s.get("area") or _poly_area(s.get("polygon") or [])) for s in virt_slabs)
        ref_area_mm2 = max(ref_area_mm2, virt_area_mm2)

    if ref_area_mm2 <= 1e-3 and hull_area_m2 > 1.0:
        ref_area_mm2 = 0.70 * hull_area_m2 * 1e6

    ref_area_m2 = round(ref_area_mm2 / 1e6, 2)
    cov_ratio = (slab_area_mm2 / ref_area_mm2) if ref_area_mm2 > 1e-3 else (1.0 if not all_beams else 0.0)

    errors: list[str] = []
    if ref_area_m2 > 0.0 and cov_ratio < min_area_coverage_ratio:
        errors.append(
            f"Generated slab area ({slab_area_m2:.2f} m^2) covers only {cov_ratio * 100:.1f}% "
            f"of enclosed framing area ({ref_area_m2:.2f} m^2 < {min_area_coverage_ratio * 100:.0f}% threshold); "
            f"check {len(disconnected)} disconnected joint(s)."
        )
    if total_len > 1.0 and frame_ratio < min_frame_closure_ratio:
        errors.append(
            f"Only {frame_ratio * 100:.1f}% of non-cantilever beam length bounds closed slabs "
            f"(< {min_frame_closure_ratio * 100:.0f}% threshold); check disconnected boundary joints."
        )

    return {
        "slab_area_m2": slab_area_m2,
        "reference_enclosed_area_m2": ref_area_m2,
        "framing_hull_area_m2": hull_area_m2,
        "slab_area_coverage_ratio": round(cov_ratio, 4),
        "closed_frame_length_ratio": round(frame_ratio, 4),
        "remaining_disconnected_joints_count": len(disconnected),
        "remaining_disconnected_joints": disconnected[:30],
        "slab_coverage_errors": errors,
        "slab_coverage_passed": len(errors) == 0,
    }


def _round_up_step(val: float, step: int) -> int:
    return int(math.ceil(float(val) / float(step)) * step)


def unify_frame_column_nodes(
    columns: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    node_tol: float = 300.0,
) -> dict[str, Any]:
    """Strict final column-node unification pass for frame structures (E2), preserving beam orthogonality."""
    snapped: list[dict[str, Any]] = []
    if not columns or node_tol <= 0.5:
        return {"snapped_beam_ends": 0, "details": []}
    ordered_cols = sorted(
        columns,
        key=lambda c: (str(c.get("id") or ""), round(float(c["center"][0]), 1), round(float(c["center"][1]), 1)),
    )
    for gname in FRAME_BEAM_GROUPS:
        for bm in beam_groups.get(gname) or []:
            for end_key, other_key in (("start", "end"), ("end", "start")):
                pt, other = bm[end_key], bm[other_key]
                best_col, best_d = None, node_tol + 1.0
                for col in ordered_cols:
                    loc = _round_pt(col["center"])
                    d_end = _len(pt, loc)
                    if 0.5 < d_end <= node_tol and _len(other, loc) >= node_tol and d_end < best_d:
                        best_d, best_col = d_end, col
                if best_col is not None:
                    loc = _round_pt(best_col["center"])
                    if _len(other, loc) >= 300.0:
                        old_d = _norm_dir(other, pt)
                        old_n = [-old_d[1], old_d[0]]
                        perp = _dot([loc[0] - pt[0], loc[1] - pt[1]], old_n)
                        other_pinned = any(c is not best_col and _len(other, c["center"]) <= 25.0 for c in ordered_cols)
                        if abs(perp) > 15.0 and not other_pinned:
                            cand_other = _round_pt([other[0] + old_n[0] * perp, other[1] + old_n[1] * perp])
                            all_sup = [ob for g2 in FRAME_BEAM_GROUPS for ob in (beam_groups.get(g2) or []) if ob is not bm]
                            if any(_point_on_seg(cand_other, sup["start"], sup["end"], tol=25.0) for sup in all_sup):
                                bm[other_key] = cand_other
                                bm["beam_ecc"] = round(float(bm.get("beam_ecc") or 0.0) - perp, 1)
                        bm[end_key] = loc
                        _refresh_beam(bm)
                        snapped.append({"member_id": bm.get("id", "?"), "column_id": best_col.get("id", "?"), "dist_before_mm": round(best_d, 1)})
    return {"snapped_beam_ends": len(snapped), "details": snapped[:40]}


def audit_frame_column_node_unification(
    columns: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    node_tol: float = 300.0,
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for col in columns or []:
        loc = col.get("center")
        if not loc:
            continue
        for bm in all_beams or []:
            if "start" not in bm or "end" not in bm:
                continue
            ds, de = _len(bm["start"], loc), _len(bm["end"], loc)
            if 0.5 < ds <= node_tol and de >= node_tol:
                hits.append({"column_id": col.get("id", "?"), "member_id": bm.get("id", "?"), "end": "start", "distance_mm": round(ds, 1)})
            elif 0.5 < de <= node_tol and ds >= node_tol:
                hits.append({"column_id": col.get("id", "?"), "member_id": bm.get("id", "?"), "end": "end", "distance_mm": round(de, 1)})
    return hits


def harmonize_frame_structural_sections(
    slabs: list[dict[str, Any]],
    beam_groups: dict[str, list[dict[str, Any]]],
    is_roof: bool = False,
) -> dict[str, Any]:
    """Structural-design section harmonization pass (GB 50010 / JGJ 3) for frame structures."""
    bumped_primary = bumped_cb = bumped_slabs = 0
    primary_list = (
        list(beam_groups.get("main_beams") or [])
        + list(beam_groups.get("validation_beams") or [])
        + list(beam_groups.get("edge_beams") or [])
        + list(beam_groups.get("cantilever_beams") or [])
    )
    for cb in beam_groups.get("cantilever_beams") or []:
        span = float(cb.get("span") or _len(cb["start"], cb["end"]))
        sec = cb.get("section") or {"width": 250, "depth": 500, "label": "250x500"}
        req_d = max(450, min(850, _round_up_step(span / 6.0, 50)))
        if int(sec.get("depth") or 500) < req_d:
            sec["depth"] = req_d
            sec["label"] = f"{int(sec.get('width') or 250)}x{req_d}"
            cb["section"] = sec
            bumped_cb += 1

    for sb in beam_groups.get("secondary_beams") or []:
        sb_d = int((sb.get("section") or {}).get("depth") or 400)
        for pt in (sb["start"], sb["end"]):
            for pb in primary_list:
                if _point_on_seg(pt, pb["start"], pb["end"], tol=25.0):
                    pb_sec = pb.get("section") or {"width": 250, "depth": 500, "label": "250x500"}
                    if int(pb_sec.get("depth") or 500) < sb_d:
                        new_d = min(850, _round_up_step(sb_d + 50, 50))
                        pb_sec["depth"] = new_d
                        pb_sec["label"] = f"{int(pb_sec.get('width') or 250)}x{new_d}"
                        pb["section"] = pb_sec
                        bumped_primary += 1

    for sl in slabs or []:
        if sl.get("room_is_hole"):
            continue
        short_s = float(sl.get("short_span") or 0.0)
        req_t = max(120 if is_roof else 110, _round_up_step(short_s / 35.0, 10) if short_s > 0 else 120)
        if int(sl.get("thickness") or 120) < req_t:
            sl["thickness"] = req_t
            bumped_slabs += 1

    return {"bumped_primary_beams": bumped_primary, "bumped_cantilever_beams": bumped_cb, "bumped_slabs": bumped_slabs}


def run_frame_engineering_audit(
    slabs: list[dict[str, Any]],
    columns: list[dict[str, Any]],
    all_beams: list[dict[str, Any]],
    load_summary: dict[str, Any] | None = None,
    is_roof: bool = False,
) -> dict[str, Any]:
    """Pre-YJK engineering design check summary for frame structures."""
    prim = [b for b in (all_beams or []) if b.get("beam_type") in ("main_beam_body", "edge_beam", "cantilever_beam")]
    sec = [b for b in (all_beams or []) if b.get("beam_type") == "secondary_beam"]
    sec_deeper = 0
    for sb in sec:
        sd = int((sb.get("section") or {}).get("depth") or 400)
        for pt in (sb["start"], sb["end"]):
            if any(_point_on_seg(pt, pb["start"], pb["end"], tol=25.0) and sd > int((pb.get("section") or {}).get("depth") or 500) for pb in prim):
                sec_deeper += 1
                break
    main_lh = [round(_len(b["start"], b["end"]) / max(float((b.get("section") or {}).get("depth") or 500.0), 1.0), 2) for b in prim if b.get("beam_type") == "main_beam_body"]
    sec_lh = [round(_len(b["start"], b["end"]) / max(float((b.get("section") or {}).get("depth") or 400.0), 1.0), 2) for b in sec]
    non_hole = [s for s in (slabs or []) if not s.get("room_is_hole")]
    slab_l0_h = [round(float(s.get("short_span") or 0.0) / max(float(s.get("thickness") or 120.0), 1.0), 1) for s in non_hole if float(s.get("short_span") or 0.0) > 0]
    area_m2 = sum(float(s.get("area") or 0.0) for s in non_hole) / 1e6
    dead_kn = sum((float(s.get("area") or 0.0) / 1e6) * float(s.get("dead") or 0.0) for s in non_hole)
    live_kn = sum((float(s.get("area") or 0.0) / 1e6) * float(s.get("live") or 0.0) for s in non_hole)
    beam_kn = float((load_summary or {}).get("beam_load_total_kn") or 0.0)
    min_roof_ok = (not is_roof) or all(int(s.get("thickness") or 0) >= 120 for s in non_hole)
    return {
        "secondary_deeper_than_primary_count": sec_deeper,
        "main_beam_span_depth_range": [min(main_lh), max(main_lh)] if main_lh else [0.0, 0.0],
        "secondary_beam_span_depth_range": [min(sec_lh), max(sec_lh)] if sec_lh else [0.0, 0.0],
        "max_slab_span_thickness_ratio": max(slab_l0_h) if slab_l0_h else 0.0,
        "min_roof_thickness_ok": min_roof_ok,
        "avg_floor_dead_kpa": round(dead_kn / area_m2, 2) if area_m2 > 0 else 0.0,
        "avg_floor_live_kpa": round(live_kn / area_m2, 2) if area_m2 > 0 else 0.0,
        "total_floor_gravity_kn": round(dead_kn + live_kn + beam_kn, 1),
    }
