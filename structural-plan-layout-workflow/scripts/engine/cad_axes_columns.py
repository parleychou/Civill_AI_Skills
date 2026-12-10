# -*- coding: utf-8 -*-
import math
from collections import defaultdict


MIN_COLUMN_SIZE = 250.0
MAX_COLUMN_ASPECT_RATIO = 4.0


def round_point(point, ndigits=3):
    return [round(float(point[0]), ndigits), round(float(point[1]), ndigits)]


def polyline_to_segments(polyline):
    points = [round_point(point) for point in polyline.get("points", [])]
    if len(points) < 2:
        return []
    segments = []
    for idx in range(len(points) - 1):
        start = points[idx]
        end = points[idx + 1]
        if start == end:
            continue
        segments.append({"layer": polyline.get("layer", ""), "start": start, "end": end})
    if polyline.get("closed") and points[0] != points[-1]:
        segments.append({"layer": polyline.get("layer", ""), "start": points[-1], "end": points[0]})
    return segments


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def convex_hull(points):
    pts = sorted(set((round(float(x), 6), round(float(y), 6)) for x, y in points))
    if len(pts) <= 1:
        return [list(pts[0])] if pts else []
    lower = []
    for point in pts:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper = []
    for point in reversed(pts):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    hull = lower[:-1] + upper[:-1]
    return [[point[0], point[1]] for point in hull]


def simplify_near_collinear(points, distance_tol=50.0, area_tol=50000.0):
    if len(points) <= 3:
        return [list(point) for point in points]
    simplified = [list(point) for point in points]
    changed = True
    while changed and len(simplified) > 3:
        changed = False
        next_points = []
        count = len(simplified)
        for idx in range(count):
            prev_pt = simplified[idx - 1]
            pt = simplified[idx]
            next_pt = simplified[(idx + 1) % count]
            tri_area = abs(_cross(prev_pt, pt, next_pt)) / 2.0
            if tri_area <= area_tol:
                d1 = math.hypot(pt[0] - prev_pt[0], pt[1] - prev_pt[1])
                d2 = math.hypot(next_pt[0] - pt[0], next_pt[1] - pt[1])
                d3 = math.hypot(next_pt[0] - prev_pt[0], next_pt[1] - prev_pt[1])
                if abs((d1 + d2) - d3) <= distance_tol:
                    changed = True
                    continue
            next_points.append(pt)
        simplified = next_points if next_points else simplified
    return simplified


def _line_intersection(p1, p2, p3, p4):
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) <= 1e-9:
        return [round(x2, 3), round(y2, 3)]
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return [round(px, 3), round(py, 3)]


def offset_convex_polygon(points, offset):
    if not points:
        return []
    if len(points) == 1:
        x, y = points[0]
        d = float(offset)
        return [[x - d, y - d], [x + d, y - d], [x + d, y + d], [x - d, y + d]]
    shifted = []
    count = len(points)
    for idx in range(count):
        p1 = points[idx]
        p2 = points[(idx + 1) % count]
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            continue
        nx = dy / length
        ny = -dx / length
        shifted.append((
            [p1[0] + nx * offset, p1[1] + ny * offset],
            [p2[0] + nx * offset, p2[1] + ny * offset],
        ))
    result = []
    for idx in range(len(shifted)):
        prev_line = shifted[idx - 1]
        next_line = shifted[idx]
        result.append(_line_intersection(prev_line[0], prev_line[1], next_line[0], next_line[1]))
    return result


def build_axis_boundary_polygon(axes, offset=2000.0):
    points = []
    for axis in axes:
        points.append(tuple(axis["start"]))
        points.append(tuple(axis["end"]))
    hull = convex_hull(points)
    hull = simplify_near_collinear(hull)
    return offset_convex_polygon(hull, float(offset))


def normalize_axis_segments(raw_lines):
    axes = []
    seen = set()
    for line in raw_lines:
        start = tuple(round_point(line["start"]))
        end = tuple(round_point(line["end"]))
        key = tuple(sorted((start, end)))
        if key in seen:
            continue
        seen.add(key)
        axes.append(
            {
                "id": f"AX-{len(axes)+1:03d}",
                "layer": line.get("layer", ""),
                "start": list(start),
                "end": list(end),
            }
        )
    return axes


def _node_key(point, tol=1.0):
    return (round(float(point[0]) / tol), round(float(point[1]) / tol))


def _line_length(start, end):
    return math.hypot(float(end[0]) - float(start[0]), float(end[1]) - float(start[1]))


def _polygon_area(points):
    area = 0.0
    for idx in range(len(points)):
        x1, y1 = points[idx]
        x2, y2 = points[(idx + 1) % len(points)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _order_points(points):
    cx = sum(point[0] for point in points) / len(points)
    cy = sum(point[1] for point in points) / len(points)
    return sorted(points, key=lambda point: math.atan2(point[1] - cy, point[0] - cx))


def _build_rectangle_from_points(points):
    ordered = _order_points(points)
    edges = [_line_length(ordered[idx], ordered[(idx + 1) % 4]) for idx in range(4)]
    if min(edges) <= 0.0:
        return None
    if abs(edges[0] - edges[2]) > 2.0 or abs(edges[1] - edges[3]) > 2.0:
        return None
    area = _polygon_area(ordered)
    if area <= 1.0:
        return None
    dim_max = max(edges[0], edges[1], edges[2], edges[3])
    dim_min = min(edges[0], edges[1], edges[2], edges[3])
    # A structural column is never thinner than ~250 mm and has L/B < 4.0 (L/B >= 4.0 is a shear wall).
    if dim_min < MIN_COLUMN_SIZE:
        return None
    if (dim_max / max(dim_min, 1.0)) >= MAX_COLUMN_ASPECT_RATIO:
        return None
    # Preserve X-span (width=B) and Y-span (height=H) when axis-aligned so EccX/EccY & section match YJK
    dx0 = ordered[1][0] - ordered[0][0]
    dy0 = ordered[1][1] - ordered[0][1]
    e0_len = max(math.hypot(dx0, dy0), 1e-6)
    if abs(dx0) / e0_len >= 0.99 or abs(dy0) / e0_len >= 0.99:
        xs = [p[0] for p in ordered]
        ys = [p[1] for p in ordered]
        width = max(xs) - min(xs)
        height = max(ys) - min(ys)
    else:
        width = dim_max
        height = dim_min
    cx = round(sum(point[0] for point in ordered) / 4.0, 3)
    cy = round(sum(point[1] for point in ordered) / 4.0, 3)
    outline = [[round(point[0], 3), round(point[1], 3)] for point in ordered]
    return {
        "outline": outline,
        "center": [cx, cy],
        "actual_center": [cx, cy],
        "ecc_x": 0.0,
        "ecc_y": 0.0,
        "width": round(width, 3),
        "height": round(height, 3),
    }


def adapt_columns_to_axes(columns, axes, extra_margin_mm=150.0):
    """Snap each column's structural location (`center`) to hosting axis intersections (recording EccX/EccY)."""
    if not columns or not axes:
        return [dict(c) for c in (columns or [])]

    def _pt_line_dist(pt, a, b):
        dx, dy = float(b[0]) - float(a[0]), float(b[1]) - float(a[1])
        L = math.hypot(dx, dy)
        if L <= 1e-6:
            return math.hypot(float(pt[0]) - float(a[0]), float(pt[1]) - float(a[1]))
        return abs(dy * float(pt[0]) - dx * float(pt[1]) + float(b[0]) * float(a[1]) - float(b[1]) * float(a[0])) / L

    def _proj_ratio(pt, a, b):
        dx, dy = float(b[0]) - float(a[0]), float(b[1]) - float(a[1])
        L2 = dx * dx + dy * dy
        if L2 <= 1e-9:
            return 0.0
        return ((float(pt[0]) - float(a[0])) * dx + (float(pt[1]) - float(a[1])) * dy) / L2

    def _line_inter(a1, a2, b1, b2):
        x1, y1 = float(a1[0]), float(a1[1])
        x2, y2 = float(a2[0]), float(a2[1])
        x3, y3 = float(b1[0]), float(b1[1])
        x4, y4 = float(b2[0]), float(b2[1])
        den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(den) <= 1e-9:
            return None
        px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
        py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
        return [round(px, 3), round(py, 3)]

    axis_info = []
    for ax in axes:
        s, e = ax["start"], ax["end"]
        L = _line_length(s, e)
        if L <= 10.0:
            continue
        axis_info.append({"axis": ax, "start": s, "end": e, "dir": ((e[0] - s[0]) / L, (e[1] - s[1]) / L)})

    adapted = []
    for col in columns:
        rec = dict(col)
        actual = [round(float(v), 3) for v in (rec.get("actual_center") or rec["center"])]
        rec["actual_center"] = actual
        w = float(rec.get("width") or 400.0)
        h = float(rec.get("height") or 400.0)
        tol_x = 0.5 * w + extra_margin_mm
        tol_y = 0.5 * h + extra_margin_mm
        tol_axis = max(0.5 * max(w, h) + extra_margin_mm, 350.0)

        cands = []
        for ai in axis_info:
            dist = _pt_line_dist(actual, ai["start"], ai["end"])
            if dist > tol_axis:
                continue
            r = _proj_ratio(actual, ai["start"], ai["end"])
            if r < -0.08 or r > 1.08:
                continue
            cands.append((ai, dist))

        best_pair = None
        for i in range(len(cands)):
            ai, _ = cands[i]
            for j in range(i + 1, len(cands)):
                aj, _ = cands[j]
                if abs(ai["dir"][0] * aj["dir"][0] + ai["dir"][1] * aj["dir"][1]) >= 0.7:
                    continue
                inter = _line_inter(ai["start"], ai["end"], aj["start"], aj["end"])
                if inter is None:
                    continue
                dx, dy = abs(actual[0] - inter[0]), abs(actual[1] - inter[1])
                if dx > tol_x or dy > tol_y:
                    continue
                d_int = math.hypot(dx, dy)
                if d_int > 0.5 * math.hypot(w, h) + extra_margin_mm:
                    continue
                if best_pair is None or d_int < best_pair[0]:
                    best_pair = (d_int, inter, [ai["axis"]["id"], aj["axis"]["id"]])

        if best_pair is not None:
            loc = best_pair[1]
            rec["center"] = loc
            rec["ecc_x"] = round(actual[0] - loc[0], 1)
            rec["ecc_y"] = round(actual[1] - loc[1], 1)
            rec["snapped_axes"] = best_pair[2]
        elif cands:
            cands.sort(key=lambda item: item[1])
            ai, _ = cands[0]
            s, e = ai["start"], ai["end"]
            r = max(0.0, min(1.0, _proj_ratio(actual, s, e)))
            proj = [round(s[0] + (e[0] - s[0]) * r, 3), round(s[1] + (e[1] - s[1]) * r, 3)]
            if abs(actual[0] - proj[0]) <= tol_x and abs(actual[1] - proj[1]) <= tol_y:
                rec["center"] = proj
                rec["ecc_x"] = round(actual[0] - proj[0], 1)
                rec["ecc_y"] = round(actual[1] - proj[1], 1)
                rec["snapped_axes"] = [ai["axis"]["id"]]
            else:
                rec["center"] = actual
                rec["ecc_x"] = 0.0
                rec["ecc_y"] = 0.0
                rec["snapped_axes"] = []
        else:
            rec["center"] = actual
            rec["ecc_x"] = 0.0
            rec["ecc_y"] = 0.0
            rec["snapped_axes"] = []
        adapted.append(rec)
    return adapted


def detect_column_rectangles(raw_lines, tol=1.0):
    adjacency = defaultdict(list)
    segments = []
    for line in raw_lines:
        start = round_point(line["start"])
        end = round_point(line["end"])
        if _line_length(start, end) <= tol:
            continue
        idx = len(segments)
        segments.append((start, end))
        adjacency[_node_key(start, tol)].append(idx)
        adjacency[_node_key(end, tol)].append(idx)

    visited = set()
    columns = []
    for idx in range(len(segments)):
        if idx in visited:
            continue
        stack = [idx]
        component = []
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            component.append(current)
            start, end = segments[current]
            for node in (_node_key(start, tol), _node_key(end, tol)):
                for nxt in adjacency[node]:
                    if nxt not in visited:
                        stack.append(nxt)

        points = []
        for seg_idx in component:
            start, end = segments[seg_idx]
            points.append(tuple(start))
            points.append(tuple(end))
        unique = sorted(set(points))
        if len(unique) != 4 or len(component) != 4:
            continue
        rectangle = _build_rectangle_from_points(unique)
        if rectangle is None:
            continue
        rectangle["id"] = f"C-{len(columns)+1:03d}"
        columns.append(rectangle)
    return columns


def detect_columns_from_polylines(raw_polylines):
    columns = []
    for poly in raw_polylines:
        if not poly.get("closed"):
            continue
        points = [round_point(point) for point in poly.get("points", [])]
        unique = sorted(set((pt[0], pt[1]) for pt in points))
        if len(unique) != 4:
            continue
        rectangle = _build_rectangle_from_points(unique)
        if rectangle is None:
            continue
        rectangle["id"] = f"C-{len(columns)+1:03d}"
        columns.append(rectangle)
    return columns


def detect_regions_from_polylines(raw_polylines):
    regions = []
    for poly in raw_polylines:
        if not poly.get("closed"):
            continue
        points = [round_point(point) for point in poly.get("points", [])]
        if len(points) < 3:
            continue
        polygon = []
        seen = set()
        for point in points:
            key = (point[0], point[1])
            if key in seen:
                continue
            seen.add(key)
            polygon.append([point[0], point[1]])
        if len(polygon) < 3:
            continue
        regions.append({"layer": poly.get("layer", ""), "polygon": polygon})
    return regions


def detect_regions_from_lines(raw_lines, target_layers=None, tol=1.0):
    if target_layers is not None:
        raw_lines = [line for line in raw_lines if line.get("layer") in target_layers]
    adjacency = defaultdict(list)
    segments = []
    for line in raw_lines:
        start = round_point(line["start"])
        end = round_point(line["end"])
        if _line_length(start, end) <= tol:
            continue
        idx = len(segments)
        segments.append({"start": start, "end": end, "layer": line.get("layer", "")})
        adjacency[_node_key(start, tol)].append(idx)
        adjacency[_node_key(end, tol)].append(idx)

    visited = set()
    regions = []
    for idx in range(len(segments)):
        if idx in visited:
            continue
        stack = [idx]
        component = []
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            component.append(current)
            segment = segments[current]
            for node in (_node_key(segment["start"], tol), _node_key(segment["end"], tol)):
                for nxt in adjacency[node]:
                    if nxt not in visited:
                        stack.append(nxt)
        points = []
        layers = set()
        local_adj = defaultdict(list)
        for seg_idx in component:
            segment = segments[seg_idx]
            points.append(tuple(segment["start"]))
            points.append(tuple(segment["end"]))
            layers.add(segment["layer"])
            a = tuple(segment["start"])
            b = tuple(segment["end"])
            local_adj[a].append(b)
            local_adj[b].append(a)
        unique = sorted(set(points))
        if len(unique) < 3 or len(component) < 3 or len(layers) != 1:
            continue
        if any(len(neighbors) != 2 for neighbors in local_adj.values()):
            continue
        start = unique[0]
        ordered = [start]
        prev = None
        current = start
        while True:
            neighbors = local_adj[current]
            nxt = neighbors[0] if neighbors[0] != prev else neighbors[1]
            if nxt == start:
                break
            ordered.append(list(nxt))
            prev = current
            current = nxt
            if len(ordered) > len(unique):
                ordered = []
                break
        if len(ordered) != len(unique):
            continue
        polygon = [[float(point[0]), float(point[1])] for point in ordered]
        if _polygon_area(polygon) <= 1.0:
            continue
        regions.append({"layer": list(layers)[0], "polygon": polygon})
    return regions
