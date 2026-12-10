# -*- coding: utf-8 -*-
import math

from floor_naming import build_beam_id, resolve_floor_prefix, strip_floor_prefix

from main_beam_layout import (
    VALIDATION_ANGLE_TOL,
    beam_vectors_at_column,
    direction_diff_deg,
    direction_has_beam,
    line_length,
    local_direction_set,
    point_in_polygon,
    segments_intersect,
    vector_angle_full_deg,
)


LOOKLINE_LAYERS = {"建-看线1", "建-看线-平剖面"}
MIN_CANTILEVER_SPAN = 1000.0
COLLINEAR_TOL = 5.0


def beam_number_label(beam):
    return strip_floor_prefix(beam.get("id"))


def assign_cantilever_section(beam):
    span = float(beam.get("span") or 0.0)
    if span <= 1500.0:
        return {"width": 250, "depth": 500, "label": "250x500"}
    if span <= 2100.0:
        return {"width": 250, "depth": 600, "label": "250x600"}
    if span <= 2700.0:
        return {"width": 300, "depth": 650, "label": "300x650"}
    return {"width": 300, "depth": 700, "label": "300x700"}


def line_angle_deg(start, end):
    return vector_angle_full_deg(start, end)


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


def ray_segment_hit(origin, direction_deg, seg_start, seg_end):
    direction_point = [
        float(origin[0]) + math.cos(math.radians(direction_deg)),
        float(origin[1]) + math.sin(math.radians(direction_deg)),
    ]
    x1, y1 = float(origin[0]), float(origin[1])
    x2, y2 = float(direction_point[0]), float(direction_point[1])
    x3, y3 = float(seg_start[0]), float(seg_start[1])
    x4, y4 = float(seg_end[0]), float(seg_end[1])
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) <= 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / den
    if t <= 1e-9 or u < -1e-9 or u > 1.0 + 1e-9:
        return None
    hit = [round(x1 + t * (x2 - x1), 3), round(y1 + t * (y2 - y1), 3)]
    return {
        "point": hit,
        "distance": round(line_length(origin, hit), 3),
    }


def boundary_limit_distance(origin, direction_deg, boundary_polygon):
    if not boundary_polygon or len(boundary_polygon) < 3:
        return None
    best = None
    for idx in range(len(boundary_polygon)):
        start = boundary_polygon[idx]
        end = boundary_polygon[(idx + 1) % len(boundary_polygon)]
        hit = ray_segment_hit(origin, direction_deg, start, end)
        if hit is None:
            continue
        if best is None or hit["distance"] < best["distance"]:
            best = hit
    return None if best is None else best["distance"]


def find_reverse_beam(existing_beams, column_id, direction_deg):
    reverse = (float(direction_deg) + 180.0) % 360.0
    candidates = []
    for beam in existing_beams:
        ids = beam.get("column_ids", [])
        if len(ids) != 2 or column_id not in ids:
            continue
        if ids[0] == column_id:
            angle = vector_angle_full_deg(beam["centerline"][0], beam["centerline"][1])
        else:
            angle = vector_angle_full_deg(beam["centerline"][1], beam["centerline"][0])
        if direction_diff_deg(angle, reverse) <= VALIDATION_ANGLE_TOL:
            candidates.append((direction_diff_deg(angle, reverse), beam))
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1] if candidates else None


def source_beam_outgoing_angle(source_beam, column_id):
    ids = source_beam.get("column_ids", [])
    if len(ids) != 2 or column_id not in ids:
        return None
    if ids[0] == column_id:
        return vector_angle_full_deg(source_beam["centerline"][0], source_beam["centerline"][1])
    return vector_angle_full_deg(source_beam["centerline"][1], source_beam["centerline"][0])


def cantilever_direction_set(column, existing_main_beams):
    directions = list(local_direction_set(column))
    for beam in existing_main_beams:
        ids = beam.get("column_ids", [])
        if len(ids) != 2 or column["id"] not in ids:
            continue
        source_angle = source_beam_outgoing_angle(beam, column["id"])
        if source_angle is None:
            continue
        reverse_direction = (source_angle + 180.0) % 360.0
        if any(direction_diff_deg(existing, reverse_direction) <= COLLINEAR_TOL for existing in directions):
            continue
        directions.append(round(reverse_direction, 3))
    return directions


def beam_intersection_blocked(candidate_line, beams):
    start, end = candidate_line
    for beam in beams:
        other_start, other_end = beam["centerline"]
        if not segments_intersect(start, end, other_start, other_end):
            continue
        intersection = line_intersection(start, end, other_start, other_end)
        if intersection is None:
            continue
        if line_length(start, intersection) <= 1.0:
            continue
        return True
    return False


def midpoint_in_regions(candidate_line, opening_regions):
    midpoint = [
        (float(candidate_line[0][0]) + float(candidate_line[1][0])) / 2.0,
        (float(candidate_line[0][1]) + float(candidate_line[1][1])) / 2.0,
    ]
    for region in opening_regions:
        if point_in_polygon(midpoint, region["polygon"]):
            return True
    return False


def nearest_valid_lookline_hit(origin, direction_deg, look_lines, boundary_polygon, look_line_layers=None):
    boundary_distance = boundary_limit_distance(origin, direction_deg, boundary_polygon)
    if boundary_distance is None:
        return None
    allowed_layers = set(look_line_layers) if look_line_layers is not None else LOOKLINE_LAYERS
    candidates = []
    for line in look_lines:
        if allowed_layers and line.get("layer") not in allowed_layers:
            continue
        hit = ray_segment_hit(origin, direction_deg, line["start"], line["end"])
        if hit is None or hit["distance"] >= boundary_distance:
            continue
        layer_priority = 0 if line.get("layer") == "建-看线-平剖面" else 1
        candidates.append((layer_priority, hit["distance"], hit["point"], line))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0] if candidates else None


def build_cantilever_beams(
    columns,
    existing_main_beams,
    look_lines,
    boundary_polygon,
    opening_regions=None,
    existing_cantilevers=None,
    floor_prefix=None,
    look_line_layers=None,
):
    resolved_floor_prefix = resolve_floor_prefix(floor_prefix=floor_prefix)
    opening_regions = opening_regions or []
    existing_cantilevers = existing_cantilevers or []
    all_blocking_beams = list(existing_main_beams)
    generated = list(existing_cantilevers)
    cantilevers = []
    seen_pairs = set()
    for column in columns:
        directions = cantilever_direction_set(column, existing_main_beams)
        for direction_deg in directions:
            if direction_has_beam(existing_main_beams, column["id"], direction_deg):
                continue
            reverse_beam = find_reverse_beam(existing_main_beams, column["id"], direction_deg)
            if reverse_beam is None:
                continue
            source_angle = source_beam_outgoing_angle(reverse_beam, column["id"])
            if source_angle is None:
                continue
            if direction_diff_deg(direction_deg, (source_angle + 180.0) % 360.0) > COLLINEAR_TOL:
                continue
            hit = nearest_valid_lookline_hit(
                column["center"],
                direction_deg,
                look_lines,
                boundary_polygon,
                look_line_layers=look_line_layers,
            )
            if hit is None:
                continue
            end_point = hit[2]
            candidate_line = [column["center"], end_point]
            span = round(line_length(candidate_line[0], candidate_line[1]), 3)
            if span <= MIN_CANTILEVER_SPAN:
                continue
            key = (column["id"], round(direction_deg, 3), tuple(end_point))
            if key in seen_pairs:
                continue
            if midpoint_in_regions(candidate_line, opening_regions):
                continue
            if beam_intersection_blocked(candidate_line, all_blocking_beams):
                continue
            if beam_intersection_blocked(candidate_line, generated):
                continue
            beam = {
                "id": build_beam_id(resolved_floor_prefix, "CB", len(cantilevers) + 1),
                "beam_type": "cantilever_beam",
                "generation_source": "cantilever_from_main_beam",
                "column_ids": [column["id"]],
                "source_beam_id": reverse_beam["id"],
                "centerline": [
                    [round(float(candidate_line[0][0]), 3), round(float(candidate_line[0][1]), 3)],
                    end_point,
                ],
                "start": [round(float(candidate_line[0][0]), 3), round(float(candidate_line[0][1]), 3)],
                "end": end_point,
                "span": span,
            }
            beam["section"] = assign_cantilever_section(beam)
            cantilevers.append(beam)
            generated.append(beam)
            seen_pairs.add(key)
    return cantilevers
