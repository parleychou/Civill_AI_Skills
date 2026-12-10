# -*- coding: utf-8 -*-
"""Planar slab topology builder from shear walls + structural beams."""

from __future__ import annotations

import math
from collections import defaultdict

from geometry_utils import (
    cross,
    dot,
    interior_point_in_polygon,
    line_length,
    normalize_direction,
    polygon_centroid,
    signed_polygon_area,
    subtract,
)

POINT_TOL = 1e-6
SNAP_TOL = 2.0
FACE_AREA_TOL = 100.0  # mm^2


def _point_key(point, tol=0.5):
    return (round(float(point[0]) / tol) * tol, round(float(point[1]) / tol) * tol)


def _to_point(key):
    return [round(float(key[0]), 3), round(float(key[1]), 3)]


def _normalize_segment(segment):
    if "start" not in segment or "end" not in segment:
        return None
    s = [float(segment["start"][0]), float(segment["start"][1])]
    e = [float(segment["end"][0]), float(segment["end"][1])]
    if line_length(s, e) <= 1.0:
        return None
    return {"start": s, "end": e}


def _point_on_seg(point, seg, tol=1.5):
    s, e = seg["start"], seg["end"]
    va = subtract(point, s)
    vb = subtract(e, s)
    seg_len = math.hypot(vb[0], vb[1])
    if seg_len <= POINT_TOL:
        return False
    perp = abs(cross(va, vb)) / seg_len
    if perp > tol:
        return False
    proj = dot(va, vb) / seg_len
    return -tol <= proj <= seg_len + tol


def _intersection_points(seg_a, seg_b):
    p = seg_a["start"]
    r = subtract(seg_a["end"], seg_a["start"])
    q = seg_b["start"]
    s = subtract(seg_b["end"], seg_b["start"])
    denom = cross(r, s)
    qp = subtract(q, p)
    if abs(denom) <= 1e-6:
        rlen = math.hypot(r[0], r[1])
        if rlen <= POINT_TOL or abs(cross(qp, r)) / rlen > SNAP_TOL:
            return []
        pts = []
        for pt in (seg_a["start"], seg_a["end"], seg_b["start"], seg_b["end"]):
            if _point_on_seg(pt, seg_a, tol=SNAP_TOL) and _point_on_seg(pt, seg_b, tol=SNAP_TOL):
                pts.append(_point_key(pt))
        return [list(pt) for pt in sorted(set(pts))]
    t = cross(qp, s) / denom
    u = cross(qp, r) / denom
    rlen = max(math.hypot(r[0], r[1]), 1.0)
    slen = max(math.hypot(s[0], s[1]), 1.0)
    pad_t = SNAP_TOL / rlen
    pad_u = SNAP_TOL / slen
    if -pad_t <= t <= 1.0 + pad_t and -pad_u <= u <= 1.0 + pad_u:
        t_clamped = max(0.0, min(1.0, t))
        return [[round(p[0] + t_clamped * r[0], 3), round(p[1] + t_clamped * r[1], 3)]]
    return []


def _project_ratio(point, seg):
    s = seg["start"]
    v = subtract(seg["end"], s)
    denom = dot(v, v)
    if denom <= POINT_TOL:
        return 0.0
    return dot(subtract(point, s), v) / denom


def _snap_nearby_nodes(segments, snap_tol=SNAP_TOL):
    """Cluster endpoints within snap_tol to guarantee watertight planar graph closure."""
    clusters: list[list[float]] = []

    def snap_pt(pt):
        for c in clusters:
            if line_length(c, pt) <= snap_tol:
                return [round(c[0], 3), round(c[1], 3)]
        c = [round(float(pt[0]), 3), round(float(pt[1]), 3)]
        clusters.append(c)
        return c

    snapped = []
    for seg in segments:
        s = snap_pt(seg["start"])
        e = snap_pt(seg["end"])
        if line_length(s, e) > 1.0:
            snapped.append({"start": s, "end": e})
    return snapped


def split_segments_for_slab_topology(support_segments):
    raw = []
    for item in support_segments or []:
        norm = _normalize_segment(item)
        if norm is not None:
            raw.append(norm)
    if not raw:
        return []
    raw = _snap_nearby_nodes(raw)

    pts_by_seg = defaultdict(set)
    for i, seg in enumerate(raw):
        pts_by_seg[i].add(_point_key(seg["start"]))
        pts_by_seg[i].add(_point_key(seg["end"]))

    # Bounding boxes for fast pairwise pruning
    bboxes = [
        (
            min(s["start"][0], s["end"][0]) - SNAP_TOL,
            min(s["start"][1], s["end"][1]) - SNAP_TOL,
            max(s["start"][0], s["end"][0]) + SNAP_TOL,
            max(s["start"][1], s["end"][1]) + SNAP_TOL,
        )
        for s in raw
    ]

    n = len(raw)
    for i in range(n):
        bi = bboxes[i]
        for j in range(i + 1, n):
            bj = bboxes[j]
            if bi[2] < bj[0] or bi[0] > bj[2] or bi[3] < bj[1] or bi[1] > bj[3]:
                continue
            for pt in _intersection_points(raw[i], raw[j]):
                key = _point_key(pt)
                pts_by_seg[i].add(key)
                pts_by_seg[j].add(key)

    split = []
    seen = set()
    for i, seg in enumerate(raw):
        pts = [_to_point(k) for k in pts_by_seg[i]]
        pts.sort(key=lambda p: _project_ratio(p, seg))
        for a, b in zip(pts, pts[1:]):
            if line_length(a, b) <= 1.0:
                continue
            key = tuple(sorted((_point_key(a), _point_key(b))))
            if key in seen:
                continue
            seen.add(key)
            split.append({"start": a, "end": b})
    return _snap_nearby_nodes(split, snap_tol=1.5)


def _simplify_polygon(points):
    if len(points) < 3:
        return points
    out = []
    n = len(points)
    for i in range(n):
        p0, p1, p2 = points[i - 1], points[i], points[(i + 1) % n]
        va = subtract(p1, p0)
        vb = subtract(p2, p1)
        la = math.hypot(va[0], va[1])
        lb = math.hypot(vb[0], vb[1])
        if la <= 1e-3 or lb <= 1e-3:
            continue
        if abs(cross(va, vb)) / (la * lb) <= 1e-3 and dot(va, vb) >= 0.0:
            continue
        out.append(p1)
    return out


def _canonical_face(points):
    keys = [_point_key(p) for p in points]
    rots = [tuple(keys[i:] + keys[:i]) for i in range(len(keys))]
    rev = list(reversed(keys))
    rots.extend(tuple(rev[i:] + rev[:i]) for i in range(len(rev)))
    return min(rots)


def _infer_span_directions(points):
    edges = []
    n = len(points)
    for i in range(n):
        v = subtract(points[(i + 1) % n], points[i])
        length = math.hypot(v[0], v[1])
        if length <= POINT_TOL:
            continue
        edges.append((length, normalize_direction(v)))
    if not edges:
        return [1.0, 0.0], [0.0, 1.0]
    edges.sort(reverse=True)
    long_dir = edges[0][1]
    short_dir = [-long_dir[1], long_dir[0]]
    long_projs = [dot(p, long_dir) for p in points]
    short_projs = [dot(p, short_dir) for p in points]
    if (max(short_projs) - min(short_projs)) > (max(long_projs) - min(long_projs)):
        long_dir, short_dir = short_dir, long_dir
    return [round(v, 6) for v in short_dir], [round(v, 6) for v in long_dir]


def build_slabs_from_segments(split_segments):
    if not split_segments:
        return []
    adj = defaultdict(set)
    for seg in split_segments:
        a = _point_key(seg["start"])
        b = _point_key(seg["end"])
        if a == b:
            continue
        adj[a].add(b)
        adj[b].add(a)

    # Iteratively prune degree-1 dangling branches (e.g., open cantilevers / stub walls) so face tracing stays clean
    changed = True
    while changed:
        changed = False
        for node in list(adj.keys()):
            if len(adj[node]) <= 1:
                for nb in list(adj[node]):
                    adj[nb].discard(node)
                del adj[node]
                changed = True

    ordered = {
        node: sorted(nbs, key=lambda nb: math.atan2(nb[1] - node[1], nb[0] - node[0]))
        for node, nbs in adj.items()
    }

    visited = set()
    faces = []
    for start, nbs in ordered.items():
        for nxt in nbs:
            edge = (start, nxt)
            if edge in visited:
                continue
            face = []
            curr = edge
            while curr not in visited:
                visited.add(curr)
                u, v = curr
                face.append(u)
                vnbs = ordered.get(v, [])
                if not vnbs:
                    break
                try:
                    bidx = vnbs.index(u)
                except ValueError:
                    break
                next_w = vnbs[(bidx - 1) % len(vnbs)]
                curr = (v, next_w)
                if curr == edge:
                    break
            if curr == edge and len(face) >= 3:
                faces.append(face)

    slabs = []
    seen = set()
    for face in faces:
        poly = _simplify_polygon([_to_point(pt) for pt in face])
        if len(poly) < 3:
            continue
        area = signed_polygon_area(poly)
        if area <= FACE_AREA_TOL:
            continue
        fkey = _canonical_face(poly)
        if fkey in seen:
            continue
        seen.add(fkey)
        short_dir, long_dir = _infer_span_directions(poly)
        short_span = max(dot(p, short_dir) for p in poly) - min(dot(p, short_dir) for p in poly)
        long_span = max(dot(p, long_dir) for p in poly) - min(dot(p, long_dir) for p in poly)
        slabs.append(
            {
                "polygon": poly,
                "area": round(area, 1),
                "center": polygon_centroid(poly),
                "interior_point": interior_point_in_polygon(poly),
                "short_span_direction": short_dir,
                "long_span_direction": long_dir,
                "short_span": round(short_span, 1),
                "long_span": round(long_span, 1),
            }
        )
    slabs.sort(key=lambda s: (round(float(s["center"][0]), 1), round(float(s["center"][1]), 1)))
    return slabs


def build_slabs_from_supports(support_segments):
    return build_slabs_from_segments(split_segments_for_slab_topology(support_segments))


def build_slab_topology(support_segments):
    split = split_segments_for_slab_topology(support_segments)
    return {"segments": split, "slabs": build_slabs_from_segments(split)}
