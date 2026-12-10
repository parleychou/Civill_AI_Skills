# -*- coding: utf-8 -*-
"""Stage 3 & Stage 4: Cantilever beams (悬挑梁 CB) and Edge beams (封边梁 EB) for shear-wall structures."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from floor_naming import build_member_id, resolve_floor_prefix, strip_floor_prefix
from geometry_utils import (
    direction_diff_180,
    direction_diff_deg,
    dot,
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
    segment_intersection,
    segment_intersects_polygon_interior,
    segments_strictly_cross,
    vector_angle_full_deg,
)

COLLINEAR_TOL = 8.0
SUPPORT_TOL = 15.0
PARALLEL_TOL = 10.0
PRIMARY_OVERLAP_DISTANCE = 950.0


def beam_number_label(beam: dict[str, Any]) -> str:
    return strip_floor_prefix(beam.get("id"))


def assign_cantilever_section(span: float, support_thickness: float = 200.0) -> dict[str, Any]:
    w = min(300, max(200, int(round(float(support_thickness) / 50.0) * 50)))
    if span <= 1500.0:
        d = 450
    elif span <= 2100.0:
        d = 550
    elif span <= 2700.0:
        w, d = max(w, 250), 650
    else:
        w, d = max(w, 300), 700
    return {"width": w, "depth": d, "label": f"{w}x{d}"}


def assign_edge_beam_section(span: float, supported_by_cantilever: bool = False) -> dict[str, Any]:
    w = 200
    if span <= 3300.0:
        d = 350
    elif span <= 4200.0:
        d = 400
    elif span <= 5100.0:
        d = 450
    elif span <= 6000.0:
        w, d = 250, 500
    else:
        w, d = 250, 550
    if supported_by_cantilever:
        d += 50
    return {"width": w, "depth": d, "label": f"{w}x{d}"}


def _boundary_ray_distance(origin, direction_deg: float, boundary_polygon) -> float | None:
    if not boundary_polygon or len(boundary_polygon) < 3:
        return None
    best = None
    n = len(boundary_polygon)
    for i in range(n):
        hit = ray_segment_hit(origin, direction_deg, boundary_polygon[i], boundary_polygon[(i + 1) % n])
        if hit is not None and (best is None or hit["distance"] < best):
            best = hit["distance"]
    return best


def _direction_has_member(origin, direction_deg: float, members: list[dict[str, Any]], tol: float = 25.0) -> bool:
    for seg in members:
        if line_length(origin, seg["start"]) <= 30.0:
            if direction_diff_deg(vector_angle_full_deg(seg["start"], seg["end"]), direction_deg) <= tol:
                return True
        elif line_length(origin, seg["end"]) <= 30.0:
            if direction_diff_deg(vector_angle_full_deg(seg["end"], seg["start"]), direction_deg) <= tol:
                return True
    return False


def build_shear_cantilever_beams(
    shear_walls: list[dict[str, Any]],
    support_nodes: list[dict[str, Any]],
    primary_beams: list[dict[str, Any]],
    look_lines: list[dict[str, Any]],
    boundary_polygon=None,
    opening_regions=None,
    stair_regions=None,
    primary_slabs=None,
    floor_prefix: str = "1F",
    params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Stage 3: Build cantilever beams (悬挑梁 CB) extending from shear-wall ends & main/link beam supports to exterior look lines."""
    p = params or {}
    if bool(p.get("disable_cantilever_beams", False)):
        # e.g. basement roof slabs: no cantilever beams are laid out
        return []
    min_span = float(p.get("cantilever_min_span_mm", 700.0))
    max_span = float(p.get("cantilever_max_span_mm", 3500.0))
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix)

    all_primary = list(shear_walls) + list(primary_beams)
    cantilevers: list[dict[str, Any]] = []
    seen = set()

    # Collect candidate anchor rays: (origin, out_deg, source_id, source_kind, thickness)
    anchor_rays: list[tuple[list[float], float, str, str, float]] = []

    # 1. Shear-wall limb free ends continuing collinearly outward
    for sw in shear_walls:
        s, e = sw["start"], sw["end"]
        thk = float(sw.get("thickness") or 200.0)
        anchor_rays.append((s, vector_angle_full_deg(e, s), sw["id"], "cantilever_from_shear_wall", thk))
        anchor_rays.append((e, vector_angle_full_deg(s, e), sw["id"], "cantilever_from_shear_wall", thk))

    # 2. Main/link beams continuing collinearly outward past their end support node
    for bm in primary_beams:
        s, e = bm["start"], bm["end"]
        w = float((bm.get("section") or {}).get("width") or 200.0)
        anchor_rays.append((s, vector_angle_full_deg(e, s), bm["id"], "cantilever_from_primary_beam", w))
        anchor_rays.append((e, vector_angle_full_deg(s, e), bm["id"], "cantilever_from_primary_beam", w))

    for origin, out_deg, src_id, src_kind, thk in anchor_rays:
        if _direction_has_member(origin, out_deg, all_primary + cantilevers, tol=25.0):
            continue
        bdist = _boundary_ray_distance(origin, out_deg, boundary_polygon)
        limit = min(max_span, bdist) if bdist is not None else max_span

        # Cast ray against look_lines (farthest valid hit within [min_span, limit] before crossing another primary member)
        # Wait: find nearest primary blocker first so cantilever never punches through an opposite wall/beam!
        blocker_dist = limit
        for seg in all_primary + cantilevers:
            if line_length(origin, seg["start"]) <= 25.0 or line_length(origin, seg["end"]) <= 25.0:
                continue
            h = ray_segment_hit(origin, out_deg, seg["start"], seg["end"])
            if h is not None and h["distance"] < blocker_dist:
                blocker_dist = h["distance"]

        best_hit = None
        for ll in look_lines or []:
            h = ray_segment_hit(origin, out_deg, ll["start"], ll["end"])
            if h is None:
                continue
            d = h["distance"]
            if d < min_span or d >= blocker_dist - 10.0:
                continue
            if best_hit is None or d < best_hit["distance"]:
                best_hit = h

        if best_hit is None:
            continue
        end_pt = round_point(best_hit["point"])
        start_pt = round_point(origin)
        span = round(line_length(start_pt, end_pt), 1)
        if span < min_span or span > max_span:
            continue

        # Reject if cutting through interior of opening, stair, OR an already-enclosed primary slab
        # (a true cantilever must extend EXTERIOR to the primary framed bays, never into an interior room!)
        blocked = False
        for reg in (opening_regions or []) + (stair_regions or []):
            poly = reg.get("polygon") or []
            if len(poly) >= 3 and segment_intersects_polygon_interior(start_pt, end_pt, poly):
                blocked = True
                break
        if not blocked and primary_slabs:
            for ps in primary_slabs:
                poly = ps.get("polygon") or []
                if len(poly) >= 3 and segment_intersects_polygon_interior(start_pt, end_pt, poly):
                    blocked = True
                    break
        if blocked:
            continue

        key = (round(start_pt[0], 1), round(start_pt[1], 1), round(out_deg / 10.0))
        if key in seen:
            continue
        seen.add(key)

        bid = build_member_id(prefix, "CB", len(cantilevers) + 1)
        cantilevers.append(
            {
                "id": bid,
                "beam_type": "cantilever_beam",
                "generation_source": src_kind,
                "source_member_id": src_id,
                "start": start_pt,
                "end": end_pt,
                "centerline": [start_pt, end_pt],
                "span": span,
                "section": assign_cantilever_section(span, thk),
            }
        )
    return cantilevers


def _subtract_parallel_overlap(segment, blockers, lateral_tol: float = PRIMARY_OVERLAP_DISTANCE) -> list[dict[str, Any]]:
    s, e = segment["start"], segment["end"]
    seg_len = line_length(s, e)
    if seg_len <= 10.0:
        return []
    d = normalize_direction(s, e)
    n = normal_vector(d)
    off = dot(s, n)
    p0, p1 = dot(s, d), dot(e, d)
    if p0 > p1:
        s, e = e, s
        p0, p1 = p1, p0

    cuts = []
    for blk in blockers or []:
        bs, be = blk["start"], blk["end"]
        bd = normalize_direction(bs, be)
        if abs(dot(d, bd)) < math.cos(math.radians(PARALLEL_TOL)):
            continue
        if abs(dot(bs, n) - off) > lateral_tol:
            continue
        b0, b1 = sorted([dot(bs, d), dot(be, d)])
        ov0, ov1 = max(p0, b0), min(p1, b1)
        if ov1 - ov0 > 1.0:
            cuts.append((ov0, ov1))

    if not cuts:
        return [{"start": round_point(s), "end": round_point(e), "layer": segment.get("layer", "")}]

    cuts.sort()
    merged = [list(cuts[0])]
    for a, b in cuts[1:]:
        if a <= merged[-1][1] + 1.0:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])

    pieces = []
    cur = p0
    for a, b in merged:
        if a - cur > 50.0:
            ps = round_point([d[0] * cur + n[0] * off, d[1] * cur + n[1] * off])
            pe = round_point([d[0] * a + n[0] * off, d[1] * a + n[1] * off])
            pieces.append({"start": ps, "end": pe, "layer": segment.get("layer", "")})
        cur = max(cur, b)
    if p1 - cur > 50.0:
        ps = round_point([d[0] * cur + n[0] * off, d[1] * cur + n[1] * off])
        pe = round_point([d[0] * p1 + n[0] * off, d[1] * p1 + n[1] * off])
        pieces.append({"start": ps, "end": pe, "layer": segment.get("layer", "")})
    return pieces


def build_shear_edge_beams(
    look_lines: list[dict[str, Any]],
    shear_walls: list[dict[str, Any]],
    primary_beams: list[dict[str, Any]],
    cantilever_beams: list[dict[str, Any]],
    boundary_polygon=None,
    opening_regions=None,
    stair_regions=None,
    floor_prefix: str = "1F",
    params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Stage 4: Build perimeter edge beams (封边梁 EB) along unclosed exterior look lines & cantilever tips."""
    p = params or {}
    if bool(p.get("disable_edge_beams", False)):
        # e.g. basement roof slabs bounded by retaining walls: no perimeter edge beams
        return []
    min_len = float(p.get("edge_beam_min_length_mm", 600.0))
    long_boundary_len = float(p.get("edge_beam_long_boundary_mm", 3500.0))
    prefix = resolve_floor_prefix(floor_prefix=floor_prefix)

    blockers = list(shear_walls) + list(primary_beams)
    all_support_segs = blockers + list(cantilever_beams)
    canti_tips = [cb["end"] for cb in cantilever_beams]
    anchor_pts = list(canti_tips)
    for seg in blockers:
        anchor_pts.append(seg["start"])
        anchor_pts.append(seg["end"])

    # 1. Subtract segments parallel & close to existing shear walls, primary beams, or cantilevers
    remaining = []
    seen = set()
    for ll in look_lines or []:
        if line_length(ll["start"], ll["end"]) < min_len:
            continue
        if boundary_polygon and len(boundary_polygon) >= 3:
            if not point_in_polygon(midpoint(ll["start"], ll["end"]), boundary_polygon, include_boundary=True):
                continue
        for piece in _subtract_parallel_overlap(ll, blockers):
            if line_length(piece["start"], piece["end"]) < min_len:
                continue
            # Also exclude short pieces running tightly parallel alongside an existing cantilever beam
            if any(
                abs(dot(normalize_direction(piece["start"], piece["end"]), normalize_direction(cb["start"], cb["end"]))) >= 0.97
                and point_line_distance(midpoint(piece["start"], piece["end"]), cb["start"], cb["end"]) <= 350.0
                for cb in cantilever_beams
            ):
                continue
            key = tuple(sorted((
                (round(piece["start"][0], 1), round(piece["start"][1], 1)),
                (round(piece["end"][0], 1), round(piece["end"][1], 1)),
            )))
            if key in seen:
                continue
            seen.add(key)
            remaining.append(piece)

    # 2. Split remaining segments at cantilever tips & support intersections
    split_pieces = []
    for seg in remaining:
        s, e = seg["start"], seg["end"]
        d = normalize_direction(s, e)
        pts = [s, e]
        for pt in canti_tips:
            if point_on_segment(pt, s, e, tol=SUPPORT_TOL):
                pts.append(pt)
        for blk in all_support_segs:
            inter = segment_intersection(s, e, blk["start"], blk["end"])
            if inter is not None:
                pts.append(inter)
        pts.sort(key=lambda pt: dot(pt, d))
        uniq = []
        for pt in pts:
            if uniq and line_length(uniq[-1], pt) <= 5.0:
                continue
            uniq.append(round_point(pt))
        for a, b in zip(uniq, uniq[1:]):
            if line_length(a, b) >= min_len:
                split_pieces.append({"start": a, "end": b, "layer": seg.get("layer", "")})

    # Build primary-bay polygons so interior room finish lines (e.g. FrameLine_Room double lines inside
    # already-closed structural bays) are never promoted to fake perimeter edge beams.
    from slab_topology import build_slabs_from_supports

    primary_slabs = build_slabs_from_supports(blockers)

    def _inside_primary_slab(pt) -> bool:
        return any(point_in_polygon(pt, s["polygon"], include_boundary=False) for s in primary_slabs)

    # 3. Select edge-beam candidates:
    #    - touches at least one cantilever tip AND another cantilever tip / shear wall / primary beam, OR
    #    - exterior perimeter segment (midpoint NOT strictly inside an existing closed primary slab) whose
    #      endpoints touch/snap to structural supports or cantilever tips.
    def touches_canti(pt, tol: float = 40.0) -> bool:
        return any(line_length(pt, ct) <= tol for ct in canti_tips)

    def _snap_to_support(pt, tol: float = 40.0):
        best_pt = None
        best_d = tol + 1.0
        for blk in all_support_segs:
            if point_on_segment(pt, blk["start"], blk["end"], tol=tol):
                ds = line_length(pt, blk["start"])
                de = line_length(pt, blk["end"])
                dp = point_line_distance(pt, blk["start"], blk["end"])
                if ds <= tol and ds < best_d:
                    best_d = ds
                    best_pt = blk["start"]
                elif de <= tol and de < best_d:
                    best_d = de
                    best_pt = blk["end"]
                elif dp < best_d:
                    best_d = dp
                    best_pt = pt
        for ct in canti_tips:
            d = line_length(pt, ct)
            if d < best_d:
                best_d = d
                best_pt = ct
        return round_point(best_pt) if best_pt is not None else None

    selected = []
    for piece in split_pieces:
        orig_s, orig_e = piece["start"], piece["end"]
        orig_dir = normalize_direction(orig_s, orig_e)
        s, e = orig_s, orig_e
        span = round(line_length(s, e), 1)
        mid = midpoint(s, e)
        is_interior_bay_line = _inside_primary_slab(mid)
        canti_s, canti_e = touches_canti(s, tol=45.0), touches_canti(e, tol=45.0)
        snap_s = _snap_to_support(s, tol=45.0)
        snap_e = _snap_to_support(e, tol=45.0)

        # For true exterior look-line segments (outside existing closed slabs), allow endpoint snapping
        # up to 450mm onto nearby structural supports/cantilever tips so perimeter bays close cleanly.
        if not is_interior_bay_line:
            if snap_s is None:
                snap_s = _snap_to_support(s, tol=450.0)
            if snap_e is None:
                snap_e = _snap_to_support(e, tol=450.0)

        keep = False
        canti_supported = False
        if (canti_s and snap_e is not None) or (canti_e and snap_s is not None):
            keep = True
            canti_supported = True
            if snap_s is not None:
                s = snap_s
            if snap_e is not None:
                e = snap_e
        elif (not is_interior_bay_line) and snap_s is not None and snap_e is not None and span >= min_len:
            if span >= long_boundary_len or touches_canti(snap_s, tol=450.0) or touches_canti(snap_e, tol=450.0):
                keep = True
                s, e = snap_s, snap_e
        if not keep:
            continue
        span = round(line_length(s, e), 1)
        if span < min_len:
            continue
        # Reject snapping that heavily distorts the segment's architectural orientation (> 10 deg)
        if abs(dot(orig_dir, normalize_direction(s, e))) < 0.985:
            continue

        # Reject if inside stair or opening region interior, or strictly crossing shear walls/primary beams
        if any(
            segment_intersects_polygon_interior(s, e, reg["polygon"])
            for reg in (opening_regions or []) + (stair_regions or [])
            if len(reg.get("polygon") or []) >= 3
        ):
            continue
        if any(segments_strictly_cross(s, e, blk["start"], blk["end"], endpoint_tol=30.0) for blk in blockers):
            continue

        selected.append({"start": s, "end": e, "span": span, "canti_supported": canti_supported})

    # Deduplicate overlapping/parallel edge beams (400mm tol eliminates 200mm architectural double-lines)
    selected.sort(key=lambda x: -x["span"])
    edge_beams: list[dict[str, Any]] = []
    for cand in selected:
        s, e = cand["start"], cand["end"]
        d = normalize_direction(s, e)
        n = normal_vector(d)
        off = dot(s, n)
        a0, a1 = sorted([dot(s, d), dot(e, d)])
        dup = False
        for eb in edge_beams:
            ed = normalize_direction(eb["start"], eb["end"])
            if abs(dot(d, ed)) < 0.985:
                continue
            if abs(dot(eb["start"], n) - off) > 400.0:
                continue
            b0, b1 = sorted([dot(eb["start"], d), dot(eb["end"], d)])
            if min(a1, b1) - max(a0, b0) >= 0.45 * cand["span"]:
                dup = True
                break
        if dup:
            continue
        bid = build_member_id(prefix, "EB", len(edge_beams) + 1)
        edge_beams.append(
            {
                "id": bid,
                "beam_type": "edge_beam",
                "generation_source": "cantilever_edge_beam" if cand["canti_supported"] else "perimeter_edge_beam",
                "start": s,
                "end": e,
                "centerline": [s, e],
                "span": cand["span"],
                "supported_by_cantilever": cand["canti_supported"],
                "section": assign_edge_beam_section(cand["span"], cand["canti_supported"]),
            }
        )
    return edge_beams
