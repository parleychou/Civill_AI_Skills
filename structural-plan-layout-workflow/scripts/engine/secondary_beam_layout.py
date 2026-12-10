# -*- coding: utf-8 -*-
import math

from floor_naming import build_beam_id, resolve_floor_prefix, strip_floor_prefix
from slab_topology import build_slabs_from_beams


MIN_SECONDARY_BEAM_LENGTH = 2000.0
MIN_WALL_CENTERLINE_LENGTH = 1000.0
ALIGN_TOL = 1e-6
SUPPORT_ALIGN_TOL = 1.0
WALL_THICKNESS_PRIORITY_BUCKET = 5.0
SHORT_SPAN_DIRECTION_DOT_TOL = 0.99


def assign_secondary_beam_section(beam):
    span = float(beam.get("span") or 0.0)
    if span <= 4200.0:
        return {"width": 200, "depth": 350, "label": "200x350"}
    if span <= 5400.0:
        return {"width": 200, "depth": 400, "label": "200x400"}
    if span <= 6600.0:
        return {"width": 250, "depth": 450, "label": "250x450"}
    if span <= 7800.0:
        return {"width": 250, "depth": 500, "label": "250x500"}
    if span <= 9000.0:
        return {"width": 250, "depth": 600, "label": "250x600"}
    return {"width": 300, "depth": 650, "label": "300x650"}


def beam_number_label(beam):
    return strip_floor_prefix(beam.get("id"))


def _line_length(start, end):
    return math.hypot(float(end[0]) - float(start[0]), float(end[1]) - float(start[1]))


def _normalize_direction(start, end):
    dx = float(end[0]) - float(start[0])
    dy = float(end[1]) - float(start[1])
    length = math.hypot(dx, dy)
    if length <= ALIGN_TOL:
        return [0.0, 0.0]
    dx /= length
    dy /= length
    if dx < -ALIGN_TOL or (abs(dx) <= ALIGN_TOL and dy < -ALIGN_TOL):
        dx *= -1.0
        dy *= -1.0
    return [round(dx, 6), round(dy, 6)]


def _normalize_vector(vector):
    dx = float(vector[0])
    dy = float(vector[1])
    length = math.hypot(dx, dy)
    if length <= ALIGN_TOL:
        return [0.0, 0.0]
    return [dx / length, dy / length]


def _same_direction(a, b):
    first = _normalize_vector(a)
    second = _normalize_vector(b)
    return abs(_dot(first, second)) >= 0.995


def _same_short_span_direction(a, b):
    first = _normalize_vector(a)
    second = _normalize_vector(b)
    return abs(_dot(first, second)) >= SHORT_SPAN_DIRECTION_DOT_TOL


def _slab_bounds(slab):
    xs = [float(point[0]) for point in slab["polygon"]]
    ys = [float(point[1]) for point in slab["polygon"]]
    return min(xs), max(xs), min(ys), max(ys)


def _dot(a, b):
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1])


def _subtract(a, b):
    return [float(a[0]) - float(b[0]), float(a[1]) - float(b[1])]


def _cross(a, b):
    return float(a[0]) * float(b[1]) - float(a[1]) * float(b[0])


def _line_polygon_intersections(point, direction, polygon):
    hits = []
    count = len(polygon)
    for idx in range(count):
        seg_start = [float(value) for value in polygon[idx]]
        seg_end = [float(value) for value in polygon[(idx + 1) % count]]
        edge = _subtract(seg_end, seg_start)
        denom = _cross(direction, edge)
        offset = _subtract(seg_start, point)
        if abs(denom) <= ALIGN_TOL:
            continue
        t = _cross(offset, edge) / denom
        u = _cross(offset, direction) / denom
        if -ALIGN_TOL <= u <= 1.0 + ALIGN_TOL:
            hit = [point[0] + t * direction[0], point[1] + t * direction[1]]
            hits.append((round(t, 6), [round(hit[0], 3), round(hit[1], 3)]))
    unique = {}
    for t, hit in hits:
        unique[(round(hit[0], 3), round(hit[1], 3))] = (t, hit)
    ordered = sorted(unique.values(), key=lambda item: item[0])
    return ordered


def _axis_interval(start, end, direction):
    first = _dot(start, direction)
    second = _dot(end, direction)
    return (min(first, second), max(first, second))


def _point_from_axis_value(reference_point, direction, axis_value):
    base_value = _dot(reference_point, direction)
    offset = axis_value - base_value
    return [
        round(float(reference_point[0]) + direction[0] * offset, 3),
        round(float(reference_point[1]) + direction[1] * offset, 3),
    ]


def _interval_overlap(interval_a, interval_b):
    return min(float(interval_a[1]), float(interval_b[1])) - max(float(interval_a[0]), float(interval_b[0]))


def _point_on_segment(point, start, end):
    vec_a = _subtract(point, start)
    vec_b = _subtract(end, start)
    if abs(_cross(vec_a, vec_b)) > 1e-3:
        return False
    proj = _dot(vec_a, vec_b)
    if proj < -1e-3:
        return False
    if proj - _dot(vec_b, vec_b) > 1e-3:
        return False
    return True


def _segment_intersection(start_a, end_a, start_b, end_b):
    point = start_a
    direction = _subtract(end_a, start_a)
    seg_start = start_b
    edge = _subtract(end_b, start_b)
    denom = _cross(direction, edge)
    offset = _subtract(seg_start, point)
    if abs(denom) <= ALIGN_TOL:
        hits = []
        for candidate in (start_a, end_a, start_b, end_b):
            if _point_on_segment(candidate, start_a, end_a) and _point_on_segment(candidate, start_b, end_b):
                hits.append([round(float(candidate[0]), 6), round(float(candidate[1]), 6)])
        unique = []
        seen = set()
        for hit in hits:
            key = (hit[0], hit[1])
            if key in seen:
                continue
            seen.add(key)
            unique.append(hit)
        return unique
    t = _cross(offset, edge) / denom
    u = _cross(offset, direction) / denom
    if -ALIGN_TOL <= t <= 1.0 + ALIGN_TOL and -ALIGN_TOL <= u <= 1.0 + ALIGN_TOL:
        return [[round(point[0] + t * direction[0], 6), round(point[1] + t * direction[1], 6)]]
    return []


def _point_in_polygon(point, polygon):
    x = float(point[0])
    y = float(point[1])
    inside = False
    count = len(polygon)
    for idx in range(count):
        start = polygon[idx]
        end = polygon[(idx + 1) % count]
        if _point_on_segment(point, start, end):
            return True
        x1 = float(start[0])
        y1 = float(start[1])
        x2 = float(end[0])
        y2 = float(end[1])
        intersects = ((y1 > y) != (y2 > y)) and (
            x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1
        )
        if intersects:
            inside = not inside
    return inside


def _segment_inside_polygon(start, end, polygon):
    samples = [0.0, 0.25, 0.5, 0.75, 1.0]
    for ratio in samples:
        point = [
            float(start[0]) + (float(end[0]) - float(start[0])) * ratio,
            float(start[1]) + (float(end[1]) - float(start[1])) * ratio,
        ]
        if not _point_in_polygon(point, polygon):
            return False
    return True


def _segment_allowed_subsegments(start, end, slab_polygon, forbidden_regions):
    if not forbidden_regions:
        return [([round(float(start[0]), 3), round(float(start[1]), 3)], [round(float(end[0]), 3), round(float(end[1]), 3)])]
    parameters = [0.0, 1.0]
    direction = _subtract(end, start)
    denominator = _dot(direction, direction)
    if denominator <= ALIGN_TOL:
        return []
    for region in forbidden_regions or []:
        polygon = region.get("polygon") or []
        if len(polygon) < 3:
            continue
        for idx in range(len(polygon)):
            edge_start = polygon[idx]
            edge_end = polygon[(idx + 1) % len(polygon)]
            for hit in _segment_intersection(start, end, edge_start, edge_end):
                t = _dot(_subtract(hit, start), direction) / denominator
                if -ALIGN_TOL <= t <= 1.0 + ALIGN_TOL:
                    parameters.append(min(1.0, max(0.0, t)))
    ordered = sorted(set(round(value, 6) for value in parameters))
    segments = []
    for first, second in zip(ordered, ordered[1:]):
        if second - first <= ALIGN_TOL:
            continue
        midpoint_t = (first + second) / 2.0
        midpoint = [
            float(start[0]) + direction[0] * midpoint_t,
            float(start[1]) + direction[1] * midpoint_t,
        ]
        if not _point_in_polygon(midpoint, slab_polygon):
            continue
        blocked = False
        for region in forbidden_regions or []:
            polygon = region.get("polygon") or []
            if len(polygon) >= 3 and _point_in_polygon(midpoint, polygon):
                blocked = True
                break
        if blocked:
            continue
        seg_start = [round(float(start[0]) + direction[0] * first, 3), round(float(start[1]) + direction[1] * first, 3)]
        seg_end = [round(float(start[0]) + direction[0] * second, 3), round(float(start[1]) + direction[1] * second, 3)]
        if _line_length(seg_start, seg_end) <= ALIGN_TOL:
            continue
        segments.append((seg_start, seg_end))
    return segments


def _clip_line_through_slab(point, direction, slab):
    intersections = _line_polygon_intersections(point, direction, slab["polygon"])
    if len(intersections) < 2:
        return None
    start = intersections[0][1]
    end = intersections[-1][1]
    if _line_length(start, end) <= ALIGN_TOL:
        return None
    return start, end


def _clip_segment_to_slab_allowance(start, end, slab, stair_regions):
    allowed = _segment_allowed_subsegments(start, end, slab["polygon"], stair_regions)
    if not allowed:
        return []
    return allowed


def _forbidden_regions(stair_regions=None, opening_regions=None):
    regions = []
    if stair_regions:
        regions.extend(stair_regions)
    if opening_regions:
        regions.extend(opening_regions)
    return regions


def _support_parameters_for_segment(start, end, direction, beams):
    axis_values = []
    for beam in beams or []:
        if "start" not in beam or "end" not in beam:
            continue
        intersections = _segment_intersection(start, end, beam["start"], beam["end"])
        for hit in intersections:
            axis_values.append(_dot(hit, direction))
    return sorted(set(round(value, 6) for value in axis_values))


def _select_supported_segment(overlap_start, overlap_end, direction, support_values):
    overlap_interval = _axis_interval(overlap_start, overlap_end, direction)
    left_candidates = [value for value in support_values if value <= overlap_interval[0] + SUPPORT_ALIGN_TOL]
    right_candidates = [value for value in support_values if value >= overlap_interval[1] - SUPPORT_ALIGN_TOL]
    if not left_candidates or not right_candidates:
        return None
    left_value = max(left_candidates)
    right_value = min(right_candidates)
    if right_value - left_value <= ALIGN_TOL:
        return None
    start = _point_from_axis_value(overlap_start, direction, left_value)
    end = _point_from_axis_value(overlap_end, direction, right_value)
    return start, end


def _build_wall_beam_for_slab(
    slab,
    wall,
    existing_beams=None,
    stair_regions=None,
    opening_regions=None,
    target_direction=None,
):
    if _line_length(wall["start"], wall["end"]) < MIN_WALL_CENTERLINE_LENGTH:
        return None
    direction = _normalize_direction(wall["start"], wall["end"])
    target = target_direction or slab["short_span_direction"]
    if not _same_short_span_direction(direction, target):
        return None
    point = [
        (float(wall["start"][0]) + float(wall["end"][0])) / 2.0,
        (float(wall["start"][1]) + float(wall["end"][1])) / 2.0,
    ]
    clipped = _clip_line_through_slab(point, direction, slab)
    if clipped is None:
        return None
    wall_interval = _axis_interval(wall["start"], wall["end"], direction)
    slab_interval = _axis_interval(clipped[0], clipped[1], direction)
    overlap_start_value = max(wall_interval[0], slab_interval[0])
    overlap_end_value = min(wall_interval[1], slab_interval[1])
    if overlap_end_value - overlap_start_value <= ALIGN_TOL:
        return None
    overlap_start = _point_from_axis_value(point, direction, overlap_start_value)
    overlap_end = _point_from_axis_value(point, direction, overlap_end_value)
    support_values = _support_parameters_for_segment(clipped[0], clipped[1], direction, existing_beams)
    supported = _select_supported_segment(overlap_start, overlap_end, direction, support_values)
    if supported is None:
        return None
    allowed_segments = _clip_segment_to_slab_allowance(
        supported[0],
        supported[1],
        slab,
        _forbidden_regions(stair_regions, opening_regions),
    )
    best = None
    overlap_interval = _axis_interval(overlap_start, overlap_end, direction)
    for start, end in allowed_segments:
        segment_interval = _axis_interval(start, end, direction)
        if (
            segment_interval[0] - SUPPORT_ALIGN_TOL > overlap_interval[0]
            or segment_interval[1] + SUPPORT_ALIGN_TOL < overlap_interval[1]
        ):
            continue
        overlap = _interval_overlap(wall_interval, segment_interval)
        if overlap <= ALIGN_TOL:
            continue
        span = _line_length(start, end)
        if span < MIN_SECONDARY_BEAM_LENGTH:
            continue
        candidate = (span, overlap, start, end)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    if best is None:
        return None
    span, overlap, start, end = best
    beam = {
        "beam_type": "secondary_beam",
        "generation_source": "wall_centerline",
        "start": start,
        "end": end,
        "centerline": [start, end],
        "span": round(span, 3),
        "wall_thickness": round(float(wall.get("thickness") or 0.0), 3),
        "overlap_length": round(overlap, 3),
    }
    beam["section"] = assign_secondary_beam_section(beam)
    return beam


def _parallel_offset(start, end, point):
    direction = _normalize_direction(start, end)
    normal = [-direction[1], direction[0]]
    return abs(_dot(point, normal) - _dot(start, normal))


def _candidate_too_close_to_existing_beam(candidate, beams, min_distance=1000.0):
    candidate_direction = _normalize_direction(candidate["start"], candidate["end"])
    candidate_axis = _axis_interval(candidate["start"], candidate["end"], candidate_direction)
    candidate_midpoint = [
        (float(candidate["start"][0]) + float(candidate["end"][0])) / 2.0,
        (float(candidate["start"][1]) + float(candidate["end"][1])) / 2.0,
    ]
    for beam in beams or []:
        if "start" not in beam or "end" not in beam:
            continue
        if beam.get("beam_type") == "secondary_beam":
            continue
        beam_direction = _normalize_direction(beam["start"], beam["end"])
        if not _same_direction(candidate_direction, beam_direction):
            continue
        beam_axis = _axis_interval(beam["start"], beam["end"], candidate_direction)
        if _interval_overlap(candidate_axis, beam_axis) <= ALIGN_TOL:
            continue
        if _parallel_offset(beam["start"], beam["end"], candidate_midpoint) < min_distance - ALIGN_TOL:
            return True
    return False


DEFAULT_SLAB_BEAM_CONFIG = {
    "mode": "cross",
    "direction": "short_span",
    "trigger_span_mm": 6000.0,
    "target_slab_span_mm": 4000.0,
    "min_beam_length_mm": MIN_SECONDARY_BEAM_LENGTH,
    "min_beam_spacing_mm": 1000.0,
    "aspect_ratio_one_way": 1.5,
    "count": None,
    "double_count": 2,
    "grid_counts": [2, 2],
    "apply_to_roof": True,
}

SLAB_BEAM_MODE_ALIASES = {
    "cross": "cross",
    "十字梁": "cross",
    "one_way": "one_way",
    "single": "one_way",
    "one_way_single": "one_way",
    "单向次梁": "one_way",
    "单次梁": "one_way",
    "单向单次梁": "one_way",
    "double": "double",
    "one_way_double": "double",
    "双梁": "double",
    "双次梁": "double",
    "单向双次梁": "double",
    "one_way_multi": "one_way_multi",
    "multi": "one_way_multi",
    "单向多次梁": "one_way_multi",
    "单向等分次梁": "one_way_multi",
    "grid": "grid",
    "waffle": "grid",
    "two_way_grid": "grid",
    "井字梁": "grid",
    "auto": "auto",
    "自适应": "auto",
    "智能布置": "auto",
    "none": "none",
    "off": "none",
    "无": "none",
}

SLAB_BEAM_DIRECTION_ALIASES = {
    "short_span": "short_span",
    "short": "short_span",
    "短跨": "short_span",
    "long_span": "long_span",
    "long": "long_span",
    "长跨": "long_span",
    "x": "x",
    "horizontal": "x",
    "水平": "x",
    "y": "y",
    "vertical": "y",
    "竖直": "y",
}


def normalize_slab_beam_config(config=None):
    if config is None:
        return None
    merged = dict(DEFAULT_SLAB_BEAM_CONFIG)
    if isinstance(config, str):
        merged["mode"] = config
    elif isinstance(config, dict):
        merged.update({k: v for k, v in config.items() if v is not None})
    raw_mode = str(merged.get("mode", "cross")).strip().lower()
    merged["mode"] = SLAB_BEAM_MODE_ALIASES.get(raw_mode, SLAB_BEAM_MODE_ALIASES.get(str(merged.get("mode", "")).strip(), "cross"))
    raw_dir = str(merged.get("direction", "short_span")).strip().lower()
    merged["direction"] = SLAB_BEAM_DIRECTION_ALIASES.get(raw_dir, SLAB_BEAM_DIRECTION_ALIASES.get(str(merged.get("direction", "")).strip(), "short_span"))
    merged["trigger_span_mm"] = float(merged.get("trigger_span_mm", 6000.0))
    merged["target_slab_span_mm"] = float(merged.get("target_slab_span_mm", 4000.0))
    merged["min_beam_length_mm"] = float(merged.get("min_beam_length_mm", MIN_SECONDARY_BEAM_LENGTH))
    merged["min_beam_spacing_mm"] = float(merged.get("min_beam_spacing_mm", 1000.0))
    merged["aspect_ratio_one_way"] = float(merged.get("aspect_ratio_one_way", 1.5))
    merged["double_count"] = max(2, int(merged.get("double_count", 2)))
    if merged.get("count") is not None:
        merged["count"] = max(1, int(merged["count"]))
    raw_grid = merged.get("grid_counts") or [2, 2]
    if isinstance(raw_grid, str):
        parts = [int(p.strip()) for p in raw_grid.lower().replace("x", ",").split(",") if p.strip()]
        raw_grid = parts if len(parts) >= 2 else [parts[0], parts[0]] if parts else [2, 2]
    merged["grid_counts"] = [max(1, int(raw_grid[0])), max(1, int(raw_grid[1]))]
    merged["apply_to_roof"] = bool(merged.get("apply_to_roof", True))
    return merged


def _resolve_slab_beam_axes(slab, direction_pref="short_span"):
    short_dir = _normalize_vector(slab["short_span_direction"])
    long_dir = _normalize_vector(slab["long_span_direction"])
    if direction_pref == "long_span":
        return long_dir, short_dir
    if direction_pref == "x":
        if abs(short_dir[0]) >= abs(long_dir[0]):
            return short_dir, long_dir
        return long_dir, short_dir
    if direction_pref == "y":
        if abs(short_dir[1]) >= abs(long_dir[1]):
            return short_dir, long_dir
        return long_dir, short_dir
    return short_dir, long_dir


def _build_parallel_slab_beams(
    slab,
    beam_dir,
    divide_dir,
    count,
    generation_source,
    existing_beams=None,
    stair_regions=None,
    opening_regions=None,
    min_beam_length=MIN_SECONDARY_BEAM_LENGTH,
    min_beam_spacing=1000.0,
):
    if count <= 0:
        return []
    beam_dir = _normalize_vector(beam_dir)
    divide_dir = _normalize_vector(divide_dir)
    proj_beam = [_dot(pt, beam_dir) for pt in slab["polygon"]]
    proj_div = [_dot(pt, divide_dir) for pt in slab["polygon"]]
    beam_mid = (min(proj_beam) + max(proj_beam)) / 2.0
    div_min, div_max = min(proj_div), max(proj_div)
    div_span = div_max - div_min
    if div_span <= min_beam_spacing:
        return []

    beams = []
    for idx in range(1, count + 1):
        ratio = float(idx) / float(count + 1)
        div_val = div_min + div_span * ratio
        anchor = [
            beam_dir[0] * beam_mid + divide_dir[0] * div_val,
            beam_dir[1] * beam_mid + divide_dir[1] * div_val,
        ]
        clipped = _clip_line_through_slab(anchor, beam_dir, slab)
        if clipped is None:
            continue
        allowed_segments = _clip_segment_to_slab_allowance(
            clipped[0],
            clipped[1],
            slab,
            _forbidden_regions(stair_regions, opening_regions),
        )
        if not allowed_segments:
            continue
        start, end = max(allowed_segments, key=lambda item: _line_length(item[0], item[1]))
        span = round(_line_length(start, end), 3)
        if span < min_beam_length:
            continue
        candidate = {
            "beam_type": "secondary_beam",
            "generation_source": generation_source,
            "start": start,
            "end": end,
            "centerline": [start, end],
            "span": span,
        }
        if existing_beams and _candidate_too_close_to_existing_beam(candidate, existing_beams, min_distance=min_beam_spacing):
            continue
        if existing_beams and _beam_covers_candidate(candidate, existing_beams):
            continue
        candidate["section"] = assign_secondary_beam_section(candidate)
        beams.append(candidate)
    return beams


def _build_slab_pattern_beams(
    slab,
    slab_beam_config=None,
    existing_beams=None,
    stair_regions=None,
    opening_regions=None,
):
    cfg = normalize_slab_beam_config(slab_beam_config)
    if cfg is None:
        # Preserve exact legacy cross-beam fallback when no config is passed
        short_span = _slab_span(slab, slab["short_span_direction"])
        long_span = _slab_span(slab, slab["long_span_direction"])
        if short_span <= 6000.0 or long_span <= 6000.0:
            return []
        return _build_cross_beams_for_slab(
            slab,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
        )

    mode = cfg["mode"]
    if mode == "none":
        return []

    short_dir = slab["short_span_direction"]
    long_dir = slab["long_span_direction"]
    short_span = _slab_span(slab, short_dir)
    long_span = _slab_span(slab, long_dir)
    trigger_span = cfg["trigger_span_mm"]
    target_span = max(1500.0, cfg["target_slab_span_mm"])
    min_len = cfg["min_beam_length_mm"]
    min_spacing = cfg["min_beam_spacing_mm"]

    if mode == "cross":
        if short_span <= trigger_span or long_span <= trigger_span:
            return []
        beams = []
        beams.extend(
            _build_parallel_slab_beams(
                slab, short_dir, long_dir, 1, "cross_beam",
                existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
                min_beam_length=min_len, min_beam_spacing=min_spacing,
            )
        )
        beams.extend(
            _build_parallel_slab_beams(
                slab, long_dir, short_dir, 1, "cross_beam",
                existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
                min_beam_length=min_len, min_beam_spacing=min_spacing,
            )
        )
        return beams

    beam_dir, divide_dir = _resolve_slab_beam_axes(slab, cfg["direction"])
    divided_span = _slab_span(slab, divide_dir)

    if mode == "one_way":
        if divided_span <= trigger_span:
            return []
        return _build_parallel_slab_beams(
            slab, beam_dir, divide_dir, 1, "slab_one_way_beam",
            existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
            min_beam_length=min_len, min_beam_spacing=min_spacing,
        )

    if mode == "double":
        if divided_span <= trigger_span:
            return []
        return _build_parallel_slab_beams(
            slab, beam_dir, divide_dir, cfg["double_count"], "slab_double_beam",
            existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
            min_beam_length=min_len, min_beam_spacing=min_spacing,
        )

    if mode == "one_way_multi":
        if divided_span <= trigger_span:
            return []
        count = cfg["count"] if cfg.get("count") is not None else max(1, int(math.ceil(divided_span / target_span)) - 1)
        source = "slab_one_way_beam" if count == 1 else ("slab_double_beam" if count == 2 else "slab_multi_one_way_beam")
        return _build_parallel_slab_beams(
            slab, beam_dir, divide_dir, count, source,
            existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
            min_beam_length=min_len, min_beam_spacing=min_spacing,
        )

    if mode == "grid":
        if short_span <= trigger_span and long_span <= trigger_span:
            return []
        nx, ny = cfg["grid_counts"]
        beams = []
        beams.extend(
            _build_parallel_slab_beams(
                slab, short_dir, long_dir, nx, "slab_grid_beam",
                existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
                min_beam_length=min_len, min_beam_spacing=min_spacing,
            )
        )
        beams.extend(
            _build_parallel_slab_beams(
                slab, long_dir, short_dir, ny, "slab_grid_beam",
                existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
                min_beam_length=min_len, min_beam_spacing=min_spacing,
            )
        )
        return beams

    if mode == "auto":
        if long_span <= trigger_span:
            return []
        aspect_ratio = long_span / max(short_span, 1.0)
        # Elongated or single-axis oversized slab -> one-way (single, double, or multi)
        if short_span <= trigger_span or aspect_ratio >= cfg["aspect_ratio_one_way"]:
            count = max(1, int(math.ceil(long_span / target_span)) - 1)
            source = "slab_one_way_beam" if count == 1 else ("slab_double_beam" if count == 2 else "slab_multi_one_way_beam")
            return _build_parallel_slab_beams(
                slab, short_dir, long_dir, count, source,
                existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
                min_beam_length=min_len, min_beam_spacing=min_spacing,
            )
        # Roughly square oversized slab -> cross (1x1) or grid (nx x ny)
        nx = max(1, int(math.ceil(long_span / target_span)) - 1)
        ny = max(1, int(math.ceil(short_span / target_span)) - 1)
        source = "cross_beam" if (nx == 1 and ny == 1) else "slab_grid_beam"
        beams = []
        beams.extend(
            _build_parallel_slab_beams(
                slab, short_dir, long_dir, nx, source,
                existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
                min_beam_length=min_len, min_beam_spacing=min_spacing,
            )
        )
        beams.extend(
            _build_parallel_slab_beams(
                slab, long_dir, short_dir, ny, source,
                existing_beams=existing_beams, stair_regions=stair_regions, opening_regions=opening_regions,
                min_beam_length=min_len, min_beam_spacing=min_spacing,
            )
        )
        return beams

    return []


def _build_cross_beams_for_slab(slab, stair_regions=None, opening_regions=None):
    center = [float(slab["center"][0]), float(slab["center"][1])]
    beams = []
    for direction in (slab["short_span_direction"], slab["long_span_direction"]):
        target_span = _slab_span(slab, direction)
        if target_span <= 6000.0:
            continue
        clipped = _clip_line_through_slab(center, direction, slab)
        if clipped is None:
            continue
        allowed_segments = _clip_segment_to_slab_allowance(
            clipped[0],
            clipped[1],
            slab,
            _forbidden_regions(stair_regions, opening_regions),
        )
        if not allowed_segments:
            continue
        start, end = max(allowed_segments, key=lambda item: _line_length(item[0], item[1]))
        beam = {
            "beam_type": "secondary_beam",
            "generation_source": "cross_beam",
            "start": start,
            "end": end,
        }
        beam["centerline"] = [beam["start"], beam["end"]]
        beam["span"] = round(_line_length(beam["start"], beam["end"]), 3)
        if beam["span"] > 6000.0:
            beam["section"] = assign_secondary_beam_section(beam)
            beams.append(beam)
    return beams


def _beam_key(beam):
    start = beam["start"]
    end = beam["end"]
    points = sorted(
        [
            (round(float(start[0]), 1), round(float(start[1]), 1)),
            (round(float(end[0]), 1), round(float(end[1]), 1)),
        ]
    )
    return tuple(points)


def _slab_span(slab, direction):
    projections = [_dot(point, direction) for point in slab["polygon"]]
    return max(projections) - min(projections)


def _polygon_area(polygon):
    if len(polygon) < 3:
        return 0.0
    area = 0.0
    for index in range(len(polygon)):
        x1, y1 = float(polygon[index][0]), float(polygon[index][1])
        x2, y2 = float(polygon[(index + 1) % len(polygon)][0]), float(polygon[(index + 1) % len(polygon)][1])
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _wall_thickness_priority(thickness):
    return int(round(float(thickness or 0.0) / WALL_THICKNESS_PRIORITY_BUCKET))


def _beam_covers_candidate(candidate, beams):
    candidate_direction = _normalize_direction(candidate["start"], candidate["end"])
    candidate_axis = _axis_interval(candidate["start"], candidate["end"], candidate_direction)
    candidate_midpoint = [
        (float(candidate["start"][0]) + float(candidate["end"][0])) / 2.0,
        (float(candidate["start"][1]) + float(candidate["end"][1])) / 2.0,
    ]
    candidate_normal = [-candidate_direction[1], candidate_direction[0]]
    candidate_offset = _dot(candidate_midpoint, candidate_normal)
    for beam in beams:
        if "start" not in beam or "end" not in beam:
            continue
        beam_direction = _normalize_direction(beam["start"], beam["end"])
        if not _same_direction(candidate_direction, beam_direction):
            continue
        beam_midpoint = [
            (float(beam["start"][0]) + float(beam["end"][0])) / 2.0,
            (float(beam["start"][1]) + float(beam["end"][1])) / 2.0,
        ]
        beam_offset = _dot(beam_midpoint, candidate_normal)
        if abs(beam_offset - candidate_offset) > 5.0:
            continue
        beam_axis = _axis_interval(beam["start"], beam["end"], candidate_direction)
        if beam_axis[0] - ALIGN_TOL <= candidate_axis[0] and beam_axis[1] + ALIGN_TOL >= candidate_axis[1]:
            return True
    return False


def _same_polygon(first, second):
    if len(first["polygon"]) != len(second["polygon"]):
        return False
    a_points = sorted((round(float(point[0]), 3), round(float(point[1]), 3)) for point in first["polygon"])
    b_points = sorted((round(float(point[0]), 3), round(float(point[1]), 3)) for point in second["polygon"])
    return a_points == b_points


def _polygon_edges_as_beams(polygon):
    edges = []
    for index in range(len(polygon)):
        start = polygon[index]
        end = polygon[(index + 1) % len(polygon)]
        if _line_length(start, end) <= ALIGN_TOL:
            continue
        edges.append({"start": list(start), "end": list(end), "beam_type": "forbidden_boundary"})
    return edges


def _polygon_edges_parallel_to_direction(polygon, direction):
    edges = []
    for edge in _polygon_edges_as_beams(polygon):
        edge_direction = _normalize_direction(edge["start"], edge["end"])
        if abs(_dot(edge_direction, direction)) >= 0.95:
            edges.append(edge)
    return edges


def _extend_edge_to_slab_boundary(edge, slab):
    direction = _normalize_direction(edge["start"], edge["end"])
    midpoint = [
        (float(edge["start"][0]) + float(edge["end"][0])) / 2.0,
        (float(edge["start"][1]) + float(edge["end"][1])) / 2.0,
    ]
    clipped = _clip_line_through_slab(midpoint, direction, slab)
    if clipped is None:
        return None
    return {"start": clipped[0], "end": clipped[1], "beam_type": "forbidden_boundary"}


def _point_on_polygon_boundary(point, polygon, tol=5.0):
    for index in range(len(polygon)):
        if _point_on_segment(point, polygon[index], polygon[(index + 1) % len(polygon)], tol=tol):
            return True
    return False


def _polygon_intersects(first_polygon, second_polygon):
    for point in first_polygon:
        if _point_in_polygon(point, second_polygon) or _point_on_polygon_boundary(point, second_polygon):
            return True
    for point in second_polygon:
        if _point_in_polygon(point, first_polygon) or _point_on_polygon_boundary(point, first_polygon):
            return True
    for first_index in range(len(first_polygon)):
        first_start = first_polygon[first_index]
        first_end = first_polygon[(first_index + 1) % len(first_polygon)]
        for second_index in range(len(second_polygon)):
            second_start = second_polygon[second_index]
            second_end = second_polygon[(second_index + 1) % len(second_polygon)]
            if _segment_intersection(first_start, first_end, second_start, second_end):
                return True
    return False


def _split_root_slab_by_forbidden_boundaries(slab, base_beams, stair_regions=None, opening_regions=None):
    all_forbidden_regions = [region for region in (stair_regions or []) if len(region.get("polygon") or []) >= 3]
    relevant_forbidden_regions = [region for region in all_forbidden_regions if _polygon_intersects(slab["polygon"], region["polygon"])]
    if not relevant_forbidden_regions:
        return [slab]

    temp_beams = _polygon_edges_as_beams(slab["polygon"])
    split_edges = []
    for region in relevant_forbidden_regions:
        for edge in _polygon_edges_parallel_to_direction(region["polygon"], slab["short_span_direction"]):
            extended = _extend_edge_to_slab_boundary(edge, slab)
            if extended is not None:
                split_edges.append(extended)
    if not split_edges:
        return [slab]
    deduped_edges = []
    seen = set()
    for edge in split_edges:
        key = _beam_key(edge)
        if key in seen:
            continue
        seen.add(key)
        deduped_edges.append(edge)
    temp_beams.extend(deduped_edges)
    split_slabs = build_slabs_from_beams(temp_beams)

    usable = []
    for candidate in split_slabs:
        center_inside = _point_in_polygon(candidate["center"], slab["polygon"])
        inside_vertices = sum(
            1 for point in candidate["polygon"] if _point_in_polygon(point, slab["polygon"]) or _point_on_polygon_boundary(point, slab["polygon"])
        )
        if not center_inside and inside_vertices < 2:
            continue
        if any(_point_in_polygon(candidate["center"], region["polygon"]) for region in relevant_forbidden_regions):
            continue
        usable.append(candidate)

    if len(usable) <= 1:
        return [slab]
    usable.sort(key=lambda item: (round(float(item["center"][0]), 3), round(float(item["center"][1]), 3)))
    return usable


def _point_on_segment(point, start, end, tol=5.0):
    direction = _normalize_direction(start, end)
    if abs(direction[0]) < ALIGN_TOL and abs(direction[1]) < ALIGN_TOL:
        return _line_length(point, start) <= tol
    axis = _axis_interval(start, end, direction)
    value = _dot(point, direction)
    if value < axis[0] - tol or value > axis[1] + tol:
        return False
    normal = [-direction[1], direction[0]]
    return abs(_dot(point, normal) - _dot(start, normal)) <= tol


def _beam_on_slab_boundary(slab, beam):
    beam_start = beam["start"]
    beam_end = beam["end"]
    polygon = slab["polygon"]
    for index in range(len(polygon)):
        edge_start = polygon[index]
        edge_end = polygon[(index + 1) % len(polygon)]
        if _point_on_segment(beam_start, edge_start, edge_end) and _point_on_segment(beam_end, edge_start, edge_end):
            return True
    return False


def _slab_within_parent(child, parent):
    if not _point_in_polygon(child["center"], parent["polygon"]):
        return False
    inside_count = 0
    for point in child["polygon"]:
        if _point_in_polygon(point, parent["polygon"]):
            inside_count += 1
    return inside_count >= max(1, len(child["polygon"]) - 1)


def _wall_touches_slab(slab, wall):
    min_x, max_x, min_y, max_y = _slab_bounds(slab)
    wall_min_x = min(float(wall["start"][0]), float(wall["end"][0]))
    wall_max_x = max(float(wall["start"][0]), float(wall["end"][0]))
    wall_min_y = min(float(wall["start"][1]), float(wall["end"][1]))
    wall_max_y = max(float(wall["start"][1]), float(wall["end"][1]))
    return not (
        wall_max_x < min_x - ALIGN_TOL
        or wall_min_x > max_x + ALIGN_TOL
        or wall_max_y < min_y - ALIGN_TOL
        or wall_min_y > max_y + ALIGN_TOL
    )


def _wall_overlaps_slab(slab, wall, stair_regions=None, opening_regions=None):
    direction = _normalize_direction(wall["start"], wall["end"])
    clipped = _clip_line_through_slab(
        [
            (float(wall["start"][0]) + float(wall["end"][0])) / 2.0,
            (float(wall["start"][1]) + float(wall["end"][1])) / 2.0,
        ],
        direction,
        slab,
    )
    if clipped is None:
        return False
    allowed_segments = _clip_segment_to_slab_allowance(
        clipped[0],
        clipped[1],
        slab,
        _forbidden_regions(stair_regions, opening_regions),
    )
    for start, end in allowed_segments:
        if _interval_overlap(
            _axis_interval(wall["start"], wall["end"], direction),
            _axis_interval(start, end, direction),
        ) > ALIGN_TOL:
            return True
    return False


def _slab_has_overlapping_wall(slab, wall_centerlines, stair_regions=None, opening_regions=None):
    for wall in wall_centerlines:
        if _wall_overlaps_slab(
            slab,
            wall,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
        ):
            return True
    return False


def _collect_wall_beam_candidates(
    slabs,
    wall_centerlines,
    seen,
    existing_beams=None,
    stair_regions=None,
    opening_regions=None,
    target_direction_getter=None,
):
    candidates = []
    for slab_index, slab in enumerate(slabs):
        target_direction = target_direction_getter(slab) if target_direction_getter else slab["short_span_direction"]
        for wall_index, wall in enumerate(wall_centerlines):
            if not _wall_touches_slab(slab, wall):
                continue
            beam = _build_wall_beam_for_slab(
                slab,
                wall,
                existing_beams=existing_beams,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
                target_direction=target_direction,
            )
            if beam is None:
                continue
            if _beam_key(beam) in seen:
                continue
            if _candidate_too_close_to_existing_beam(beam, existing_beams):
                continue
            if _beam_covers_candidate(beam, existing_beams or []):
                continue
            beam["_slab_index"] = slab_index
            beam["_wall_index"] = wall_index
            candidates.append(beam)
    return candidates


def _collect_forbidden_trimmed_wall_direction_candidates(
    slabs,
    wall_centerlines,
    seen,
    existing_beams=None,
    stair_regions=None,
    opening_regions=None,
):
    forbidden_regions = _forbidden_regions(stair_regions, opening_regions)
    if not forbidden_regions:
        return []
    candidates = []
    for slab_index, slab in enumerate(slabs):
        if not _slab_has_overlapping_wall(
            slab,
            wall_centerlines,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
        ):
            continue
        for wall_index, wall in enumerate(wall_centerlines):
            if not _wall_touches_slab(slab, wall):
                continue
            wall_direction = _normalize_direction(wall["start"], wall["end"])
            trimmed_beam = _build_wall_beam_for_slab(
                slab,
                wall,
                existing_beams=existing_beams,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
                target_direction=wall_direction,
            )
            if trimmed_beam is None:
                continue
            full_beam = _build_wall_beam_for_slab(
                slab,
                wall,
                existing_beams=existing_beams,
                stair_regions=None,
                opening_regions=None,
                target_direction=wall_direction,
            )
            if full_beam is None:
                continue
            if float(full_beam.get("span") or 0.0) <= float(trimmed_beam.get("span") or 0.0) + ALIGN_TOL:
                continue
            if _beam_key(trimmed_beam) in seen:
                continue
            if _beam_covers_candidate(trimmed_beam, existing_beams or []):
                continue
            trimmed_beam["_slab_index"] = slab_index
            trimmed_beam["_wall_index"] = wall_index
            trimmed_beam["_forbidden_trimmed_fallback"] = True
            candidates.append(trimmed_beam)
    return candidates


def _pick_next_wall_beam(
    slabs,
    wall_centerlines,
    seen,
    existing_beams=None,
    stair_regions=None,
    opening_regions=None,
):
    candidates = _collect_forbidden_trimmed_wall_direction_candidates(
        slabs,
        wall_centerlines,
        seen,
        existing_beams=existing_beams,
        stair_regions=stair_regions,
        opening_regions=opening_regions,
    )
    if not candidates:
        candidates = _collect_wall_beam_candidates(
            slabs,
            wall_centerlines,
            seen,
            existing_beams=existing_beams,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
            target_direction_getter=lambda slab: slab["short_span_direction"],
        )
    if not candidates:
        fallback_slabs = [
            slab
            for slab in slabs
            if _slab_has_overlapping_wall(
                slab,
                wall_centerlines,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
            )
        ]
        if fallback_slabs:
            candidates = _collect_wall_beam_candidates(
                fallback_slabs,
                wall_centerlines,
                seen,
                existing_beams=existing_beams,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
                target_direction_getter=lambda slab: slab["long_span_direction"],
            )
    if not candidates:
        return None
    def _candidate_sort_key(item):
        if item.get("_forbidden_trimmed_fallback"):
            return (
                0,
                float(item["start"][0]),
                float(item["start"][1]),
                -_wall_thickness_priority(item.get("wall_thickness") or 0.0),
                -float(item.get("overlap_length") or 0.0),
                -float(item.get("span") or 0.0),
                -float(item.get("wall_thickness") or 0.0),
            )
        return (
            1,
            -_wall_thickness_priority(item.get("wall_thickness") or 0.0),
            -float(item.get("overlap_length") or 0.0),
            -float(item.get("span") or 0.0),
            -float(item.get("wall_thickness") or 0.0),
            float(item["start"][0]),
            float(item["start"][1]),
        )

    candidates.sort(key=_candidate_sort_key)
    chosen = dict(candidates[0])
    chosen.pop("_slab_index", None)
    chosen.pop("_wall_index", None)
    return chosen


def _slab_has_wall_beam_candidate(
    slab,
    wall_centerlines,
    existing_beams=None,
    stair_regions=None,
    opening_regions=None,
):
    for direction in (slab["short_span_direction"], slab["long_span_direction"]):
        if direction == slab["long_span_direction"] and not _slab_has_overlapping_wall(
            slab,
            wall_centerlines,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
        ):
            continue
        for wall in wall_centerlines:
            beam = _build_wall_beam_for_slab(
                slab,
                wall,
                existing_beams=existing_beams,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
                target_direction=direction,
            )
            if beam is not None and _candidate_too_close_to_existing_beam(beam, existing_beams):
                continue
            if beam is not None and _beam_covers_candidate(beam, existing_beams or []):
                continue
            if beam is not None:
                return True
    if _collect_forbidden_trimmed_wall_direction_candidates(
        [slab],
        wall_centerlines,
        set(),
        existing_beams=existing_beams,
        stair_regions=stair_regions,
        opening_regions=opening_regions,
    ):
        return True
    return False


def _slab_intersects_forbidden_regions(slab, stair_regions=None, opening_regions=None):
    for region in _forbidden_regions(stair_regions, opening_regions):
        if len(region.get("polygon") or []) < 3:
            continue
        if _polygon_intersects(slab["polygon"], region["polygon"]):
            return True
    return False


def _generate_cross_beams_for_slabs(slabs, wall_centerlines, stair_regions=None, opening_regions=None):
    generated = []
    for slab in slabs:
        if _slab_has_wall_beam_candidate(
            slab,
            wall_centerlines,
            existing_beams=None,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
        ):
            continue
        short_span = _slab_span(slab, slab["short_span_direction"])
        long_span = _slab_span(slab, slab["long_span_direction"])
        if short_span <= 6000.0 or long_span <= 6000.0:
            continue
        generated.extend(
            _build_cross_beams_for_slab(
                slab,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
            )
        )
    return generated


def _process_slab_recursively(
    slab,
    wall_centerlines,
    current_beams,
    generated,
    seen,
    allow_cross_beams=False,
    stair_regions=None,
    opening_regions=None,
    slab_beam_config=None,
):
    next_beam = _pick_next_wall_beam(
        [slab],
        wall_centerlines,
        seen,
        existing_beams=current_beams,
        stair_regions=stair_regions,
        opening_regions=opening_regions,
    )
    if next_beam is not None:
        key = _beam_key(next_beam)
        seen.add(key)
        generated.append(next_beam)
        current_beams.append(next_beam)
        updated_slabs = build_slabs_from_beams(current_beams)
        child_slabs = [
            candidate
            for candidate in updated_slabs
            if _beam_on_slab_boundary(candidate, next_beam)
            and not _same_polygon(candidate, slab)
            and _slab_within_parent(candidate, slab)
        ]
        child_slabs.sort(key=lambda item: (round(float(item["center"][0]), 3), round(float(item["center"][1]), 3)))
        if child_slabs:
            for child in child_slabs:
                child_has_wall_candidate = _slab_has_wall_beam_candidate(
                    child,
                    wall_centerlines,
                    existing_beams=current_beams,
                    stair_regions=stair_regions,
                    opening_regions=opening_regions,
                )
                child_overlaps_forbidden = _slab_intersects_forbidden_regions(
                    child,
                    stair_regions=stair_regions,
                    opening_regions=opening_regions,
                )
                _process_slab_recursively(
                    child,
                    wall_centerlines,
                    current_beams,
                    generated,
                    seen,
                    allow_cross_beams=not child_has_wall_candidate and not child_overlaps_forbidden,
                    stair_regions=stair_regions,
                    opening_regions=opening_regions,
                    slab_beam_config=slab_beam_config,
                )
            return
        _process_slab_recursively(
            slab,
            wall_centerlines,
            current_beams,
            generated,
            seen,
            allow_cross_beams=False,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
            slab_beam_config=slab_beam_config,
        )
        return
    if not allow_cross_beams:
        return
    if _slab_has_wall_beam_candidate(
        slab,
        wall_centerlines,
        existing_beams=current_beams,
        stair_regions=stair_regions,
        opening_regions=opening_regions,
    ):
        return
    for beam in _build_slab_pattern_beams(
        slab,
        slab_beam_config=slab_beam_config,
        existing_beams=current_beams,
        stair_regions=stair_regions,
        opening_regions=opening_regions,
    ):
        key = _beam_key(beam)
        if key in seen:
            continue
        seen.add(key)
        generated.append(beam)
        current_beams.append(beam)


def _segment_enters_polygon_interior(start, end, polygon, tol=5.0):
    if len(polygon) < 3:
        return False
    mid = [(float(start[0]) + float(end[0])) * 0.5, (float(start[1]) + float(end[1])) * 0.5]
    if (
        _point_on_polygon_boundary(start, polygon, tol=tol)
        and _point_on_polygon_boundary(end, polygon, tol=tol)
        and _point_on_polygon_boundary(mid, polygon, tol=tol)
    ):
        return False
    for step in range(1, 9):
        t = step / 9.0
        pt = [
            float(start[0]) + (float(end[0]) - float(start[0])) * t,
            float(start[1]) + (float(end[1]) - float(start[1])) * t,
        ]
        if _point_in_polygon(pt, polygon) and not _point_on_polygon_boundary(pt, polygon, tol=tol):
            return True
    return False


def _endpoints_on_beams(start, end, beams, tol=20.0):
    s_ok = any(_point_on_segment(start, b["start"], b["end"], tol=tol) for b in beams if "start" in b and "end" in b)
    if not s_ok:
        return False
    return any(_point_on_segment(end, b["start"], b["end"], tol=tol) for b in beams if "start" in b and "end" in b)


def _clip_trimmer_avoiding_interiors(start, end, forbidden_regions):
    """Clip [start, end] against strict interiors of forbidden regions, merging contiguous boundary-safe intervals."""
    d = _normalize_direction(start, end)
    n_vec = [-d[1], d[0]]
    off = _dot(start, n_vec)
    t0, t1 = _dot(start, d), _dot(end, d)
    if t0 > t1:
        start, end = end, start
        t0, t1 = t1, t0
    ts = [t0, t1]
    for reg in forbidden_regions or []:
        poly = reg.get("polygon") or []
        for idx in range(len(poly)):
            inter = _segment_intersection(start, end, poly[idx], poly[(idx + 1) % len(poly)])
            if inter:
                if isinstance(inter[0], (list, tuple)):
                    for pt in inter:
                        ts.append(_dot(pt, d))
                else:
                    ts.append(_dot(inter, d))
    ts.sort()
    uniq = []
    for t in ts:
        if uniq and abs(t - uniq[-1]) <= 2.0:
            continue
        uniq.append(t)
    intervals = []
    for a, b in zip(uniq, uniq[1:]):
        if b - a <= 20.0:
            continue
        ps = [round(d[0] * a + n_vec[0] * off, 3), round(d[1] * a + n_vec[1] * off, 3)]
        pe = [round(d[0] * b + n_vec[0] * off, 3), round(d[1] * b + n_vec[1] * off, 3)]
        if any(_segment_enters_polygon_interior(ps, pe, fr["polygon"]) for fr in (forbidden_regions or [])):
            continue
        if intervals and abs(a - intervals[-1][1]) <= 5.0:
            intervals[-1][1] = b
        else:
            intervals.append([a, b])
    return [
        (
            [round(d[0] * a + n_vec[0] * off, 3), round(d[1] * a + n_vec[1] * off, 3)],
            [round(d[0] * b + n_vec[0] * off, 3), round(d[1] * b + n_vec[1] * off, 3)],
        )
        for a, b in intervals
    ]


def _surround_holes_and_stairs_in_slab(slab, current_beams, generated, seen, stair_regions=None, opening_regions=None):
    """Frame unsupported boundary edges of holes/stairs with trimmer secondary beams, never entering interiors."""
    all_forbidden = _forbidden_regions(stair_regions, opening_regions)
    if not all_forbidden:
        return [slab]
    tagged = [
        (reg, "stair_perimeter_beam") for reg in (stair_regions or []) if len(reg.get("polygon") or []) >= 3
    ] + [
        (reg, "hole_perimeter_beam") for reg in (opening_regions or []) if len(reg.get("polygon") or []) >= 3
    ]

    added_any = False
    active_slabs = [slab]
    for _pass in range(6):
        pass_added = False
        next_slabs = []
        for cur_slab in active_slabs:
            # Skip any child slab that is already fully inside a hole or stair
            if any(
                _point_in_polygon(cur_slab["center"], fr["polygon"])
                and all(_point_in_polygon(pt, fr["polygon"]) or _point_on_polygon_boundary(pt, fr["polygon"], tol=15.0) for pt in cur_slab["polygon"])
                for fr in all_forbidden
            ):
                continue
            placed_one = None
            for reg, source_tag in tagged:
                rpoly = reg["polygon"]
                if not _polygon_intersects(cur_slab["polygon"], rpoly):
                    continue
                edges = _polygon_edges_as_beams(rpoly)
                edges.sort(
                    key=lambda e: (
                        0 if abs(_dot(_normalize_direction(e["start"], e["end"]), cur_slab["short_span_direction"])) >= 0.9 else 1,
                        -_line_length(e["start"], e["end"]),
                    )
                )
                for edge in edges:
                    edge_mid = [
                        (float(edge["start"][0]) + float(edge["end"][0])) * 0.5,
                        (float(edge["start"][1]) + float(edge["end"][1])) * 0.5,
                    ]
                    if _point_on_polygon_boundary(edge_mid, cur_slab["polygon"], tol=20.0):
                        continue
                    if not _point_in_polygon(edge_mid, cur_slab["polygon"]):
                        continue
                    direction = _normalize_direction(edge["start"], edge["end"])
                    clipped = _clip_line_through_slab(edge_mid, direction, cur_slab)
                    if clipped is None:
                        continue
                    allowed = _clip_trimmer_avoiding_interiors(clipped[0], clipped[1], all_forbidden)
                    chosen = None
                    for seg_s, seg_e in allowed:
                        if _point_on_segment(edge_mid, seg_s, seg_e, tol=15.0):
                            chosen = (seg_s, seg_e)
                            break
                    if chosen is None:
                        continue
                    s, e = chosen
                    span = round(_line_length(s, e), 3)
                    if span < 500.0:
                        continue
                    if any(_segment_enters_polygon_interior(s, e, fr["polygon"]) for fr in all_forbidden):
                        continue
                    candidate = {
                        "beam_type": "secondary_beam",
                        "generation_source": source_tag,
                        "start": s,
                        "end": e,
                        "centerline": [s, e],
                        "span": span,
                    }
                    if _beam_key(candidate) in seen or _beam_covers_candidate(candidate, current_beams):
                        continue
                    if not _endpoints_on_beams(s, e, current_beams, tol=25.0):
                        continue
                    candidate["section"] = assign_secondary_beam_section(candidate)
                    seen.add(_beam_key(candidate))
                    generated.append(candidate)
                    current_beams.append(candidate)
                    placed_one = candidate
                    added_any = True
                    pass_added = True
                    break
                if placed_one is not None:
                    break
            if placed_one is not None:
                updated = build_slabs_from_beams(current_beams)
                children = [cand for cand in updated if _slab_within_parent(cand, cur_slab)]
                next_slabs.extend(children if children else [cur_slab])
            else:
                next_slabs.append(cur_slab)
        active_slabs = next_slabs
        if not pass_added:
            break

    if not added_any:
        return [slab]
    usable = [
        cand
        for cand in active_slabs
        if not any(_point_in_polygon(cand["center"], fr["polygon"]) for fr in all_forbidden)
    ]
    usable.sort(key=lambda item: (round(float(item["center"][0]), 3), round(float(item["center"][1]), 3)))
    return usable


def build_secondary_beams(
    slabs,
    wall_centerlines,
    existing_beams,
    stair_regions=None,
    opening_regions=None,
    floor_prefix=None,
    slab_beam_config=None,
):
    resolved_floor_prefix = resolve_floor_prefix(floor_prefix=floor_prefix)
    base_beams = list(existing_beams or [])
    generated = []
    seen = {_beam_key(beam) for beam in base_beams if "start" in beam and "end" in beam}
    current_beams = list(base_beams)
    all_forbidden = _forbidden_regions(stair_regions, opening_regions)

    current_slabs = list(slabs) if slabs is not None else build_slabs_from_beams(base_beams)
    root_slabs = current_slabs or build_slabs_from_beams(base_beams)
    for root_slab in root_slabs:
        # Never place secondary beams inside a slab that is itself a framed hole or stairwell
        if any(
            _point_in_polygon(root_slab["center"], fr["polygon"])
            and all(_point_in_polygon(pt, fr["polygon"]) or _point_on_polygon_boundary(pt, fr["polygon"], tol=15.0) for pt in root_slab["polygon"])
            for fr in all_forbidden
        ):
            continue

        # First surround any unframed hole/stair edges inside this root slab with trimmer beams
        framed_slabs = _surround_holes_and_stairs_in_slab(
            root_slab,
            current_beams,
            generated,
            seen,
            stair_regions=stair_regions,
            opening_regions=opening_regions,
        )
        for active_root in framed_slabs:
            root_forbidden_trimmed_candidates = _collect_forbidden_trimmed_wall_direction_candidates(
                [active_root],
                wall_centerlines,
                seen,
                existing_beams=current_beams,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
            )
            if root_forbidden_trimmed_candidates:
                _process_slab_recursively(
                    active_root,
                    wall_centerlines,
                    current_beams,
                    generated,
                    seen,
                    allow_cross_beams=False,
                    stair_regions=stair_regions,
                    opening_regions=opening_regions,
                    slab_beam_config=slab_beam_config,
                )
                continue
            initial_slabs = _split_root_slab_by_forbidden_boundaries(
                active_root,
                current_beams,
                stair_regions=stair_regions,
                opening_regions=opening_regions,
            )
            for slab in initial_slabs:
                had_initial_wall_candidate = _slab_has_wall_beam_candidate(
                    slab,
                    wall_centerlines,
                    existing_beams=current_beams,
                    stair_regions=stair_regions,
                    opening_regions=opening_regions,
                )
                _process_slab_recursively(
                    slab,
                    wall_centerlines,
                    current_beams,
                    generated,
                    seen,
                    allow_cross_beams=not had_initial_wall_candidate,
                    stair_regions=stair_regions,
                    opening_regions=opening_regions,
                    slab_beam_config=slab_beam_config,
                )
    for idx, beam in enumerate(generated, start=1):
        beam["id"] = build_beam_id(resolved_floor_prefix, "SB", idx)
    return generated
