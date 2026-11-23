"""Shared geometry helpers for the dwg-floor-to-gama-model skill.

No project-specific constants live here. All tolerances are arguments.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from typing import Iterable


# --------------------------------------------------------------------------- #
# basic types
# --------------------------------------------------------------------------- #
@dataclass
class BeamLine:
    start: tuple[float, float]
    end: tuple[float, float]

    @property
    def dx(self) -> float:
        return self.end[0] - self.start[0]

    @property
    def dy(self) -> float:
        return self.end[1] - self.start[1]

    @property
    def length(self) -> float:
        return math.hypot(self.dx, self.dy)

    @property
    def angle_deg(self) -> float:
        return normalize_angle(math.degrees(math.atan2(self.dy, self.dx)))


@dataclass
class BeamCenterline:
    start: tuple[float, float]
    end: tuple[float, float]
    width: float
    orientation: str
    angle_deg: float

    def to_dict(self) -> dict:
        d = asdict(self)
        d["length"] = round(math.hypot(self.end[0] - self.start[0],
                                       self.end[1] - self.start[1]), 1)
        return d


def normalize_angle(angle: float) -> float:
    while angle < 0.0:
        angle += 180.0
    while angle >= 180.0:
        angle -= 180.0
    return 0.0 if angle < 1e-9 or abs(angle - 180.0) < 1e-9 else angle


def angle_delta(a: float, b: float) -> float:
    d = abs(normalize_angle(a) - normalize_angle(b))
    return min(d, 180.0 - d)


def overlap_1d(a1: float, a2: float, b1: float, b2: float) -> float:
    return max(0.0, min(max(a1, a2), max(b1, b2)) - max(min(a1, a2), min(b1, b2)))


def segment_vector(seg: dict | BeamCenterline):
    if isinstance(seg, BeamCenterline):
        x1, y1 = seg.start
        x2, y2 = seg.end
    else:
        x1, y1 = seg["start"]
        x2, y2 = seg["end"]
    L = math.hypot(x2 - x1, y2 - y1) or 1e-9
    return x1, y1, (x2 - x1) / L, (y2 - y1) / L, L


def project_point(seg: dict | BeamCenterline, pt) -> tuple[float, float]:
    """Return (longitudinal t, perpendicular distance) of pt on the segment line."""
    x1, y1, ux, uy, _ = segment_vector(seg)
    dx, dy = pt[0] - x1, pt[1] - y1
    return dx * ux + dy * uy, abs(-dx * uy + dy * ux)


# --------------------------------------------------------------------------- #
# beam double-line pairing
# --------------------------------------------------------------------------- #
@dataclass
class _Prepared:
    index: int
    line: BeamLine
    normal: float
    t_min: float
    t_max: float
    t_len: float


def _cluster_angles(lines: list[BeamLine], tol_angle: float):
    indexed = sorted(((i, normalize_angle(l.angle_deg)) for i, l in enumerate(lines)),
                     key=lambda x: x[1])
    clusters, members, angles = [], [], []
    for idx, ang in indexed:
        if not members:
            members, angles = [idx], [ang]
            continue
        if abs(ang - angles[-1]) <= tol_angle:
            members.append(idx)
            angles.append(ang)
            continue
        clusters.append((sum(angles) / len(angles), members))
        members, angles = [idx], [ang]
    if members:
        clusters.append((sum(angles) / len(angles), members))
    return clusters


def pair_beam_lines(raw_lines: list[BeamLine],
                    width_min: float = 150.0,
                    width_max: float = 800.0,
                    tol_len: float = 800.0,
                    tol_angle: float = 2.0,
                    min_overlap_ratio: float = 0.45) -> list[BeamCenterline]:
    """Pair parallel edge lines into beam centre lines.

    width = perpendicular spacing between the two edges; that value is later used
    to validate original-position section notes (a 400-wide note cannot belong to
    a 200-wide beam).
    """
    results: list[BeamCenterline] = []
    for angle_key, members in _cluster_angles(raw_lines, tol_angle):
        theta = math.radians(angle_key)
        ux, uy = math.cos(theta), math.sin(theta)
        nx, ny = -uy, ux
        prepared = []
        for idx in members:
            line = raw_lines[idx]
            p1t = line.start[0] * ux + line.start[1] * uy
            p2t = line.end[0] * ux + line.end[1] * uy
            n1 = line.start[0] * nx + line.start[1] * ny
            n2 = line.end[0] * nx + line.end[1] * ny
            prepared.append(_Prepared(idx, line, (n1 + n2) / 2.0,
                                      min(p1t, p2t), max(p1t, p2t), abs(p2t - p1t)))

        used: set[int] = set()

        def emit(a: _Prepared, b: _Prepared):
            t_min = max(a.t_min, b.t_min)
            t_max = min(a.t_max, b.t_max)
            if t_max - t_min < 600.0:
                return None
            cn = (a.normal + b.normal) / 2.0
            start = (ux * t_min + nx * cn, uy * t_min + ny * cn)
            end = (ux * t_max + nx * cn, uy * t_max + ny * cn)
            width = abs(a.normal - b.normal)
            ang = normalize_angle(math.degrees(math.atan2(end[1] - start[1],
                                                          end[0] - start[0])))
            if abs(ang) <= tol_angle or abs(ang - 180.0) <= tol_angle:
                orient = "horizontal"
            elif abs(ang - 90.0) <= tol_angle:
                orient = "vertical"
            else:
                orient = "angled"
            return BeamCenterline(start, end, width, orient, angle_key)

        for i, a in enumerate(prepared):
            if a.index in used:
                continue
            best, best_score = None, None
            for j in range(i + 1, len(prepared)):
                b = prepared[j]
                if b.index in used:
                    continue
                spacing = abs(a.normal - b.normal)
                ov = overlap_1d(a.t_min, a.t_max, b.t_min, b.t_max)
                shorter = min(a.t_len, b.t_len)
                if not (width_min <= spacing <= width_max):
                    continue
                if ov <= 0 or ov < shorter * min_overlap_ratio:
                    continue
                if abs(a.line.length - b.line.length) > tol_len:
                    continue
                score = (spacing, -ov)
                if best_score is None or score < best_score:
                    best_score, best = score, j
            if best is None:
                continue
            cl = emit(a, prepared[best])
            if cl is None:
                continue
            used.add(a.index)
            used.add(prepared[best].index)
            results.append(cl)

        # second pass: one long carrier edge opposite several short segments
        remaining = [p for p in prepared if p.index not in used]
        for a in remaining:
            for b in remaining:
                if a.index == b.index:
                    continue
                spacing = abs(a.normal - b.normal)
                ov = overlap_1d(a.t_min, a.t_max, b.t_min, b.t_max)
                shorter, longer = min(a.t_len, b.t_len), max(a.t_len, b.t_len)
                if not (width_min <= spacing <= width_max):
                    continue
                if ov <= 0 or ov < shorter * 0.4:
                    continue
                if longer < shorter * 1.2:
                    continue
                if angle_delta(a.line.angle_deg, b.line.angle_deg) > max(tol_angle, 3.0):
                    continue
                cl = emit(a, b)
                if cl is None:
                    continue
                if cl not in results:
                    results.append(cl)
    return results


# --------------------------------------------------------------------------- #
# network snapping / extension
# --------------------------------------------------------------------------- #
def snap_to_columns(seg: dict, columns: list[dict],
                    perp_tol: float = 300.0, endpoint_tol: float = 1200.0) -> dict:
    """Pull beam endpoints onto a column centre when they land on that column."""
    x1, y1, ux, uy, L = segment_vector(seg)
    out = {"start": list(seg["start"]), "end": list(seg["end"])}
    for key, t in (("start", 0.0), ("end", L)):
        px, py = x1 + ux * t, y1 + uy * t
        best = None
        for col in columns:
            cx, cy = col["center"]
            d = math.hypot(px - cx, py - cy)
            if d > endpoint_tol:
                continue
            perp = abs(-(cx - x1) * uy + (cy - y1) * ux)
            along = (cx - x1) * ux + (cy - y1) * uy
            if perp > perp_tol or along < -400.0 or along > L + 400.0:
                continue
            score = (d, perp)
            if best is None or score < best[0]:
                best = (score, (cx, cy))
        if best:
            out[key] = [best[1][0], best[1][1]]
    return out


def segments_intersection(a, b, tol: float = 1.0):
    """Return (t_on_a, t_on_b) if the two segments cross, else None."""
    ax1, ay1 = a["start"]
    ax2, ay2 = a["end"]
    bx1, by1 = b["start"]
    bx2, by2 = b["end"]
    dxa, dya = ax2 - ax1, ay2 - ay1
    dxb, dyb = bx2 - bx1, by2 - by1
    den = dxa * dyb - dya * dxb
    if abs(den) < 1e-9:
        return None
    t = ((bx1 - ax1) * dyb - (by1 - ay1) * dxb) / den
    u = ((bx1 - ax1) * dya - (by1 - ay1) * dxa) / den
    la = math.hypot(dxa, dya) or 1e-9
    lb = math.hypot(dxb, dyb) or 1e-9
    if -tol / la <= t <= 1 + tol / la and -tol / lb <= u <= 1 + tol / lb:
        return t, u
    return None


def point_on_segment(p, seg, tol: float = 1.0) -> float | None:
    """Return parameter t in [0,1] when p lies on the segment, else None."""
    x1, y1, ux, uy, L = segment_vector(seg)
    dx, dy = p[0] - x1, p[1] - y1
    t = (dx * ux + dy * uy) / L
    perp = abs(-dx * uy + dy * ux)
    if perp > tol or t < -tol / L or t > 1 + tol / L:
        return None
    return min(1.0, max(0.0, t))


# --------------------------------------------------------------------------- #
# planar faces (slab regions)
# --------------------------------------------------------------------------- #
def split_segments(segments: list[dict], tol: float = 1.0) -> list[dict]:
    """Split every segment at crossings and at T-junctions."""
    cuts = {i: {0.0, 1.0} for i in range(len(segments))}
    for i in range(len(segments)):
        for j in range(i + 1, len(segments)):
            hit = segments_intersection(segments[i], segments[j], tol)
            if hit:
                cuts[i].add(hit[0])
                cuts[j].add(hit[1])
    # T-junctions: an endpoint lying on another segment
    for i, seg in enumerate(segments):
        for p in (seg["start"], seg["end"]):
            for j, other in enumerate(segments):
                if i == j:
                    continue
                t = point_on_segment(p, other, tol)
                if t is not None:
                    cuts[j].add(t)
    out = []
    for i, seg in enumerate(segments):
        x1, y1 = seg["start"]
        x2, y2 = seg["end"]
        ts = sorted(cuts[i])
        for a, b in zip(ts, ts[1:]):
            if (b - a) * math.hypot(x2 - x1, y2 - y1) < 1.0:
                continue
            out.append({
                "start": [x1 + (x2 - x1) * a, y1 + (y2 - y1) * a],
                "end": [x1 + (x2 - x1) * b, y1 + (y2 - y1) * b],
            })
    return out


class _NodeIndex:
    def __init__(self, tol: float):
        self.tol = tol
        self.cell = max(tol, 1.0) * 2.0
        self.pts: list[tuple[float, float]] = []
        self.grid: dict[tuple[int, int], list[int]] = {}

    def add(self, p) -> int:
        gx, gy = int(math.floor(p[0] / self.cell)), int(math.floor(p[1] / self.cell))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for idx in self.grid.get((gx + dx, gy + dy), ()):
                    q = self.pts[idx]
                    if math.hypot(q[0] - p[0], q[1] - p[1]) <= self.tol:
                        return idx
        idx = len(self.pts)
        self.pts.append((float(p[0]), float(p[1])))
        self.grid.setdefault((gx, gy), []).append(idx)
        return idx


def build_faces(segments: list[dict], node_tol: float = 60.0,
                min_area_mm2: float = 1.5e6) -> list[dict]:
    """Trace closed faces of the beam grid.

    Returns polygons with CCW orientation and their area / centroid.
    """
    split = split_segments(segments)
    nodes = _NodeIndex(node_tol)
    edges: list[tuple[int, int]] = []
    seen = set()
    for s in split:
        a = nodes.add(s["start"])
        b = nodes.add(s["end"])
        if a == b:
            continue
        key = (min(a, b), max(a, b))
        if key in seen:
            continue
        seen.add(key)
        edges.append((a, b))

    # half-edges
    half: list[tuple[int, int]] = []
    for a, b in edges:
        half.append((a, b))
        half.append((b, a))
    outgoing: dict[int, list[int]] = {}
    for hid, (a, _b) in enumerate(half):
        outgoing.setdefault(a, []).append(hid)

    def angle_of(hid: int) -> float:
        a, b = half[hid]
        pa, pb = nodes.pts[a], nodes.pts[b]
        return math.atan2(pb[1] - pa[1], pb[0] - pa[0])

    for v in outgoing:
        outgoing[v].sort(key=angle_of)

    twin = {hid: (hid ^ 1) for hid in range(len(half))}
    next_edge: dict[int, int] = {}
    for hid, (a, b) in enumerate(half):
        t = twin[hid]                    # b -> a
        ring = outgoing.get(b, [])
        if not ring:
            continue
        idx = ring.index(t)
        next_edge[hid] = ring[idx - 1]   # clockwise predecessor keeps interior on the left

    visited: set[int] = set()
    faces = []
    for start in range(len(half)):
        if start in visited:
            continue
        loop, cur = [], start
        while cur not in visited:
            visited.add(cur)
            loop.append(cur)
            cur = next_edge.get(cur, start)
        if cur != start or len(loop) < 3:
            continue
        poly = [nodes.pts[half[h][0]] for h in loop]
        area = 0.0
        for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
            area += x1 * y2 - x2 * y1
        area *= 0.5
        if area <= 0 or area < min_area_mm2:
            continue
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        faces.append({
            "polygon": [[round(x, 1), round(y, 1)] for x, y in poly],
            "area_mm2": round(area, 1),
            "area_m2": round(area / 1e6, 2),
            "centroid": [round(cx, 1), round(cy, 1)],
        })
    faces.sort(key=lambda f: -f["area_mm2"])
    return faces


def point_in_polygon(p, poly) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xin:
                inside = not inside
    return inside


def interior_point(face: dict) -> tuple[float, float]:
    """Centroid when inside the polygon, otherwise a point nudged in from an edge."""
    poly = face["polygon"]
    c = face["centroid"]
    if point_in_polygon(c, poly):
        return c
    cx, cy = c
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        dx, dy = cx - mx, cy - my
        L = math.hypot(dx, dy) or 1.0
        px, py = mx + dx / L * 50.0, my + dy / L * 50.0
        if point_in_polygon((px, py), poly):
            return px, py
        if point_in_polygon((mx, my), poly):
            return mx, my
    return c
