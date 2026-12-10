# -*- coding: utf-8 -*-
import math

from floor_alignment import compute_axis_alignment_translation, translate_point


DEFAULT_COLUMN_MATCH_TOL = 50.0


def _column_distance(first, second):
    return math.hypot(float(first["center"][0]) - float(second["center"][0]), float(first["center"][1]) - float(second["center"][1]))


def _column_bbox(column):
    outline = column.get("outline") or []
    if outline:
        xs = [float(point[0]) for point in outline]
        ys = [float(point[1]) for point in outline]
        return (min(xs), min(ys), max(xs), max(ys))
    center = column.get("actual_center") or column.get("center") or [0.0, 0.0]
    width = float(column.get("width") or 0.0) * 0.5
    height = float(column.get("height") or 0.0) * 0.5
    return (
        float(center[0]) - width,
        float(center[1]) - height,
        float(center[0]) + width,
        float(center[1]) + height,
    )


def _bbox_overlap_area(first_bbox, second_bbox):
    overlap_x = min(float(first_bbox[2]), float(second_bbox[2])) - max(float(first_bbox[0]), float(second_bbox[0]))
    overlap_y = min(float(first_bbox[3]), float(second_bbox[3])) - max(float(first_bbox[1]), float(second_bbox[1]))
    if overlap_x <= 0.0 or overlap_y <= 0.0:
        return 0.0
    return overlap_x * overlap_y


def _columns_match(lower_column, current_column, match_tol):
    if _column_distance(lower_column, current_column) <= float(match_tol):
        return True
    return _bbox_overlap_area(_column_bbox(lower_column), _column_bbox(current_column)) > 1.0


def _clone_column(column, inherited_from_floor):
    cloned = dict(column)
    if column.get("outline"):
        cloned["outline"] = [[round(float(point[0]), 3), round(float(point[1]), 3)] for point in column["outline"]]
    cloned["center"] = [round(float(column["center"][0]), 3), round(float(column["center"][1]), 3)]
    cloned["actual_center"] = list(cloned["center"])
    cloned["ecc_x"] = 0.0
    cloned["ecc_y"] = 0.0
    cloned["inherited_column"] = True
    cloned["inherited_from_floor"] = inherited_from_floor
    return cloned


def _renumber_columns(columns):
    renumbered = []
    for index, column in enumerate(columns, start=1):
        payload = dict(column)
        payload["id"] = f"C{index:03d}"
        renumbered.append(payload)
    return renumbered


def _transform_column(column, transform):
    payload = dict(column)
    payload["center"] = translate_point(column["center"], transform)
    if column.get("actual_center"):
        payload["actual_center"] = translate_point(column["actual_center"], transform)
    if column.get("outline"):
        payload["outline"] = [translate_point(point, transform) for point in column["outline"]]
    return payload


def _align_current_column_to_lower_center(current_column, lower_column, lower_floor_name):
    payload = dict(current_column)
    actual_center = list(current_column.get("actual_center") or current_column.get("center") or [0.0, 0.0])
    model_center = [round(float(lower_column["center"][0]), 3), round(float(lower_column["center"][1]), 3)]
    payload["center"] = model_center
    payload["actual_center"] = [round(float(actual_center[0]), 3), round(float(actual_center[1]), 3)]
    payload["ecc_x"] = round(float(actual_center[0]) - float(model_center[0]), 3)
    payload["ecc_y"] = round(float(actual_center[1]) - float(model_center[1]), 3)
    payload["aligned_to_lower_floor"] = lower_floor_name
    return payload


def propagate_columns_upward(floor_items, match_tol=DEFAULT_COLUMN_MATCH_TOL):
    propagated = []
    previous_columns = []
    previous_floor_name = None
    previous_axes = []
    for item in floor_items:
        floor_name = item["floor_name"]
        columns = [dict(column) for column in item["columns"]]
        axes = list(item.get("axes", []) or [])
        merged = list(columns)
        if previous_columns and previous_axes and axes:
            lower_to_current = compute_axis_alignment_translation(axes, previous_axes)
            comparable_previous = [_transform_column(column, lower_to_current) for column in previous_columns]
        else:
            comparable_previous = [dict(column) for column in previous_columns]
        matched_lower_indexes = set()
        aligned_columns = []
        for current in merged:
            matched_index = None
            matched_lower = None
            for index, lower_column in enumerate(comparable_previous):
                if index in matched_lower_indexes:
                    continue
                if not _columns_match(lower_column, current, match_tol):
                    continue
                matched_index = index
                matched_lower = lower_column
                break
            if matched_lower is None:
                aligned_columns.append(dict(current))
                continue
            matched_lower_indexes.add(matched_index)
            aligned_columns.append(_align_current_column_to_lower_center(current, matched_lower, previous_floor_name))
        merged = aligned_columns
        for index, lower_column in enumerate(comparable_previous):
            if index in matched_lower_indexes:
                continue
            merged.append(_clone_column(lower_column, previous_floor_name))
        merged.sort(key=lambda column: (round(float(column["center"][0]), 3), round(float(column["center"][1]), 3)))
        propagated.append(
            {
                "floor_name": floor_name,
                "columns": _renumber_columns(merged),
                "inherited_count": max(0, len(merged) - len(columns)),
            }
        )
        previous_columns = propagated[-1]["columns"]
        previous_floor_name = floor_name
        previous_axes = axes
    return propagated
