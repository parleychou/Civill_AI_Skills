# -*- coding: utf-8 -*-
import math


DIRECTION_TOL = 1e-6
PARALLEL_DOT_TOL = 0.995
RAW_LINE_OFFSET_TOL = 5.0
RAW_LINE_CONNECT_TOL = 5.0
MAX_MATCH_DISTANCE = 300.0
MIN_MATCH_DISTANCE = 80.0
MIN_LINE_LENGTH = 50.0
GAP_GROUP_TOL = 5.0
CENTERLINE_OFFSET_TOL = 12.0
CENTERLINE_CONNECT_TOL = 300.0
THICKNESS_TOL = 6.0
SHORT_CENTERLINE_LENGTH_TOL = 300.0
SHORT_CENTERLINE_OFFSET_TOL = 18.0
SHORT_CENTERLINE_THICKNESS_TOL = 12.0
OPENING_TRACK_TOL = 80.0
OPENING_END_TOL = 160.0
OPENING_EDGE_END_TOL = 400.0
OPENING_MAX_BRIDGE_SPAN = 2300.0
OPENING_JOIN_TOL = 120.0
OPENING_THICKNESS_TOL = 13.0
OPENING_SHORT_HIT_BRIDGE_SPAN = 2000.0
OPENING_BRIDGE_MAX_ITERATIONS = 6
OPENING_CAP_SEARCH_TOL = 1500.0
OPENING_CAP_AXIS_MAX_SPAN = 10000.0


def _normalize_direction(direction):
    dx = float(direction[0])
    dy = float(direction[1])
    length = math.hypot(dx, dy)
    if length <= DIRECTION_TOL:
        return [0.0, 0.0]
    dx /= length
    dy /= length
    if dx < -DIRECTION_TOL or (abs(dx) <= DIRECTION_TOL and dy < -DIRECTION_TOL):
        dx *= -1.0
        dy *= -1.0
    return [round(dx, 6), round(dy, 6)]


def _dot(a, b):
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1])


def _same_direction(dir_a, dir_b):
    return abs(_dot(_normalize_direction(dir_a), _normalize_direction(dir_b))) >= PARALLEL_DOT_TOL


def _line_length(start, end):
    return math.hypot(float(end[0]) - float(start[0]), float(end[1]) - float(start[1]))


def _project(point, direction):
    return float(point[0]) * float(direction[0]) + float(point[1]) * float(direction[1])


def _normal(direction):
    return [-float(direction[1]), float(direction[0])]


def _axis_interval(payload):
    axis = payload["direction"]
    return (
        min(_project(payload["start"], axis), _project(payload["end"], axis)),
        max(_project(payload["start"], axis), _project(payload["end"], axis)),
    )


def _interval_overlap(interval_a, interval_b):
    return min(float(interval_a[1]), float(interval_b[1])) - max(float(interval_a[0]), float(interval_b[0]))


def _point_equal(point_a, point_b, tol=RAW_LINE_CONNECT_TOL):
    return _line_length(point_a, point_b) <= tol


def _line_payload(line):
    start = [float(line["start"][0]), float(line["start"][1])]
    end = [float(line["end"][0]), float(line["end"][1])]
    length = _line_length(start, end)
    if length <= MIN_LINE_LENGTH:
        return None
    direction = _normalize_direction([end[0] - start[0], end[1] - start[1]])
    normal = _normal(direction)
    center = [round((start[0] + end[0]) / 2.0, 3), round((start[1] + end[1]) / 2.0, 3)]
    return {
        "start": start,
        "end": end,
        "center": center,
        "length": round(length, 3),
        "direction": direction,
        "line_offset": round(_project(center, normal), 6),
    }


def _segment_payload(start, end):
    start_point = [float(start[0]), float(start[1])]
    end_point = [float(end[0]), float(end[1])]
    length = _line_length(start_point, end_point)
    if length <= DIRECTION_TOL:
        return None
    direction = _normalize_direction([end_point[0] - start_point[0], end_point[1] - start_point[1]])
    normal = _normal(direction)
    center = [round((start_point[0] + end_point[0]) / 2.0, 3), round((start_point[1] + end_point[1]) / 2.0, 3)]
    return {
        "start": start_point,
        "end": end_point,
        "center": center,
        "length": round(length, 3),
        "direction": direction,
        "line_offset": round(_project(center, normal), 6),
    }


def _merge_payload_group(group):
    direction = group[0]["direction"]
    axis = direction
    normal = _normal(direction)
    start_proj = min(_axis_interval(item)[0] for item in group)
    end_proj = max(_axis_interval(item)[1] for item in group)
    line_offset = sum(float(item["line_offset"]) for item in group) / float(len(group))
    start = [
        round(axis[0] * start_proj + normal[0] * line_offset, 3),
        round(axis[1] * start_proj + normal[1] * line_offset, 3),
    ]
    end = [
        round(axis[0] * end_proj + normal[0] * line_offset, 3),
        round(axis[1] * end_proj + normal[1] * line_offset, 3),
    ]
    return _line_payload({"start": start, "end": end})


def _merge_centerline_group(group):
    direction = group[0]["direction"]
    axis = direction
    normal = _normal(direction)
    start_proj = min(_axis_interval(item)[0] for item in group)
    end_proj = max(_axis_interval(item)[1] for item in group)
    center_offset = sum(float(item["line_offset"]) for item in group) / float(len(group))
    thickness = sum(float(item["thickness"]) for item in group) / float(len(group))
    start = [
        round(axis[0] * start_proj + normal[0] * center_offset, 3),
        round(axis[1] * start_proj + normal[1] * center_offset, 3),
    ]
    end = [
        round(axis[0] * end_proj + normal[0] * center_offset, 3),
        round(axis[1] * end_proj + normal[1] * center_offset, 3),
    ]
    return {
        "start": start,
        "end": end,
        "thickness": round(thickness, 3),
        "direction": _normalize_direction(direction),
    }


def _direction_bucket(direction):
    normalized = _normalize_direction(direction)
    return (round(float(normalized[0]), 3), round(float(normalized[1]), 3))


def _is_short_centerline(payload):
    return float(payload["length"]) <= SHORT_CENTERLINE_LENGTH_TOL


def _same_centerline_track(item_a, item_b):
    if not _same_direction(item_a["direction"], item_b["direction"]):
        return False
    offset_delta = abs(float(item_a["line_offset"]) - float(item_b["line_offset"]))
    if offset_delta <= CENTERLINE_OFFSET_TOL:
        return True
    if _is_short_centerline(item_a) or _is_short_centerline(item_b):
        return offset_delta <= SHORT_CENTERLINE_OFFSET_TOL
    return False


def _similar_centerline_thickness(item_a, item_b):
    thickness_delta = abs(float(item_a["thickness"]) - float(item_b["thickness"]))
    if thickness_delta <= THICKNESS_TOL:
        return True
    if _is_short_centerline(item_a) or _is_short_centerline(item_b):
        return thickness_delta <= SHORT_CENTERLINE_THICKNESS_TOL
    return False


def _opening_segments(openings):
    segments = []
    for opening in openings or []:
        if "start" in opening and "end" in opening:
            payload = _segment_payload(opening["start"], opening["end"])
            if payload is not None:
                segments.append(payload)
            continue
        points = opening.get("points") or []
        if len(points) < 2:
            continue
        for idx in range(len(points) - 1):
            payload = _segment_payload(points[idx], points[idx + 1])
            if payload is not None:
                segments.append(payload)
        if opening.get("closed") and len(points) > 2:
            payload = _segment_payload(points[-1], points[0])
            if payload is not None:
                segments.append(payload)
    return segments


def _opening_on_track(opening, track_direction, track_offset):
    normal = _normal(track_direction)
    distances = [
        abs(_project(opening["start"], normal) - track_offset),
        abs(_project(opening["end"], normal) - track_offset),
        abs(float(opening["line_offset"]) - track_offset),
    ]
    return min(distances) <= OPENING_TRACK_TOL


def _merged_intervals(intervals):
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda item: item[0])
    merged = [list(ordered[0])]
    for start, end in ordered[1:]:
        previous = merged[-1]
        if start - previous[1] <= OPENING_JOIN_TOL:
            previous[1] = max(previous[1], end)
            continue
        merged.append([start, end])
    return [(item[0], item[1]) for item in merged]


def _opening_cluster_key(segment):
    return (
        round(float(segment["start"][0]), 3),
        round(float(segment["start"][1]), 3),
        round(float(segment["end"][0]), 3),
        round(float(segment["end"][1]), 3),
    )


def _opening_segments_connected(segment_a, segment_b):
    points_a = [segment_a["start"], segment_a["end"]]
    points_b = [segment_b["start"], segment_b["end"]]
    for point_a in points_a:
        for point_b in points_b:
            if _line_length(point_a, point_b) <= OPENING_JOIN_TOL:
                return True
    return False


def _opening_clusters(segments):
    remaining = list(segments)
    clusters = []
    while remaining:
        seed = remaining.pop()
        cluster = [seed]
        changed = True
        while changed:
            changed = False
            kept = []
            for candidate in remaining:
                if any(_opening_segments_connected(member, candidate) for member in cluster):
                    cluster.append(candidate)
                    changed = True
                    continue
                kept.append(candidate)
            remaining = kept
        clusters.append(cluster)
    return clusters


def _opening_bands(openings):
    segments = _opening_segments(openings)
    if not segments:
        return []

    bands = []
    for group in _opening_clusters(segments):
        seed = max(group, key=lambda item: float(item["length"]))
        axis = seed["direction"]
        normal = _normal(axis)
        points = []
        for item in group:
            points.append(item["start"])
            points.append(item["end"])
        offset = sum(_project(point, normal) for point in points) / float(len(points))
        start_proj = min(_project(point, axis) for point in points)
        end_proj = max(_project(point, axis) for point in points)
        start = [
            round(axis[0] * start_proj + normal[0] * offset, 3),
            round(axis[1] * start_proj + normal[1] * offset, 3),
        ]
        end = [
            round(axis[0] * end_proj + normal[0] * offset, 3),
            round(axis[1] * end_proj + normal[1] * offset, 3),
        ]
        payload = _segment_payload(start, end)
        if payload is not None:
            bands.append(payload)
    return bands


def _opening_axes_from_edge_segments(payloads, openings):
    segments = _opening_segments(openings)
    if not segments or not payloads:
        return []

    ordered = sorted(payloads, key=lambda item: (_direction_bucket(item["direction"]), item["line_offset"]))
    tracks = []
    current_track = [ordered[0]]
    for payload in ordered[1:]:
        previous = current_track[-1]
        if _same_centerline_track(previous, payload):
            current_track.append(payload)
            continue
        tracks.append(current_track)
        current_track = [payload]
    tracks.append(current_track)

    axes = []
    for track in tracks:
        axis_ordered = sorted(track, key=lambda item: _axis_interval(item)[0])
        for left, right in zip(axis_ordered, axis_ordered[1:]):
            left_interval = _axis_interval(left)
            right_interval = _axis_interval(right)
            gap_start = left_interval[1]
            gap_end = right_interval[0]
            if gap_start > gap_end:
                gap_start, gap_end = gap_end, gap_start
            gap = gap_end - gap_start
            if gap <= DIRECTION_TOL:
                continue
            axis = left["direction"]
            normal = _normal(axis)
            track_offset = (float(left["line_offset"]) + float(right["line_offset"])) / 2.0
            marker_positions = []
            for segment in segments:
                if abs(_dot(segment["direction"], axis)) > 0.2:
                    continue
                midpoint = [
                    (float(segment["start"][0]) + float(segment["end"][0])) / 2.0,
                    (float(segment["start"][1]) + float(segment["end"][1])) / 2.0,
                ]
                track_distance = abs(_project(midpoint, normal) - track_offset)
                if track_distance > OPENING_TRACK_TOL:
                    continue
                marker_projection = _project(midpoint, axis)
                if marker_projection < gap_start - OPENING_END_TOL or marker_projection > gap_end + OPENING_END_TOL:
                    continue
                marker_positions.append(marker_projection)
            if len(marker_positions) < 2:
                continue
            start_proj = min(marker_positions)
            end_proj = max(marker_positions)
            start = [
                round(axis[0] * start_proj + normal[0] * track_offset, 3),
                round(axis[1] * start_proj + normal[1] * track_offset, 3),
            ]
            end = [
                round(axis[0] * end_proj + normal[0] * track_offset, 3),
                round(axis[1] * end_proj + normal[1] * track_offset, 3),
            ]
            payload = _segment_payload(start, end)
            if payload is not None:
                payload["edge_axis"] = True
                axes.append(payload)
    return axes


def _wall_end_cap_segments(payloads):
    caps = []
    for payload in payloads:
        axis = payload["direction"]
        normal = _normal(axis)
        half_thickness = float(payload["thickness"]) / 2.0
        for point in (payload["start"], payload["end"]):
            midpoint = [float(point[0]), float(point[1])]
            start = [
                round(midpoint[0] - normal[0] * half_thickness, 3),
                round(midpoint[1] - normal[1] * half_thickness, 3),
            ]
            end = [
                round(midpoint[0] + normal[0] * half_thickness, 3),
                round(midpoint[1] + normal[1] * half_thickness, 3),
            ]
            caps.append(
                {
                    "start": start,
                    "end": end,
                    "midpoint": midpoint,
                    "wall_axis": axis,
                    "track_offset": round(_project(midpoint, normal), 6),
                    "axis_projection": _project(midpoint, axis),
                    "source_index": payload["source_index"],
                    "thickness": payload["thickness"],
                }
            )
    return caps


def _opening_axes_from_wall_caps(payloads, openings):
    opening_candidates = _opening_bands(openings)
    if not opening_candidates:
        opening_candidates = _opening_segments(openings)
    if not opening_candidates:
        return []

    caps = _wall_end_cap_segments(payloads)
    axes = []
    for opening in opening_candidates:
        axis = opening["direction"]
        normal = _normal(axis)
        opening_interval = (
            min(_project(opening["start"], axis), _project(opening["end"], axis)),
            max(_project(opening["start"], axis), _project(opening["end"], axis)),
        )
        left_caps = []
        right_caps = []
        for cap in caps:
            if not _same_direction(cap["wall_axis"], axis):
                continue
            track_distance = abs(float(cap["track_offset"]) - float(opening["line_offset"]))
            if track_distance > OPENING_TRACK_TOL:
                continue
            projection = float(cap["axis_projection"])
            if projection <= opening_interval[0] + OPENING_CAP_SEARCH_TOL:
                left_caps.append((max(0.0, opening_interval[0] - projection), track_distance, -projection, cap))
            if projection >= opening_interval[1] - OPENING_CAP_SEARCH_TOL:
                right_caps.append((max(0.0, projection - opening_interval[1]), track_distance, projection, cap))
        if not left_caps or not right_caps:
            continue
        left_caps.sort(key=lambda item: (item[0], item[1], item[2]))
        right_caps.sort(key=lambda item: (item[0], item[1], item[2]))
        left_cap = left_caps[0][3]
        right_cap = right_caps[0][3]
        if left_cap["source_index"] == right_cap["source_index"]:
            continue
        span = float(right_cap["axis_projection"]) - float(left_cap["axis_projection"])
        if span <= DIRECTION_TOL or span > OPENING_CAP_AXIS_MAX_SPAN:
            continue
        center_offset = (float(left_cap["track_offset"]) + float(right_cap["track_offset"])) / 2.0
        start = [
            round(axis[0] * float(left_cap["axis_projection"]) + normal[0] * center_offset, 3),
            round(axis[1] * float(left_cap["axis_projection"]) + normal[1] * center_offset, 3),
        ]
        end = [
            round(axis[0] * float(right_cap["axis_projection"]) + normal[0] * center_offset, 3),
            round(axis[1] * float(right_cap["axis_projection"]) + normal[1] * center_offset, 3),
        ]
        payload = _segment_payload(start, end)
        if payload is not None:
            payload["cap_axis"] = True
            axes.append(payload)
    return axes


def _opening_bridge_exists(left, right, opening_segments):
    if not _same_centerline_track(left, right):
        return False
    if abs(float(left["thickness"]) - float(right["thickness"])) > OPENING_THICKNESS_TOL:
        return False
    left_interval = _axis_interval(left)
    right_interval = _axis_interval(right)
    gap_start = left_interval[1]
    gap_end = right_interval[0]
    if gap_start > gap_end:
        gap_start, gap_end = gap_end, gap_start
    gap = gap_end - gap_start
    if gap > OPENING_MAX_BRIDGE_SPAN:
        return False

    track_direction = left["direction"]
    track_offset = (float(left["line_offset"]) + float(right["line_offset"])) / 2.0
    candidate_intervals = []
    for opening in opening_segments:
        if not _opening_on_track(opening, track_direction, track_offset):
            continue
        opening_interval = (
            min(_project(opening["start"], track_direction), _project(opening["end"], track_direction)),
            max(_project(opening["start"], track_direction), _project(opening["end"], track_direction)),
        )
        if opening_interval[1] < gap_start - OPENING_END_TOL or opening_interval[0] > gap_end + OPENING_END_TOL:
            continue
        candidate_intervals.append(opening_interval)
    if candidate_intervals and gap <= OPENING_SHORT_HIT_BRIDGE_SPAN:
        return True
    for start, end in _merged_intervals(candidate_intervals):
        if start <= gap_start + OPENING_END_TOL and end >= gap_end - OPENING_END_TOL:
            return True
    return False


def _endpoint_projection(payload, axis, use_max):
    start_projection = _project(payload["start"], axis)
    end_projection = _project(payload["end"], axis)
    if use_max:
        return (start_projection, payload["start"]) if start_projection >= end_projection else (end_projection, payload["end"])
    return (start_projection, payload["start"]) if start_projection <= end_projection else (end_projection, payload["end"])


def _opening_merge_candidate(opening, payloads):
    axis = opening["direction"]
    track_offset = float(opening["line_offset"])
    end_tolerance = OPENING_EDGE_END_TOL if opening.get("edge_axis") else OPENING_END_TOL
    opening_interval = (
        min(_project(opening["start"], axis), _project(opening["end"], axis)),
        max(_project(opening["start"], axis), _project(opening["end"], axis)),
    )
    left_candidates = []
    right_candidates = []
    for index, payload in enumerate(payloads):
        if not _same_direction(payload["direction"], axis):
            continue
        offset_delta = abs(float(payload["line_offset"]) - track_offset)
        if offset_delta > OPENING_TRACK_TOL:
            continue
        interval = (
            min(_project(payload["start"], axis), _project(payload["end"], axis)),
            max(_project(payload["start"], axis), _project(payload["end"], axis)),
        )
        max_projection, max_point = _endpoint_projection(payload, axis, use_max=True)
        min_projection, min_point = _endpoint_projection(payload, axis, use_max=False)
        if max_projection <= opening_interval[1] + end_tolerance:
            left_gap = max(0.0, opening_interval[0] - max_projection)
            left_candidates.append((left_gap, offset_delta, -interval[1], index, payload, max_projection))
        if min_projection >= opening_interval[0] - end_tolerance:
            right_gap = max(0.0, min_projection - opening_interval[1])
            right_candidates.append((right_gap, offset_delta, interval[0], index, payload, min_projection))
    if not left_candidates or not right_candidates:
        return None

    left_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    right_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    left_gap, _left_offset, _left_axis, left_index, left_payload, left_projection = left_candidates[0]
    right_gap, _right_offset, _right_axis, right_index, right_payload, right_projection = right_candidates[0]
    if left_index == right_index:
        return None
    gap = right_projection - left_projection
    if gap <= DIRECTION_TOL:
        return None
    opening_span = opening_interval[1] - opening_interval[0]
    if gap > max(OPENING_MAX_BRIDGE_SPAN, opening_span + left_gap + right_gap + end_tolerance):
        return None
    if left_gap > end_tolerance and right_gap > end_tolerance:
        return None
    return left_index, right_index, left_payload, right_payload


def bridge_centerlines_from_openings(centerlines, openings):
    payloads = []
    for index, line in enumerate(centerlines):
        payload = _line_payload(line)
        if payload is None:
            continue
        payload["source_index"] = index
        payload["thickness"] = round(float(line.get("thickness", 0.0)), 3)
        payloads.append(payload)
    if not payloads:
        return []

    used_indices = set()
    merged_lines = []
    opening_candidates = _opening_bands(openings)
    opening_candidates.extend(_opening_axes_from_edge_segments(payloads, openings))
    opening_candidates.extend(_opening_axes_from_wall_caps(payloads, openings))
    if not opening_candidates:
        opening_candidates = _opening_segments(openings)
    for opening in opening_candidates:
        candidate = _opening_merge_candidate(opening, payloads)
        if candidate is None:
            continue
        _left_index, _right_index, left_payload, right_payload = candidate
        if left_payload["source_index"] in used_indices or right_payload["source_index"] in used_indices:
            continue
        merged_lines.append(_merge_centerline_group([left_payload, right_payload]))
        used_indices.add(left_payload["source_index"])
        used_indices.add(right_payload["source_index"])

    result = []
    for index, line in enumerate(centerlines):
        if index in used_indices:
            continue
        result.append(line)
    result.extend(merged_lines)
    return merge_collinear_centerlines(result)


def bridge_centerlines_across_openings(centerlines, openings):
    payloads = []
    for line in centerlines:
        payload = _line_payload(line)
        if payload is None:
            continue
        payload["thickness"] = round(float(line.get("thickness", 0.0)), 3)
        payloads.append(payload)
    if not payloads:
        return []

    opening_segments = _opening_segments(openings)
    ordered = sorted(payloads, key=lambda item: (_direction_bucket(item["direction"]), item["line_offset"]))
    tracks = []
    current_track = [ordered[0]]
    for payload in ordered[1:]:
        previous = current_track[-1]
        if _same_centerline_track(previous, payload):
            current_track.append(payload)
            continue
        tracks.append(current_track)
        current_track = [payload]
    tracks.append(current_track)

    bridged = []
    for track in tracks:
        axis_ordered = sorted(track, key=lambda item: _axis_interval(item)[0])
        current = [axis_ordered[0]]
        for payload in axis_ordered[1:]:
            previous = current[-1]
            prev0, prev1 = _axis_interval(previous)
            cur0, cur1 = _axis_interval(payload)
            axis_gap = max(cur0 - prev1, prev0 - cur1, 0.0)
            if _similar_centerline_thickness(previous, payload) and axis_gap <= CENTERLINE_CONNECT_TOL:
                current.append(payload)
                continue
            if _opening_bridge_exists(previous, payload, opening_segments):
                current.append(payload)
                continue
            bridged.append(_merge_centerline_group(current))
            current = [payload]
        bridged.append(_merge_centerline_group(current))
    return bridged


def merge_connected_collinear_lines(lines):
    payloads = [payload for payload in (_line_payload(line) for line in lines) if payload is not None]
    if not payloads:
        return []
    ordered = sorted(
        payloads,
        key=lambda item: (tuple(item["direction"]), item["line_offset"], _axis_interval(item)[0]),
    )
    merged = []
    current = [ordered[0]]
    for payload in ordered[1:]:
        previous = current[-1]
        same_track = _same_direction(previous["direction"], payload["direction"]) and abs(
            float(previous["line_offset"]) - float(payload["line_offset"])
        ) <= RAW_LINE_OFFSET_TOL
        if same_track:
            previous_end = previous["end"] if _axis_interval(previous)[1] >= _axis_interval(previous)[0] else previous["start"]
            payload_start = payload["start"] if _axis_interval(payload)[0] <= _axis_interval(payload)[1] else payload["end"]
            if _point_equal(previous_end, payload_start):
                current.append(payload)
                continue
            prev0, prev1 = _axis_interval(previous)
            cur0, cur1 = _axis_interval(payload)
            if max(cur0 - prev1, prev0 - cur1, 0.0) <= RAW_LINE_CONNECT_TOL:
                current.append(payload)
                continue
        merged.append(_merge_payload_group(current))
        current = [payload]
    merged.append(_merge_payload_group(current))
    return [item for item in merged if item is not None]


def merge_collinear_centerlines(lines):
    payloads = []
    for line in lines:
        payload = _line_payload(line)
        if payload is None:
            continue
        payload["thickness"] = round(float(line.get("thickness", 0.0)), 3)
        payloads.append(payload)
    if not payloads:
        return []

    ordered = sorted(payloads, key=lambda item: (_direction_bucket(item["direction"]), item["line_offset"]))
    tracks = []
    current_track = [ordered[0]]
    for payload in ordered[1:]:
        previous = current_track[-1]
        if _same_centerline_track(previous, payload):
            current_track.append(payload)
            continue
        tracks.append(current_track)
        current_track = [payload]
    tracks.append(current_track)

    merged = []
    for track in tracks:
        axis_ordered = sorted(track, key=lambda item: _axis_interval(item)[0])
        current = [axis_ordered[0]]
        for payload in axis_ordered[1:]:
            previous = current[-1]
            if _similar_centerline_thickness(previous, payload):
                prev0, prev1 = _axis_interval(previous)
                cur0, cur1 = _axis_interval(payload)
                if max(cur0 - prev1, prev0 - cur1, 0.0) <= CENTERLINE_CONNECT_TOL:
                    current.append(payload)
                    continue
            merged.append(_merge_centerline_group(current))
            current = [payload]
        merged.append(_merge_centerline_group(current))
    return merged


def _match_score(seed, candidate):
    if not _same_direction(seed["direction"], candidate["direction"]):
        return None
    if _interval_overlap(_axis_interval(seed), _axis_interval(candidate)) <= DIRECTION_TOL:
        return None
    offset = float(candidate["line_offset"]) - float(seed["line_offset"])
    distance = abs(offset)
    if distance < MIN_MATCH_DISTANCE or distance > MAX_MATCH_DISTANCE:
        return None
    if abs(offset) <= DIRECTION_TOL:
        return None
    side = 1 if offset > 0.0 else -1
    return side, round(distance, 3)


def _group_candidates_by_distance(seed, candidates):
    grouped = {}
    for index, candidate in candidates:
        score = _match_score(seed, candidate)
        if score is None:
            continue
        side, distance = score
        key = (side, round(distance / GAP_GROUP_TOL) * GAP_GROUP_TOL)
        grouped.setdefault(key, []).append((index, candidate))
    return grouped


def _group_quality(seed, grouped_members):
    seed_interval = _axis_interval(seed)
    if not grouped_members:
        return (-1.0, -1.0, float("inf"))
    overlap = 0.0
    member_total_length = 0.0
    for _index, member in grouped_members:
        member_total_length += float(member["length"])
        overlap += max(0.0, _interval_overlap(seed_interval, _axis_interval(member)))
    distance = abs(float(grouped_members[0][1]["line_offset"]) - float(seed["line_offset"]))
    return (round(overlap, 3), round(member_total_length, 3), round(distance, 3))


def _build_wall_from_seed(seed, members):
    axis = seed["direction"]
    normal = _normal(axis)
    seed_start_proj, seed_end_proj = _axis_interval(seed)
    member_start = min(_axis_interval(item)[0] for item in members)
    member_end = max(_axis_interval(item)[1] for item in members)
    start_proj = max(seed_start_proj, member_start)
    end_proj = min(seed_end_proj, member_end)
    if end_proj - start_proj <= DIRECTION_TOL:
        return None
    opposite_offset = sum(float(item["line_offset"]) for item in members) / float(len(members))
    thickness = abs(float(seed["line_offset"]) - opposite_offset)
    center_offset = (float(seed["line_offset"]) + opposite_offset) / 2.0
    start = [
        round(axis[0] * start_proj + normal[0] * center_offset, 3),
        round(axis[1] * start_proj + normal[1] * center_offset, 3),
    ]
    end = [
        round(axis[0] * end_proj + normal[0] * center_offset, 3),
        round(axis[1] * end_proj + normal[1] * center_offset, 3),
    ]
    center = [round((start[0] + end[0]) / 2.0, 3), round((start[1] + end[1]) / 2.0, 3)]
    return {
        "center": center,
        "length": round(_line_length(start, end), 3),
        "thickness": round(thickness, 3),
        "direction": axis,
        "start": start,
        "end": end,
    }


def _wall_key(wall):
    return (
        round(float(wall["center"][0]), 1),
        round(float(wall["center"][1]), 1),
        round(float(wall["length"]), 1),
        round(float(wall["thickness"]), 1),
        tuple(_normalize_direction(wall["direction"])),
    )


def analyze_wall_geometries(layout_geometry):
    merged_lines = merge_connected_collinear_lines(layout_geometry.get("wall_lines", []))
    ordered_indices = sorted(range(len(merged_lines)), key=lambda idx: (-float(merged_lines[idx]["length"]), idx))
    used = set()
    walls = []
    seen_walls = set()
    reasons = {}
    for idx in ordered_indices:
        if idx in used:
            reasons[idx] = "already_consumed"
            continue
        seed = merged_lines[idx]
        candidates = [(jdx, merged_lines[jdx]) for jdx in range(len(merged_lines)) if jdx != idx and jdx not in used]
        grouped = _group_candidates_by_distance(seed, candidates)
        if not grouped:
            reasons[idx] = "no_parallel_within_300"
            continue
        best_key = max(
            grouped.keys(),
            key=lambda item: (
                _group_quality(seed, grouped[item])[0],
                _group_quality(seed, grouped[item])[1],
                -_group_quality(seed, grouped[item])[2],
            ),
        )
        members = [item[1] for item in grouped[best_key]]
        if not members:
            reasons[idx] = "no_members_after_grouping"
            continue
        wall = _build_wall_from_seed(seed, members)
        if wall is None:
            reasons[idx] = "no_common_envelope"
            continue
        wall_key = _wall_key(wall)
        if wall_key in seen_walls:
            reasons[idx] = "duplicate_wall"
            continue
        seen_walls.add(wall_key)
        wall["seed_index"] = idx
        wall["member_indices"] = [member_index for member_index, _member in grouped[best_key]]
        walls.append(wall)
        used.add(idx)
        for member_index, _member in grouped[best_key]:
            used.add(member_index)
            reasons[member_index] = "consumed_as_parallel_member"

    unmatched = []
    for idx, line in enumerate(merged_lines):
        if idx in used:
            continue
        unmatched.append({"index": idx, "reason": reasons.get(idx, "unused"), "line": line})

    return {
        "merged_lines": merged_lines,
        "walls": walls,
        "openings": [],
        "used_indices": used,
        "unmatched_lines": unmatched,
    }


def extract_wall_geometries(layout_geometry):
    analysis = analyze_wall_geometries(layout_geometry)
    walls = []
    for wall in analysis["walls"]:
        payload = dict(wall)
        payload.pop("seed_index", None)
        payload.pop("member_indices", None)
        walls.append(payload)

    openings = []
    for line in layout_geometry.get("door_window_lines", []):
        openings.append({"kind": "line", "start": line["start"], "end": line["end"]})
    for poly in layout_geometry.get("door_window_polylines", []):
        openings.append(
            {
                "kind": "polyline",
                "points": poly.get("points", []),
                "closed": bool(poly.get("closed", False)),
            }
        )

    return walls, openings


def build_wall_centerlines(walls, openings):
    centerlines = [
        {
            "start": [round(float(wall["start"][0]), 3), round(float(wall["start"][1]), 3)],
            "end": [round(float(wall["end"][0]), 3), round(float(wall["end"][1]), 3)],
            "thickness": round(float(wall["thickness"]), 3),
            "direction": _normalize_direction(wall["direction"]),
        }
        for wall in walls
    ]
    current = merge_collinear_centerlines(centerlines)
    previous_signature = None
    for _ in range(OPENING_BRIDGE_MAX_ITERATIONS):
        signature = tuple(
            (
                round(float(line["start"][0]), 3),
                round(float(line["start"][1]), 3),
                round(float(line["end"][0]), 3),
                round(float(line["end"][1]), 3),
                round(float(line.get("thickness", 0.0)), 3),
            )
            for line in current
        )
        if signature == previous_signature:
            break
        previous_signature = signature
        combined = bridge_centerlines_from_openings(current, openings)
        bridged = bridge_centerlines_across_openings(combined, openings)
        current = merge_collinear_centerlines(bridged)
    return current
