# -*- coding: utf-8 -*-
import math

from cad_axes_columns import detect_regions_from_lines
from cantilever_layout import line_intersection
from floor_naming import build_beam_id, resolve_floor_prefix, strip_floor_prefix
from main_beam_layout import (
    line_length,
    point_in_polygon,
    point_line_distance,
    projection_ratio,
    segments_intersect,
    vector_angle_full_deg,
)


EDGE_LOOKLINE_LAYERS = {"建-看线1", "建-看线-平剖面"}
EDGE_REGION_LAYERS = {"建-看线1", "建-看线-平剖面", "建-看线-楼板开洞"}
PARALLEL_TOL = 10.0
SUPPORT_TOL = 1.0
MIN_EDGE_BEAM_LENGTH = 50.0
EDGE_BEAM_MIN_WIDTH = 200
GEOMETRY_COLLINEAR_TOL = 1.0e-3
MAIN_OVERLAP_DISTANCE = 1000.0
LONG_BOUNDARY_SEGMENT = 5000.0


def beam_number_label(beam):
    return strip_floor_prefix(beam.get("id"))


def assign_edge_beam_section(span, supported_by_cantilever):
    width = EDGE_BEAM_MIN_WIDTH
    if span <= 3300.0:
        depth = 350
    elif span <= 4200.0:
        depth = 400
    elif span <= 5100.0:
        depth = 450
    elif span <= 6000.0:
        width = 250
        depth = 500
    else:
        width = 250
        depth = 550
    if supported_by_cantilever:
        depth += 50
    return {"width": width, "depth": depth, "label": f"{width}x{depth}"}


def direction_diff_180(a, b):
    diff = abs((float(a) - float(b)) % 180.0)
    return min(diff, 180.0 - diff)


def line_angle_180(start, end):
    return vector_angle_full_deg(start, end) % 180.0


def point_distance(a, b):
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def midpoint(segment):
    return [
        (float(segment["start"][0]) + float(segment["end"][0])) / 2.0,
        (float(segment["start"][1]) + float(segment["end"][1])) / 2.0,
    ]


def rounded_point(point):
    return [round(float(point[0]), 3), round(float(point[1]), 3)]


def point_on_segment(point, segment, tol=SUPPORT_TOL):
    dist = point_line_distance(point, segment["start"], segment["end"])
    if dist > tol:
        return False
    ratio = projection_ratio(point, segment["start"], segment["end"])
    return -1e-6 <= ratio <= 1.0 + 1e-6


def split_segment_by_points(segment, points):
    seg_len = line_length(segment["start"], segment["end"])
    if seg_len <= SUPPORT_TOL:
        return []
    ux = (float(segment["end"][0]) - float(segment["start"][0])) / seg_len
    uy = (float(segment["end"][1]) - float(segment["start"][1])) / seg_len
    params = [0.0, seg_len]
    for point in points:
        t = (float(point[0]) - float(segment["start"][0])) * ux + (float(point[1]) - float(segment["start"][1])) * uy
        if SUPPORT_TOL < t < seg_len - SUPPORT_TOL:
            params.append(round(t, 6))
    params = sorted(set(params))
    pieces = []
    for left, right in zip(params[:-1], params[1:]):
        if right - left <= SUPPORT_TOL:
            continue
        p1 = [float(segment["start"][0]) + ux * left, float(segment["start"][1]) + uy * left]
        p2 = [float(segment["start"][0]) + ux * right, float(segment["start"][1]) + uy * right]
        pieces.append(
            {
                "layer": segment["layer"],
                "start": [round(p1[0], 3), round(p1[1], 3)],
                "end": [round(p2[0], 3), round(p2[1], 3)],
                "start_is_cantilever_split": any(point_distance(p1, pt) <= SUPPORT_TOL for pt in points),
                "end_is_cantilever_split": any(point_distance(p2, pt) <= SUPPORT_TOL for pt in points),
            }
        )
    return pieces


def split_look_lines_by_cantilever_endpoints(look_lines, cantilever_beams):
    segments = []
    for line in look_lines:
        points = []
        base_segment = {"start": line["start"], "end": line["end"]}
        for beam in cantilever_beams:
            endpoint = beam["centerline"][1]
            if point_on_segment(endpoint, base_segment):
                points.append([float(endpoint[0]), float(endpoint[1])])
        if points:
            segments.extend(split_segment_by_points(line, points))
        else:
            segments.append(
                {
                    "layer": line["layer"],
                    "start": [float(line["start"][0]), float(line["start"][1])],
                    "end": [float(line["end"][0]), float(line["end"][1])],
                    "start_is_cantilever_split": False,
                    "end_is_cantilever_split": False,
                }
            )
    return segments


def collect_edge_candidate_lines(look_lines, edge_lookline_layers=None):
    allowed = set(edge_lookline_layers) if edge_lookline_layers is not None else EDGE_LOOKLINE_LAYERS
    return [
        {
            "layer": line["layer"],
            "start": rounded_point(line["start"]),
            "end": rounded_point(line["end"]),
        }
        for line in look_lines
        if (not allowed or line.get("layer") in allowed)
    ]


def canonical_segment_key(segment):
    start = (round(float(segment["start"][0]), 3), round(float(segment["start"][1]), 3))
    end = (round(float(segment["end"][0]), 3), round(float(segment["end"][1]), 3))
    return tuple(sorted((start, end)))


def add_split_point(points, point):
    candidate = rounded_point(point)
    for existing in points:
        if point_distance(existing, candidate) <= SUPPORT_TOL:
            return
    points.append(candidate)


def is_collinear_overlap(segment_a, segment_b):
    if direction_diff_180(
        line_angle_180(segment_a["start"], segment_a["end"]),
        line_angle_180(segment_b["start"], segment_b["end"]),
    ) > GEOMETRY_COLLINEAR_TOL:
        return False
    return (
        point_line_distance(segment_a["start"], segment_b["start"], segment_b["end"]) <= SUPPORT_TOL
        and point_line_distance(segment_a["end"], segment_b["start"], segment_b["end"]) <= SUPPORT_TOL
    )


def overlap_boundary_points(segment_a, segment_b):
    if not is_collinear_overlap(segment_a, segment_b):
        return []
    points = []
    for point in (segment_a["start"], segment_a["end"], segment_b["start"], segment_b["end"]):
        if point_on_segment(point, segment_a) and point_on_segment(point, segment_b):
            add_split_point(points, point)
    return points


def collect_segment_split_points(segments):
    split_points = {idx: [rounded_point(segment["start"]), rounded_point(segment["end"])] for idx, segment in enumerate(segments)}
    for idx in range(len(segments)):
        for other_idx in range(idx + 1, len(segments)):
            first = segments[idx]
            second = segments[other_idx]
            for point in (first["start"], first["end"]):
                if point_on_segment(point, second):
                    add_split_point(split_points[other_idx], point)
            for point in (second["start"], second["end"]):
                if point_on_segment(point, first):
                    add_split_point(split_points[idx], point)
            for point in overlap_boundary_points(first, second):
                add_split_point(split_points[idx], point)
                add_split_point(split_points[other_idx], point)
    return split_points


def split_lines_by_points(segments, split_points):
    pieces = []
    for idx, segment in enumerate(segments):
        segment_points = split_points.get(idx, [segment["start"], segment["end"]])
        pieces.extend(split_segment_by_points(segment, segment_points))
    return pieces


def dedupe_collinear_segments(segments):
    deduped = []
    seen = set()
    for segment in segments:
        if line_length(segment["start"], segment["end"]) <= SUPPORT_TOL:
            continue
        key = canonical_segment_key(segment)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(
            {
                "layer": segment["layer"],
                "start": rounded_point(segment["start"]),
                "end": rounded_point(segment["end"]),
                "start_is_cantilever_split": segment.get("start_is_cantilever_split", False),
                "end_is_cantilever_split": segment.get("end_is_cantilever_split", False),
            }
        )
    return deduped


def endpoint_key(point):
    return (
        round(float(point[0]) / SUPPORT_TOL),
        round(float(point[1]) / SUPPORT_TOL),
    )


def shared_endpoint(segment_a, segment_b):
    for point_a in (segment_a["start"], segment_a["end"]):
        for point_b in (segment_b["start"], segment_b["end"]):
            if point_distance(point_a, point_b) <= SUPPORT_TOL:
                return rounded_point(point_a)
    return None


def is_segment_endpoint_split(segment, point):
    if point_distance(segment["start"], point) <= SUPPORT_TOL:
        return segment.get("start_is_cantilever_split", False)
    if point_distance(segment["end"], point) <= SUPPORT_TOL:
        return segment.get("end_is_cantilever_split", False)
    return False


def merge_two_segments(segment_a, segment_b, shared_point):
    points = [segment_a["start"], segment_a["end"], segment_b["start"], segment_b["end"]]
    endpoints = []
    for point in points:
        if point_distance(point, shared_point) <= SUPPORT_TOL:
            continue
        endpoints.append(point)
    if len(endpoints) != 2:
        return None
    start, end = endpoints
    if line_length(start, end) <= SUPPORT_TOL:
        return None
    return {
        "layer": segment_a["layer"],
        "start": rounded_point(start),
        "end": rounded_point(end),
        "start_is_cantilever_split": False,
        "end_is_cantilever_split": False,
    }


def merge_collinear_connected_segments(segments):
    merged = [dict(segment) for segment in segments]
    changed = True
    while changed:
        changed = False
        endpoint_counts = {}
        for segment in merged:
            for point in (segment["start"], segment["end"]):
                key = endpoint_key(point)
                endpoint_counts[key] = endpoint_counts.get(key, 0) + 1
        next_segments = []
        used = set()
        for idx, segment in enumerate(merged):
            if idx in used:
                continue
            candidate = segment
            merged_this_round = False
            for other_idx in range(idx + 1, len(merged)):
                if other_idx in used:
                    continue
                other = merged[other_idx]
                if candidate["layer"] != other["layer"]:
                    continue
                if direction_diff_180(
                    line_angle_180(candidate["start"], candidate["end"]),
                    line_angle_180(other["start"], other["end"]),
                ) > GEOMETRY_COLLINEAR_TOL:
                    continue
                shared = shared_endpoint(candidate, other)
                if shared is None:
                    continue
                if endpoint_counts.get(endpoint_key(shared), 0) != 2:
                    continue
                if is_segment_endpoint_split(candidate, shared) or is_segment_endpoint_split(other, shared):
                    continue
                combined = merge_two_segments(candidate, other, shared)
                if combined is None:
                    continue
                candidate = combined
                used.add(other_idx)
                changed = True
                merged_this_round = True
            used.add(idx)
            next_segments.append(candidate)
        merged = dedupe_collinear_segments(next_segments) if changed else next_segments
    return merged


def point_touches_any_cantilever(point, cantilever_beams):
    for beam in cantilever_beams:
        beam_segment = {"start": beam["centerline"][0], "end": beam["centerline"][1]}
        if point_on_segment(point, beam_segment):
            return True
    return False


def filter_segments_by_cantilever_components(segments, cantilever_beams):
    if not segments:
        return []
    if not cantilever_beams:
        return [dict(segment) for segment in segments]
    if not any(point_touches_any_cantilever(point, cantilever_beams) for segment in segments for point in (segment["start"], segment["end"])):
        return []
    endpoint_to_segments = {}
    for idx, segment in enumerate(segments):
        for point in (segment["start"], segment["end"]):
            key = endpoint_key(point)
            endpoint_to_segments.setdefault(key, set()).add(idx)

    visited = set()
    kept = []
    for idx in range(len(segments)):
        if idx in visited:
            continue
        stack = [idx]
        component = []
        touch_points = set()
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            component.append(current)
            segment = segments[current]
            for point in (segment["start"], segment["end"]):
                if point_touches_any_cantilever(point, cantilever_beams):
                    touch_points.add(endpoint_key(point))
                for nxt in endpoint_to_segments.get(endpoint_key(point), set()):
                    if nxt not in visited:
                        stack.append(nxt)
        if len(touch_points) < 2:
            continue
        component_segments = [segments[i] for i in component]
        kept.extend(prune_component_branches(component_segments, touch_points))
    return kept


def select_long_boundary_segments(segments, regions):
    kept = []
    for segment in segments:
        if line_length(segment["start"], segment["end"]) < LONG_BOUNDARY_SEGMENT:
            continue
        if any(segment_on_region_boundary(segment, region) for region in regions):
            kept.append(dict(segment))
    return kept


def prune_component_branches(segments, protected_points):
    active = [dict(segment) for segment in segments]
    changed = True
    while changed:
        changed = False
        degree = {}
        for segment in active:
            for point in (segment["start"], segment["end"]):
                key = endpoint_key(point)
                degree[key] = degree.get(key, 0) + 1
        next_active = []
        for segment in active:
            start_key = endpoint_key(segment["start"])
            end_key = endpoint_key(segment["end"])
            remove = False
            if degree.get(start_key, 0) == 1 and start_key not in protected_points:
                remove = True
            if degree.get(end_key, 0) == 1 and end_key not in protected_points:
                remove = True
            if remove:
                changed = True
                continue
            next_active.append(segment)
        active = next_active
    return active


def in_regions(segment, regions):
    if not regions:
        return False
    samples = [segment["start"], midpoint(segment), segment["end"]]
    for region in regions:
        polygon = region.get("polygon", region)
        if any(point_in_polygon(point, polygon) for point in samples):
            return True
    return False


def point_on_polygon_boundary(point, polygon, tol=SUPPORT_TOL):
    for idx in range(len(polygon)):
        edge = {"start": polygon[idx], "end": polygon[(idx + 1) % len(polygon)]}
        if point_on_segment(point, edge, tol=tol):
            return True
    return False


def segment_on_region_boundary(segment, region):
    polygon = region.get("polygon", region)
    return point_on_polygon_boundary(segment["start"], polygon) and point_on_polygon_boundary(segment["end"], polygon)


def region_contains_point_strict(region, point):
    polygon = region.get("polygon", region)
    if point_on_polygon_boundary(point, polygon):
        return False
    return point_in_polygon(point, polygon)

def segment_in_innermost_region_interior(segment, regions):
    if not regions:
        return False
    if any(segment_on_region_boundary(segment, region) for region in regions):
        return False
    sample = midpoint(segment)
    return any(region_contains_point_strict(region, sample) for region in regions)


def filter_edge_segments_by_regions(segments, boundary_polygon, stair_regions, opening_regions):
    kept = []
    for segment in segments:
        if line_length(segment["start"], segment["end"]) <= SUPPORT_TOL:
            continue
        if in_regions(segment, stair_regions):
            continue
        if in_regions(segment, opening_regions):
            continue
        if boundary_polygon:
            samples = [segment["start"], midpoint(segment), segment["end"]]
            if not all(point_in_polygon(point, boundary_polygon) for point in samples):
                continue
        kept.append(dict(segment))
    return kept


def segment_point_at(segment, parameter):
    seg_len = line_length(segment["start"], segment["end"])
    if seg_len <= SUPPORT_TOL:
        return rounded_point(segment["start"])
    ratio = float(parameter) / seg_len
    x = float(segment["start"][0]) + (float(segment["end"][0]) - float(segment["start"][0])) * ratio
    y = float(segment["start"][1]) + (float(segment["end"][1]) - float(segment["start"][1])) * ratio
    return [round(x, 3), round(y, 3)]


def overlapping_interval_with_main_beam(segment, beam):
    seg_angle = line_angle_180(segment["start"], segment["end"])
    beam_start, beam_end = beam["centerline"]
    beam_angle = line_angle_180(beam_start, beam_end)
    if direction_diff_180(seg_angle, beam_angle) > PARALLEL_TOL:
        return None
    seg_len = line_length(segment["start"], segment["end"])
    if seg_len <= SUPPORT_TOL:
        return None
    t1 = projection_ratio(beam_start, segment["start"], segment["end"]) * seg_len
    t2 = projection_ratio(beam_end, segment["start"], segment["end"]) * seg_len
    left = max(0.0, min(t1, t2))
    right = min(seg_len, max(t1, t2))
    if right - left <= SUPPORT_TOL:
        return None
    mid = segment_point_at(segment, (left + right) / 2.0)
    if point_line_distance(mid, beam_start, beam_end) > MAIN_OVERLAP_DISTANCE:
        return None
    return (round(left, 6), round(right, 6))


def subtract_intervals_from_segment(segment, intervals):
    seg_len = line_length(segment["start"], segment["end"])
    if seg_len <= SUPPORT_TOL:
        return []
    if not intervals:
        return [dict(segment)]
    markers = [0.0, seg_len]
    clamped = []
    for left, right in intervals:
        left = max(0.0, float(left))
        right = min(seg_len, float(right))
        if right - left <= SUPPORT_TOL:
            continue
        clamped.append((left, right))
        markers.extend([round(left, 6), round(right, 6)])
    if not clamped:
        return [dict(segment)]
    markers = sorted(set(markers))
    kept = []
    for left, right in zip(markers[:-1], markers[1:]):
        if right - left <= SUPPORT_TOL:
            continue
        mid = (left + right) / 2.0
        if any(start - SUPPORT_TOL < mid < end + SUPPORT_TOL for start, end in clamped):
            continue
        kept.append(
            {
                "layer": segment["layer"],
                "start": segment_point_at(segment, left),
                "end": segment_point_at(segment, right),
                "start_is_cantilever_split": segment.get("start_is_cantilever_split", False),
                "end_is_cantilever_split": segment.get("end_is_cantilever_split", False),
            }
        )
    return kept


def subtract_main_beam_overlap_segments(segments, main_beams):
    kept = []
    for segment in segments:
        intervals = []
        for beam in main_beams:
            interval = overlapping_interval_with_main_beam(segment, beam)
            if interval is not None:
                intervals.append(interval)
        kept.extend(subtract_intervals_from_segment(segment, intervals))
    return kept


def point_matches_segment_endpoint(point, segment):
    return point_distance(point, segment["start"]) <= SUPPORT_TOL or point_distance(point, segment["end"]) <= SUPPORT_TOL


def is_mutual_endpoint_contact(point, segment, beam_segment):
    return point_matches_segment_endpoint(point, segment) and point_matches_segment_endpoint(point, beam_segment)


def has_disallowed_intersection_with_beams(segment, beams):
    for beam in beams:
        beam_segment = {"start": beam["centerline"][0], "end": beam["centerline"][1]}
        if not segments_intersect(segment["start"], segment["end"], beam_segment["start"], beam_segment["end"]):
            continue
        hit = line_intersection(segment["start"], segment["end"], beam_segment["start"], beam_segment["end"])
        if hit is not None:
            if is_mutual_endpoint_contact(hit, segment, beam_segment):
                continue
            return True
        common_endpoints = []
        for point in (segment["start"], segment["end"]):
            if point_matches_segment_endpoint(point, beam_segment):
                common_endpoints.append(point)
        if len(common_endpoints) != 1:
            return True
        shared = common_endpoints[0]
        segment_other = segment["end"] if point_distance(segment["start"], shared) <= SUPPORT_TOL else segment["start"]
        beam_other = beam_segment["end"] if point_distance(beam_segment["start"], shared) <= SUPPORT_TOL else beam_segment["start"]
        if point_on_segment(segment_other, beam_segment) or point_on_segment(beam_other, segment):
            return True
    return False


def build_edge_beams(
    look_lines,
    boundary_polygon,
    main_beams,
    cantilever_beams,
    existing_edge_beams=None,
    stair_regions=None,
    opening_regions=None,
    floor_prefix=None,
    edge_lookline_layers=None,
    edge_region_layers=None,
):
    resolved_floor_prefix = resolve_floor_prefix(floor_prefix=floor_prefix)
    existing_edge_beams = existing_edge_beams or []
    stair_regions = stair_regions or []
    opening_regions = opening_regions or []

    active_region_layers = set(edge_region_layers) if edge_region_layers is not None else EDGE_REGION_LAYERS
    candidate_lines = collect_edge_candidate_lines(look_lines, edge_lookline_layers=edge_lookline_layers)
    region_lines = [line for line in look_lines if (not active_region_layers or line.get("layer") in active_region_layers)]
    lookline_regions = detect_regions_from_lines(region_lines, target_layers=active_region_layers or None)
    all_regions = list(lookline_regions) + list(opening_regions)
    split_points = collect_segment_split_points(candidate_lines)
    split_segments = split_lines_by_points(candidate_lines, split_points)
    unique_segments = dedupe_collinear_segments(split_segments)
    no_main_overlap_segments = subtract_main_beam_overlap_segments(unique_segments, main_beams)
    cantilever_split_segments = split_look_lines_by_cantilever_endpoints(no_main_overlap_segments, cantilever_beams)
    engineering_segments = merge_collinear_connected_segments(dedupe_collinear_segments(cantilever_split_segments))
    cantilever_controlled_segments = filter_segments_by_cantilever_components(engineering_segments, cantilever_beams)
    long_boundary_segments = select_long_boundary_segments(engineering_segments, all_regions)
    candidate_output_segments = dedupe_collinear_segments(cantilever_controlled_segments + long_boundary_segments)
    filtered_segments = filter_edge_segments_by_regions(
        candidate_output_segments,
        boundary_polygon=boundary_polygon,
        stair_regions=stair_regions,
        opening_regions=opening_regions,
    )
    created = []
    existing_beams = list(main_beams) + list(cantilever_beams) + list(existing_edge_beams)
    for segment in filtered_segments:
        span = line_length(segment["start"], segment["end"])
        if span < MIN_EDGE_BEAM_LENGTH:
            continue
        if segment_in_innermost_region_interior(segment, all_regions):
            continue
        if has_disallowed_intersection_with_beams(segment, existing_beams):
            continue
        beam = {
            "id": "",
            "beam_type": "edge_beam",
            "generation_source": "lookline_edge_beam_geometry",
            "layer": segment["layer"],
            "start": rounded_point(segment["start"]),
            "end": rounded_point(segment["end"]),
            "centerline": [rounded_point(segment["start"]), rounded_point(segment["end"])],
            "span": round(span, 3),
            "support_relation": {
                "endpoint_support_count": 0,
                "middle_support_count": 0,
            },
            "section": assign_edge_beam_section(span, False),
        }
        created.append(beam)
    created.sort(
        key=lambda beam: (
            -beam["span"],
            round(beam["centerline"][0][0], 3),
            round(beam["centerline"][0][1], 3),
            round(beam["centerline"][1][0], 3),
            round(beam["centerline"][1][1], 3),
        )
    )
    for idx, beam in enumerate(created, start=1):
        beam["id"] = build_beam_id(resolved_floor_prefix, "EB", idx)
    return created
