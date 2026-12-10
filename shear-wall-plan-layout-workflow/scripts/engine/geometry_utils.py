# -*- coding: utf-8 -*-
"""Shared 2D geometric utilities for shear-wall structural plan layout."""

from __future__ import annotations

import math
from typing import Sequence

EPS = 1e-6


def round_point(point, ndigits: int = 3) -> list[float]:
    return [round(float(point[0]), ndigits), round(float(point[1]), ndigits)]


def dot(a, b) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1])


def cross(a, b) -> float:
    return float(a[0]) * float(b[1]) - float(a[1]) * float(b[0])


def cross3(o, a, b) -> float:
    return (float(a[0]) - float(o[0])) * (float(b[1]) - float(o[1])) - (float(a[1]) - float(o[1])) * (float(b[0]) - float(o[0]))


def subtract(a, b) -> list[float]:
    return [float(a[0]) - float(b[0]), float(a[1]) - float(b[1])]


def line_length(start, end) -> float:
    return math.hypot(float(end[0]) - float(start[0]), float(end[1]) - float(start[1]))


def midpoint(start, end) -> list[float]:
    return [
        round((float(start[0]) + float(end[0])) * 0.5, 3),
        round((float(start[1]) + float(end[1])) * 0.5, 3),
    ]


def normalize_direction(dx_or_start, dy_or_end=None) -> list[float]:
    if dy_or_end is None:
        dx, dy = float(dx_or_start[0]), float(dx_or_start[1])
    elif isinstance(dx_or_start, (list, tuple)) and isinstance(dy_or_end, (list, tuple)):
        dx = float(dy_or_end[0]) - float(dx_or_start[0])
        dy = float(dy_or_end[1]) - float(dx_or_start[1])
    else:
        dx, dy = float(dx_or_start), float(dy_or_end)
    length = math.hypot(dx, dy)
    if length <= EPS:
        return [0.0, 0.0]
    ux, uy = dx / length, dy / length
    if ux < -EPS or (abs(ux) <= EPS and uy < -EPS):
        ux, uy = -ux, -uy
    return [round(ux, 6), round(uy, 6)]


def unit_vector(start, end) -> list[float]:
    dx = float(end[0]) - float(start[0])
    dy = float(end[1]) - float(start[1])
    length = math.hypot(dx, dy)
    if length <= EPS:
        return [0.0, 0.0]
    return [dx / length, dy / length]


def normal_vector(direction) -> list[float]:
    return [-float(direction[1]), float(direction[0])]


def axis_angle_deg(start, end) -> float:
    return round(math.degrees(math.atan2(float(end[1]) - float(start[1]), float(end[0]) - float(start[0]))) % 180.0, 3)


def vector_angle_full_deg(start, end) -> float:
    return math.degrees(math.atan2(float(end[1]) - float(start[1]), float(end[0]) - float(start[0]))) % 360.0


def direction_diff_deg(a: float, b: float) -> float:
    diff = abs((float(a) - float(b)) % 360.0)
    return min(diff, 360.0 - diff)


def direction_diff_180(a: float, b: float) -> float:
    diff = abs((float(a) - float(b)) % 180.0)
    return min(diff, 180.0 - diff)


def point_line_distance(point, start, end) -> float:
    x0, y0 = float(point[0]), float(point[1])
    x1, y1 = float(start[0]), float(start[1])
    x2, y2 = float(end[0]), float(end[1])
    dx, dy = x2 - x1, y2 - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return line_length(point, start)
    t = ((x0 - x1) * dx + (y0 - y1) * dy) / denom
    return math.hypot(x0 - (x1 + t * dx), y0 - (y1 + t * dy))


def point_segment_distance(point, start, end) -> float:
    x0, y0 = float(point[0]), float(point[1])
    x1, y1 = float(start[0]), float(start[1])
    x2, y2 = float(end[0]), float(end[1])
    dx, dy = x2 - x1, y2 - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return line_length(point, start)
    t = max(0.0, min(1.0, ((x0 - x1) * dx + (y0 - y1) * dy) / denom))
    return math.hypot(x0 - (x1 + t * dx), y0 - (y1 + t * dy))


def projection_ratio(point, start, end) -> float:
    dx = float(end[0]) - float(start[0])
    dy = float(end[1]) - float(start[1])
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return 0.0
    return ((float(point[0]) - float(start[0])) * dx + (float(point[1]) - float(start[1])) * dy) / denom


def point_on_segment(point, start, end, tol: float = 2.0) -> bool:
    if point_line_distance(point, start, end) > tol:
        return False
    seg_len = line_length(start, end)
    if seg_len <= EPS:
        return line_length(point, start) <= tol
    ratio = projection_ratio(point, start, end)
    pad = tol / seg_len
    return -pad <= ratio <= 1.0 + pad


def line_intersection(p1, p2, p3, p4):
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    x3, y3 = float(p3[0]), float(p3[1])
    x4, y4 = float(p4[0]), float(p4[1])
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) <= 1e-9:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return [round(px, 3), round(py, 3)]


def segment_intersection(p1, p2, p3, p4, tol: float = 1e-6):
    r = subtract(p2, p1)
    s = subtract(p4, p3)
    den = cross(r, s)
    if abs(den) <= 1e-9:
        return None
    qp = subtract(p3, p1)
    t = cross(qp, s) / den
    u = cross(qp, r) / den
    if -tol <= t <= 1.0 + tol and -tol <= u <= 1.0 + tol:
        return [round(float(p1[0]) + t * r[0], 3), round(float(p1[1]) + t * r[1], 3)]
    return None


def segments_intersect(p1, q1, p2, q2, tol: float = 1e-6) -> bool:
    if segment_intersection(p1, q1, p2, q2, tol=tol) is not None:
        return True
    # Collinear overlap check
    r = subtract(q1, p1)
    s = subtract(q2, p2)
    if abs(cross(r, s)) <= 1e-6 and abs(cross(subtract(p2, p1), r)) <= 1e-3:
        for pt in (p1, q1):
            if point_on_segment(pt, p2, q2, tol=1.0):
                return True
        for pt in (p2, q2):
            if point_on_segment(pt, p1, q1, tol=1.0):
                return True
    return False


def segments_strictly_cross(p1, q1, p2, q2, endpoint_tol: float = 5.0) -> bool:
    pt = segment_intersection(p1, q1, p2, q2)
    if pt is None:
        return False
    if min(line_length(pt, p1), line_length(pt, q1)) <= endpoint_tol:
        return False
    if min(line_length(pt, p2), line_length(pt, q2)) <= endpoint_tol:
        return False
    return True


def ray_segment_hit(origin, direction_deg: float, seg_start, seg_end):
    rad = math.radians(float(direction_deg))
    p2 = [float(origin[0]) + math.cos(rad), float(origin[1]) + math.sin(rad)]
    x1, y1 = float(origin[0]), float(origin[1])
    x2, y2 = p2[0], p2[1]
    x3, y3 = float(seg_start[0]), float(seg_start[1])
    x4, y4 = float(seg_end[0]), float(seg_end[1])
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) <= 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / den
    if t <= 1e-6 or u < -1e-6 or u > 1.0 + 1e-6:
        return None
    hit = [round(x1 + t * (x2 - x1), 3), round(y1 + t * (y2 - y1), 3)]
    return {"point": hit, "distance": round(line_length(origin, hit), 3)}


def signed_polygon_area(polygon: Sequence) -> float:
    n = len(polygon)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = float(polygon[i][0]), float(polygon[i][1])
        x2, y2 = float(polygon[(i + 1) % n][0]), float(polygon[(i + 1) % n][1])
        area += x1 * y2 - x2 * y1
    return area * 0.5


def polygon_area(polygon: Sequence) -> float:
    return abs(signed_polygon_area(polygon))


def polygon_centroid(polygon: Sequence) -> list[float]:
    n = len(polygon)
    if n == 0:
        return [0.0, 0.0]
    area = signed_polygon_area(polygon)
    if abs(area) <= EPS:
        return [
            round(sum(float(p[0]) for p in polygon) / n, 3),
            round(sum(float(p[1]) for p in polygon) / n, 3),
        ]
    cx = cy = 0.0
    for i in range(n):
        x1, y1 = float(polygon[i][0]), float(polygon[i][1])
        x2, y2 = float(polygon[(i + 1) % n][0]), float(polygon[(i + 1) % n][1])
        c = x1 * y2 - x2 * y1
        cx += (x1 + x2) * c
        cy += (y1 + y2) * c
    f = 1.0 / (6.0 * area)
    return [round(cx * f, 3), round(cy * f, 3)]


def clean_polygon_vertices(points: Sequence, tol: float = 0.5) -> list[list[float]]:
    cleaned: list[list[float]] = []
    for pt in points:
        p = round_point(pt)
        if cleaned and line_length(cleaned[-1], p) <= tol:
            continue
        cleaned.append(p)
    while len(cleaned) >= 2 and line_length(cleaned[0], cleaned[-1]) <= tol:
        cleaned.pop()
    return cleaned


def point_on_polygon_boundary(point, polygon: Sequence, tol: float = 3.0) -> bool:
    n = len(polygon)
    for i in range(n):
        if point_on_segment(point, polygon[i], polygon[(i + 1) % n], tol=tol):
            return True
    return False


def point_in_polygon(point, polygon: Sequence, include_boundary: bool = False) -> bool:
    n = len(polygon)
    if n < 3:
        return False
    if point_on_polygon_boundary(point, polygon, tol=1.5):
        return include_boundary
    x, y = float(point[0]), float(point[1])
    inside = False
    for i in range(n):
        x1, y1 = float(polygon[i][0]), float(polygon[i][1])
        x2, y2 = float(polygon[(i + 1) % n][0]), float(polygon[(i + 1) % n][1])
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1):
            inside = not inside
    return inside


def polygon_bbox(polygon: Sequence) -> tuple[float, float, float, float]:
    xs = [float(p[0]) for p in polygon]
    ys = [float(p[1]) for p in polygon]
    return (min(xs), min(ys), max(xs), max(ys))


def bbox_overlap(b1, b2, tol: float = 0.0) -> bool:
    return not (b1[2] < b2[0] - tol or b1[0] > b2[2] + tol or b1[3] < b2[1] - tol or b1[1] > b2[3] + tol)


def polygon_intersects(poly_a: Sequence, poly_b: Sequence) -> bool:
    if len(poly_a) < 3 or len(poly_b) < 3:
        return False
    if not bbox_overlap(polygon_bbox(poly_a), polygon_bbox(poly_b), tol=1.0):
        return False
    for p in poly_a:
        if point_in_polygon(p, poly_b, include_boundary=True):
            return True
    for p in poly_b:
        if point_in_polygon(p, poly_a, include_boundary=True):
            return True
    na, nb = len(poly_a), len(poly_b)
    for i in range(na):
        a1, a2 = poly_a[i], poly_a[(i + 1) % na]
        for j in range(nb):
            b1, b2 = poly_b[j], poly_b[(j + 1) % nb]
            if segments_intersect(a1, a2, b1, b2):
                return True
    return False


def estimate_polygon_overlap_ratio(slab_poly: Sequence, region_poly: Sequence, grid_n: int = 9) -> float:
    """Estimate fraction of slab_poly area covered by region_poly via bbox-clipped interior sampling."""
    if len(slab_poly) < 3 or len(region_poly) < 3:
        return 0.0
    sb = polygon_bbox(slab_poly)
    rb = polygon_bbox(region_poly)
    if not bbox_overlap(sb, rb, tol=1.0):
        return 0.0
    # Fast exact check: all slab vertices & centroid inside region
    if all(point_in_polygon(p, region_poly, include_boundary=True) for p in slab_poly) and point_in_polygon(
        polygon_centroid(slab_poly), region_poly, include_boundary=True
    ):
        return 1.0
    sx0, sy0, sx1, sy1 = sb
    dx = (sx1 - sx0) / float(grid_n)
    dy = (sy1 - sy0) / float(grid_n)
    if dx <= EPS or dy <= EPS:
        return 0.0
    total_in_slab = 0
    in_both = 0
    for i in range(grid_n):
        px = sx0 + (i + 0.5) * dx
        for j in range(grid_n):
            py = sy0 + (j + 0.5) * dy
            if point_in_polygon((px, py), slab_poly, include_boundary=False):
                total_in_slab += 1
                if point_in_polygon((px, py), region_poly, include_boundary=True):
                    in_both += 1
    if total_in_slab == 0:
        c = polygon_centroid(slab_poly)
        return 1.0 if point_in_polygon(c, region_poly, include_boundary=True) else 0.0
    return in_both / float(total_in_slab)


def segment_intersects_polygon_interior(start, end, polygon: Sequence, samples: int = 9, boundary_tol: float = 4.0) -> bool:
    """True if the segment cuts into the strict interior of polygon (allowing boundary-aligned edges)."""
    if len(polygon) < 3:
        return False
    # If both endpoints lie on polygon boundary and midpoint is on boundary -> edge-aligned (allowed for perimeter/doorway beams)
    mid = midpoint(start, end)
    if (
        point_on_polygon_boundary(start, polygon, tol=boundary_tol)
        and point_on_polygon_boundary(end, polygon, tol=boundary_tol)
        and point_on_polygon_boundary(mid, polygon, tol=boundary_tol)
    ):
        return False
    for k in range(1, samples):
        t = k / float(samples)
        pt = [
            float(start[0]) + (float(end[0]) - float(start[0])) * t,
            float(start[1]) + (float(end[1]) - float(start[1])) * t,
        ]
        if point_in_polygon(pt, polygon, include_boundary=False):
            return True
    # Also check strict crossing with polygon edges
    n = len(polygon)
    for i in range(n):
        if segments_strictly_cross(start, end, polygon[i], polygon[(i + 1) % n], endpoint_tol=boundary_tol):
            return True
    return False


def convex_hull(points: Sequence) -> list[list[float]]:
    pts = sorted(set((round(float(p[0]), 6), round(float(p[1]), 6)) for p in points))
    if len(pts) <= 1:
        return [[p[0], p[1]] for p in pts]
    lower = []
    for p in pts:
        while len(lower) >= 2 and cross3(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross3(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return [[p[0], p[1]] for p in (lower[:-1] + upper[:-1])]


def simplify_near_collinear(points: Sequence, distance_tol: float = 50.0, area_tol: float = 50000.0) -> list[list[float]]:
    if len(points) <= 3:
        return [list(p) for p in points]
    simplified = [list(p) for p in points]
    changed = True
    while changed and len(simplified) > 3:
        changed = False
        nxt = []
        n = len(simplified)
        for i in range(n):
            p0, p1, p2 = simplified[i - 1], simplified[i], simplified[(i + 1) % n]
            tri = abs(cross3(p0, p1, p2)) * 0.5
            if tri <= area_tol:
                if abs((line_length(p0, p1) + line_length(p1, p2)) - line_length(p0, p2)) <= distance_tol:
                    changed = True
                    continue
            nxt.append(p1)
        simplified = nxt if nxt else simplified
    return simplified


def offset_convex_polygon(points: Sequence, offset: float) -> list[list[float]]:
    if not points:
        return []
    if len(points) == 1:
        x, y = float(points[0][0]), float(points[0][1])
        d = float(offset)
        return [[x - d, y - d], [x + d, y - d], [x + d, y + d], [x - d, y + d]]
    shifted = []
    n = len(points)
    for i in range(n):
        p1, p2 = points[i], points[(i + 1) % n]
        dx = float(p2[0]) - float(p1[0])
        dy = float(p2[1]) - float(p1[1])
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            continue
        nx, ny = dy / length, -dx / length
        shifted.append(([p1[0] + nx * offset, p1[1] + ny * offset], [p2[0] + nx * offset, p2[1] + ny * offset]))
    res = []
    for i in range(len(shifted)):
        p = line_intersection(shifted[i - 1][0], shifted[i - 1][1], shifted[i][0], shifted[i][1])
        res.append(p if p is not None else round_point(shifted[i][0]))
    return res


def build_axis_boundary_polygon(axes, shear_walls=None, offset: float = 2000.0) -> list[list[float]]:
    points = []
    for ax in axes or []:
        points.append(ax["start"])
        points.append(ax["end"])
    for sw in shear_walls or []:
        points.append(sw["start"])
        points.append(sw["end"])
    if not points:
        return []
    hull = simplify_near_collinear(convex_hull(points))
    return offset_convex_polygon(hull, float(offset))


def polyline_to_segments(polyline: dict) -> list[dict]:
    pts = [round_point(p) for p in polyline.get("points", [])]
    if len(pts) < 2:
        return []
    segs = []
    for a, b in zip(pts, pts[1:]):
        if line_length(a, b) > 0.5:
            segs.append({"layer": polyline.get("layer", ""), "start": a, "end": b})
    if polyline.get("closed") and line_length(pts[0], pts[-1]) > 0.5:
        segs.append({"layer": polyline.get("layer", ""), "start": pts[-1], "end": pts[0]})
    return segs


def interior_point_in_polygon(polygon: Sequence) -> list[float]:
    """Return a point guaranteed to lie strictly inside polygon (handles non-convex / L / ring shapes)."""
    c = polygon_centroid(polygon)
    if point_in_polygon(c, polygon, include_boundary=False):
        return c
    x0, y0, x1, y1 = polygon_bbox(polygon)
    for gn in (7, 13, 21):
        dx = (x1 - x0) / float(gn)
        dy = (y1 - y0) / float(gn)
        best = None
        best_dist = -1.0
        for i in range(gn):
            px = x0 + (i + 0.5) * dx
            for j in range(gn):
                py = y0 + (j + 0.5) * dy
                pt = [px, py]
                if not point_in_polygon(pt, polygon, include_boundary=False):
                    continue
                d_edge = min(
                    point_segment_distance(pt, polygon[k], polygon[(k + 1) % len(polygon)])
                    for k in range(len(polygon))
                )
                if d_edge > best_dist:
                    best_dist = d_edge
                    best = pt
        if best is not None:
            return round_point(best)
    return c
