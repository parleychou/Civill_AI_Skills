# -*- coding: utf-8 -*-
import math
from collections import defaultdict


POINT_TOL = 1e-6
FACE_AREA_TOL = 1.0


def _point_key(point):
    return (round(float(point[0]), 6), round(float(point[1]), 6))


def _to_point(key):
    return [round(float(key[0]), 3), round(float(key[1]), 3)]


def _normalize_segment(segment):
    start = [float(segment["start"][0]), float(segment["start"][1])]
    end = [float(segment["end"][0]), float(segment["end"][1])]
    if _point_key(start) == _point_key(end):
        return None
    return {"start": start, "end": end}


def _segment_vector(segment):
    return [float(segment["end"][0]) - float(segment["start"][0]), float(segment["end"][1]) - float(segment["start"][1])]


def _segment_length(segment):
    vector = _segment_vector(segment)
    return math.hypot(vector[0], vector[1])


def _cross(a, b):
    return float(a[0]) * float(b[1]) - float(a[1]) * float(b[0])


def _dot(a, b):
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1])


def _subtract(a, b):
    return [float(a[0]) - float(b[0]), float(a[1]) - float(b[1])]


def _point_on_segment(point, segment):
    start = segment["start"]
    end = segment["end"]
    vector_a = _subtract(point, start)
    vector_b = _subtract(end, start)
    if abs(_cross(vector_a, vector_b)) > 1e-3:
        return False
    proj = _dot(vector_a, vector_b)
    if proj < -1e-3:
        return False
    if proj - _dot(vector_b, vector_b) > 1e-3:
        return False
    return True


def _intersection_point(seg_a, seg_b):
    p = seg_a["start"]
    r = _subtract(seg_a["end"], seg_a["start"])
    q = seg_b["start"]
    s = _subtract(seg_b["end"], seg_b["start"])
    denom = _cross(r, s)
    qp = _subtract(q, p)
    if abs(denom) <= POINT_TOL:
        if abs(_cross(qp, r)) > POINT_TOL:
            return []
        points = []
        for point in (seg_a["start"], seg_a["end"], seg_b["start"], seg_b["end"]):
            if _point_on_segment(point, seg_a) and _point_on_segment(point, seg_b):
                points.append(_point_key(point))
        return [list(point) for point in sorted(set(points))]
    t = _cross(qp, s) / denom
    u = _cross(qp, r) / denom
    if -POINT_TOL <= t <= 1.0 + POINT_TOL and -POINT_TOL <= u <= 1.0 + POINT_TOL:
        point = [p[0] + t * r[0], p[1] + t * r[1]]
        return [[round(point[0], 6), round(point[1], 6)]]
    return []


def _project_ratio(point, segment):
    start = segment["start"]
    vector = _subtract(segment["end"], segment["start"])
    denom = _dot(vector, vector)
    if denom <= POINT_TOL:
        return 0.0
    return _dot(_subtract(point, start), vector) / denom


def _split_segments(raw_segments):
    points_by_segment = defaultdict(set)
    for idx, segment in enumerate(raw_segments):
        points_by_segment[idx].add(_point_key(segment["start"]))
        points_by_segment[idx].add(_point_key(segment["end"]))
    for idx in range(len(raw_segments)):
        for jdx in range(idx + 1, len(raw_segments)):
            for point in _intersection_point(raw_segments[idx], raw_segments[jdx]):
                key = _point_key(point)
                points_by_segment[idx].add(key)
                points_by_segment[jdx].add(key)

    split_segments = []
    seen = set()
    for idx, segment in enumerate(raw_segments):
        points = [_to_point(point) for point in points_by_segment[idx]]
        points.sort(key=lambda point: _project_ratio(point, segment))
        for start, end in zip(points, points[1:]):
            normalized = _normalize_segment({"start": start, "end": end})
            if normalized is None or _segment_length(normalized) <= POINT_TOL:
                continue
            key = tuple(sorted((_point_key(normalized["start"]), _point_key(normalized["end"]))))
            if key in seen:
                continue
            seen.add(key)
            split_segments.append(normalized)
    return split_segments


def _build_graph(segments):
    adjacency = defaultdict(set)
    for segment in segments:
        start_key = _point_key(segment["start"])
        end_key = _point_key(segment["end"])
        adjacency[start_key].add(end_key)
        adjacency[end_key].add(start_key)
    return {key: sorted(value) for key, value in adjacency.items()}


def _angle_between(a, b):
    return math.atan2(float(b[1]) - float(a[1]), float(b[0]) - float(a[0]))


def _ordered_neighbors(adjacency):
    ordered = {}
    for node, neighbors in adjacency.items():
        ordered[node] = sorted(neighbors, key=lambda neighbor: _angle_between(node, neighbor))
    return ordered


def _trace_faces(ordered_neighbors):
    visited = set()
    faces = []
    for start, neighbors in ordered_neighbors.items():
        for nxt in neighbors:
            edge = (start, nxt)
            if edge in visited:
                continue
            face = []
            current = edge
            while current not in visited:
                visited.add(current)
                u, v = current
                face.append(u)
                neighbors_at_v = ordered_neighbors.get(v, [])
                if not neighbors_at_v:
                    break
                try:
                    back_idx = neighbors_at_v.index(u)
                except ValueError:
                    break
                next_w = neighbors_at_v[(back_idx - 1) % len(neighbors_at_v)]
                current = (v, next_w)
                if current == edge:
                    break
            if current == edge and len(face) >= 3:
                faces.append(face)
    return faces


def _signed_area(points):
    area = 0.0
    for idx, point in enumerate(points):
        next_point = points[(idx + 1) % len(points)]
        area += float(point[0]) * float(next_point[1]) - float(next_point[0]) * float(point[1])
    return area / 2.0


def _simplify_polygon(points):
    if len(points) < 3:
        return points
    simplified = []
    count = len(points)
    for idx, point in enumerate(points):
        prev_point = points[idx - 1]
        next_point = points[(idx + 1) % count]
        vec_a = _subtract(point, prev_point)
        vec_b = _subtract(next_point, point)
        if abs(_cross(vec_a, vec_b)) <= 1e-3 and _dot(vec_a, vec_b) >= 0.0:
            continue
        simplified.append(point)
    return simplified


def _canonical_face(points):
    keys = [_point_key(point) for point in points]
    rotations = []
    for idx in range(len(keys)):
        rotations.append(tuple(keys[idx:] + keys[:idx]))
    reversed_keys = list(reversed(keys))
    for idx in range(len(reversed_keys)):
        rotations.append(tuple(reversed_keys[idx:] + reversed_keys[:idx]))
    return min(rotations)


def _polygon_center(points):
    area = _signed_area(points)
    if abs(area) <= POINT_TOL:
        return [round(sum(point[0] for point in points) / len(points), 3), round(sum(point[1] for point in points) / len(points), 3)]
    cx = 0.0
    cy = 0.0
    for idx, point in enumerate(points):
        next_point = points[(idx + 1) % len(points)]
        cross = float(point[0]) * float(next_point[1]) - float(next_point[0]) * float(point[1])
        cx += (float(point[0]) + float(next_point[0])) * cross
        cy += (float(point[1]) + float(next_point[1])) * cross
    factor = 1.0 / (6.0 * area)
    return [round(cx * factor, 3), round(cy * factor, 3)]


def _normalize_direction(vector):
    length = math.hypot(float(vector[0]), float(vector[1]))
    if length <= POINT_TOL:
        return [0.0, 0.0]
    dx = float(vector[0]) / length
    dy = float(vector[1]) / length
    if dx < -POINT_TOL or (abs(dx) <= POINT_TOL and dy < -POINT_TOL):
        dx *= -1.0
        dy *= -1.0
    return [round(dx, 6), round(dy, 6)]


def _infer_span_directions(points):
    edges = []
    for idx, point in enumerate(points):
        next_point = points[(idx + 1) % len(points)]
        vector = _subtract(next_point, point)
        length = math.hypot(vector[0], vector[1])
        if length <= POINT_TOL:
            continue
        edges.append((length, _normalize_direction(vector)))
    if not edges:
        return [1.0, 0.0], [0.0, 1.0]
    edges.sort(reverse=True)
    long_dir = edges[0][1]
    short_dir = [-long_dir[1], long_dir[0]]
    min_long = None
    max_long = None
    min_short = None
    max_short = None
    for point in points:
        long_proj = _dot(point, long_dir)
        short_proj = _dot(point, short_dir)
        min_long = long_proj if min_long is None else min(min_long, long_proj)
        max_long = long_proj if max_long is None else max(max_long, long_proj)
        min_short = short_proj if min_short is None else min(min_short, short_proj)
        max_short = short_proj if max_short is None else max(max_short, short_proj)
    if (max_short - min_short) > (max_long - min_long):
        long_dir, short_dir = short_dir, long_dir
    return [round(value, 6) for value in short_dir], [round(value, 6) for value in long_dir]


def build_slabs_from_beams(beams):
    raw_segments = []
    for beam in beams:
        normalized = _normalize_segment(beam)
        if normalized is None:
            continue
        raw_segments.append(normalized)
    return build_slabs_from_segments(_split_segments(raw_segments))


def split_beams_for_slab_topology(beams):
    raw_segments = []
    for beam in beams:
        normalized = _normalize_segment(beam)
        if normalized is None:
            continue
        raw_segments.append(normalized)
    if not raw_segments:
        return []
    return _split_segments(raw_segments)


def build_slabs_from_segments(split_segments):
    if not split_segments:
        return []

    adjacency = _build_graph(split_segments)
    ordered_neighbors = _ordered_neighbors(adjacency)
    faces = _trace_faces(ordered_neighbors)

    slabs = []
    seen_faces = set()
    for face in faces:
        polygon = [_to_point(point) for point in face]
        polygon = _simplify_polygon(polygon)
        if len(polygon) < 3:
            continue
        area = _signed_area(polygon)
        if area <= FACE_AREA_TOL:
            continue
        face_key = _canonical_face(polygon)
        if face_key in seen_faces:
            continue
        seen_faces.add(face_key)
        short_dir, long_dir = _infer_span_directions(polygon)
        slabs.append(
            {
                "polygon": polygon,
                "center": _polygon_center(polygon),
                "short_span_direction": short_dir,
                "long_span_direction": long_dir,
            }
        )
    return slabs


def build_slab_topology(beams):
    split_segments = split_beams_for_slab_topology(beams)
    return {"segments": split_segments, "slabs": build_slabs_from_segments(split_segments)}
