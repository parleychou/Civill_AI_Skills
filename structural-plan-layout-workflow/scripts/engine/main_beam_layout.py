# -*- coding: utf-8 -*-
import math

from floor_naming import build_beam_id, resolve_floor_prefix, strip_floor_prefix


AXIS_PROJECTION_TOL = 0.001
MIN_MAIN_BEAM_SPAN = 1000.0
VALIDATION_ANGLE_TOL = 30.0


def line_length(start, end):
    return math.hypot(float(end[0]) - float(start[0]), float(end[1]) - float(start[1]))


def point_line_distance(point, start, end):
    x0, y0 = float(point[0]), float(point[1])
    x1, y1 = float(start[0]), float(start[1])
    x2, y2 = float(end[0]), float(end[1])
    dx = x2 - x1
    dy = y2 - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return line_length(point, start)
    t = ((x0 - x1) * dx + (y0 - y1) * dy) / denom
    px = x1 + t * dx
    py = y1 + t * dy
    return math.hypot(x0 - px, y0 - py)


def projection_ratio(point, start, end):
    x0, y0 = float(point[0]), float(point[1])
    x1, y1 = float(start[0]), float(start[1])
    x2, y2 = float(end[0]), float(end[1])
    dx = x2 - x1
    dy = y2 - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return 0.0
    return ((x0 - x1) * dx + (y0 - y1) * dy) / denom


def axis_angle_deg(start, end):
    return round(math.degrees(math.atan2(float(end[1]) - float(start[1]), float(end[0]) - float(start[0]))) % 180.0, 3)


def vector_angle_full_deg(start, end):
    return math.degrees(math.atan2(float(end[1]) - float(start[1]), float(end[0]) - float(start[0]))) % 360.0


def direction_diff_deg(a, b):
    diff = abs((float(a) - float(b)) % 360.0)
    return min(diff, 360.0 - diff)


def build_axis_hosting(columns, axes, distance_tol=250.0):
    host_map = {}
    for axis in axes:
        members = []
        for column in columns:
            dist = point_line_distance(column["center"], axis["start"], axis["end"])
            if dist > distance_tol:
                continue
            ratio = projection_ratio(column["center"], axis["start"], axis["end"])
            if ratio < -AXIS_PROJECTION_TOL or ratio > 1.0 + AXIS_PROJECTION_TOL:
                continue
            members.append({"column": column, "ratio": ratio, "distance": round(dist, 3)})
        members.sort(key=lambda item: item["ratio"])
        host_map[axis["id"]] = members
    return host_map


def attach_hosting_axes(columns, axes, distance_tol=250.0):
    host_map = build_axis_hosting(columns, axes, distance_tol=distance_tol)
    by_id = {column["id"]: dict(column) for column in columns}
    for column in by_id.values():
        column["hosting_axes"] = []
    for axis in axes:
        for item in host_map.get(axis["id"], []):
            by_id[item["column"]["id"]]["hosting_axes"].append(
                {
                    "id": axis["id"],
                    "start": axis["start"],
                    "end": axis["end"],
                    "angle_deg": axis_angle_deg(axis["start"], axis["end"]),
                    "distance": item["distance"],
                }
            )
    return list(by_id.values())


def local_direction_set(column):
    directions = []
    seen = []
    for axis in column.get("hosting_axes", []):
        base = float(axis["angle_deg"]) % 360.0
        for angle in (base, (base + 180.0) % 360.0, (base + 90.0) % 360.0, (base + 270.0) % 360.0):
            if any(direction_diff_deg(angle, existing) <= 5.0 for existing in seen):
                continue
            seen.append(angle)
            directions.append(round(angle, 3))
    return directions


def assign_main_beam_section(beam):
    span = float(beam.get("span") or 0.0)
    if span <= 4200.0:
        return {"width": 250, "depth": 450, "label": "250x450"}
    if span <= 5400.0:
        return {"width": 250, "depth": 500, "label": "250x500"}
    if span <= 6600.0:
        return {"width": 250, "depth": 600, "label": "250x600"}
    if span <= 7800.0:
        return {"width": 300, "depth": 650, "label": "300x650"}
    if span <= 9000.0:
        return {"width": 300, "depth": 750, "label": "300x750"}
    return {"width": 300, "depth": 800, "label": "300x800"}


def beam_number_label(beam):
    return strip_floor_prefix(beam.get("id"))


def build_main_beams_from_axes(columns, axes, distance_tol=250.0, floor_prefix=None):
    resolved_floor_prefix = resolve_floor_prefix(floor_prefix=floor_prefix)
    host_map = build_axis_hosting(columns, axes, distance_tol=distance_tol)
    beams = []
    seen_pairs = set()
    for axis in axes:
        members = host_map.get(axis["id"], [])
        for idx in range(len(members) - 1):
            col_a = members[idx]["column"]
            col_b = members[idx + 1]["column"]
            pair_key = tuple(sorted((col_a["id"], col_b["id"])))
            if pair_key in seen_pairs:
                continue
            span = round(line_length(col_a["center"], col_b["center"]), 3)
            if span < MIN_MAIN_BEAM_SPAN:
                continue
            beam = {
                "id": build_beam_id(resolved_floor_prefix, "MB", len(beams) + 1),
                "beam_type": "main_beam_body",
                "host_grid_id": axis["id"],
                "axis_angle_deg": axis_angle_deg(axis["start"], axis["end"]),
                "column_ids": [col_a["id"], col_b["id"]],
                "centerline": [col_a["center"], col_b["center"]],
                "start": col_a["center"],
                "end": col_b["center"],
                "span": span,
            }
            beam["section"] = assign_main_beam_section(beam)
            beams.append(beam)
            seen_pairs.add(pair_key)
    return beams


def beam_vectors_at_column(existing_beams, column_id):
    vectors = []
    for beam in existing_beams:
        ids = beam.get("column_ids", [])
        if len(ids) != 2 or column_id not in ids:
            continue
        if ids[0] == column_id:
            vectors.append(vector_angle_full_deg(beam["centerline"][0], beam["centerline"][1]))
        else:
            vectors.append(vector_angle_full_deg(beam["centerline"][1], beam["centerline"][0]))
    return vectors


def direction_has_beam(existing_beams, column_id, direction_deg, tol=VALIDATION_ANGLE_TOL):
    return any(direction_diff_deg(angle, direction_deg) <= tol for angle in beam_vectors_at_column(existing_beams, column_id))


def pair_exists(existing_beams, col_a, col_b):
    target = tuple(sorted((col_a, col_b)))
    for beam in existing_beams:
        if tuple(sorted(beam.get("column_ids", []))) == target:
            return True
    return False


def point_in_polygon(point, polygon):
    x, y = float(point[0]), float(point[1])
    inside = False
    count = len(polygon)
    for idx in range(count):
        x1, y1 = polygon[idx]
        x2, y2 = polygon[(idx + 1) % count]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1):
            inside = not inside
    return inside


def orientation(a, b, c):
    value = (float(b[1]) - float(a[1])) * (float(c[0]) - float(b[0])) - (float(b[0]) - float(a[0])) * (float(c[1]) - float(b[1]))
    if abs(value) <= 1e-9:
        return 0
    return 1 if value > 0 else 2


def on_segment(a, b, c):
    return min(float(a[0]), float(c[0])) - 1e-9 <= float(b[0]) <= max(float(a[0]), float(c[0])) + 1e-9 and min(float(a[1]), float(c[1])) - 1e-9 <= float(b[1]) <= max(float(a[1]), float(c[1])) + 1e-9


def segments_intersect(p1, q1, p2, q2):
    o1 = orientation(p1, q1, p2)
    o2 = orientation(p1, q1, q2)
    o3 = orientation(p2, q2, p1)
    o4 = orientation(p2, q2, q1)
    if o1 != o2 and o3 != o4:
        return True
    if o1 == 0 and on_segment(p1, p2, q1):
        return True
    if o2 == 0 and on_segment(p1, q2, q1):
        return True
    if o3 == 0 and on_segment(p2, p1, q2):
        return True
    if o4 == 0 and on_segment(p2, q1, q2):
        return True
    return False


def beam_crosses_looklines(beam, look_lines):
    start, end = beam["centerline"]
    for line in look_lines:
        if segments_intersect(start, end, line["start"], line["end"]):
            return True
    return False


def midpoint_in_opening(beam, opening_regions):
    start, end = beam["centerline"]
    midpoint = [(float(start[0]) + float(end[0])) / 2.0, (float(start[1]) + float(end[1])) / 2.0]
    for region in opening_regions:
        if point_in_polygon(midpoint, region["polygon"]):
            return True
    return False


def nearest_column_in_direction(base_column, columns, direction_deg, existing_beams):
    best = None
    for other in columns:
        if other["id"] == base_column["id"]:
            continue
        if pair_exists(existing_beams, base_column["id"], other["id"]):
            continue
        angle = vector_angle_full_deg(base_column["center"], other["center"])
        if direction_diff_deg(angle, direction_deg) > VALIDATION_ANGLE_TOL:
            continue
        span = line_length(base_column["center"], other["center"])
        if span < MIN_MAIN_BEAM_SPAN:
            continue
        score = (span, other["id"])
        if best is None or score < best[0]:
            best = (score, other)
    return best[1] if best else None


def build_axis_validation_repair_beams(
    columns,
    axes,
    existing_beams,
    look_lines,
    opening_regions,
    distance_tol=250.0,
    floor_prefix=None,
):
    resolved_floor_prefix = resolve_floor_prefix(floor_prefix=floor_prefix)
    columns = attach_hosting_axes(columns, axes, distance_tol=distance_tol)
    by_id = {column["id"]: column for column in columns}
    searches = {}
    for column in columns:
        for direction_deg in local_direction_set(column):
            key = (column["id"], round(direction_deg, 3))
            if direction_has_beam(existing_beams, column["id"], direction_deg):
                searches[key] = None
                continue
            searches[key] = nearest_column_in_direction(column, columns, direction_deg, existing_beams)

    existing_pairs = {tuple(sorted(beam.get("column_ids", []))) for beam in existing_beams}
    added_pairs = set()
    beams = []
    for (column_id, direction_deg), target in searches.items():
        if target is None:
            continue
        reverse_match = False
        for target_direction in local_direction_set(by_id[target["id"]]):
            if direction_diff_deg(target_direction, (direction_deg + 180.0) % 360.0) > VALIDATION_ANGLE_TOL:
                continue
            reverse_target = searches.get((target["id"], round(target_direction, 3)))
            if reverse_target is not None and reverse_target["id"] == column_id:
                reverse_match = True
                break
        if not reverse_match:
            continue
        pair_key = tuple(sorted((column_id, target["id"])))
        if pair_key in existing_pairs or pair_key in added_pairs:
            continue
        beam = {
            "id": build_beam_id(resolved_floor_prefix, "MBV", len(beams) + 1),
            "beam_type": "main_beam_body",
            "generation_source": "axis_validation_repair",
            "host_grid_id": None,
            "axis_angle_deg": round(axis_angle_deg(by_id[column_id]["center"], target["center"]), 3),
            "column_ids": [column_id, target["id"]],
            "centerline": [by_id[column_id]["center"], target["center"]],
            "start": by_id[column_id]["center"],
            "end": target["center"],
            "span": round(line_length(by_id[column_id]["center"], target["center"]), 3),
        }
        if midpoint_in_opening(beam, opening_regions):
            continue
        if beam_crosses_looklines(beam, look_lines):
            continue
        candidate_a = vector_angle_full_deg(beam["start"], beam["end"])
        candidate_b = vector_angle_full_deg(beam["end"], beam["start"])
        start_vectors = beam_vectors_at_column(existing_beams, column_id)
        end_vectors = beam_vectors_at_column(existing_beams, target["id"])
        if any(direction_diff_deg(angle, candidate_a) < VALIDATION_ANGLE_TOL for angle in start_vectors):
            continue
        if any(direction_diff_deg(angle, candidate_b) < VALIDATION_ANGLE_TOL for angle in end_vectors):
            continue
        beam["section"] = assign_main_beam_section(beam)
        beams.append(beam)
        added_pairs.add(pair_key)
    return beams
