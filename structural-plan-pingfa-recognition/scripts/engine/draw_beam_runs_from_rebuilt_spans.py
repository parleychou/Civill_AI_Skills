from __future__ import annotations

import io
import json
import math
import sys

try:
    from pyautocad import APoint, Autocad, aDouble
except Exception:
    APoint = None
    Autocad = None
    aDouble = None

from pingfa_config import activate_main_doc, clear_layer, ensure_layer, load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

RUN_LAYER = "beam_run_auto"
RUN_ID_LAYER = "beam_run_id_auto"
RUN_COLOR = 2
RUN_ID_COLOR = 2
WIDTH = 50.0
TEXT_HEIGHT = 180.0
EXTEND_MAX_DIST = 2200.0
EXTEND_AXIS_TOL = 260.0
INTERSECTION_TOL = 180.0
EXACT_SUPPORT_TOL = 5.0
NEAR_SUPPORT_SNAP_TOL = 260.0
SUPPORT_BACKTRACK_TOL = 320.0
MATCH_OVERRIDE_MAX_DIST = 2600.0


def vec(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return (b[0] - a[0], b[1] - a[1])


def dot(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1]


def norm(v: tuple[float, float]) -> float:
    return math.hypot(v[0], v[1])


def unit(v: tuple[float, float]) -> tuple[float, float]:
    length = norm(v)
    if length <= 1e-9:
        return (1.0, 0.0)
    return (v[0] / length, v[1] / length)


def midpoint(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)


def point_line_distance(point: tuple[float, float], origin: tuple[float, float], direction: tuple[float, float]) -> float:
    dx = point[0] - origin[0]
    dy = point[1] - origin[1]
    return abs(dx * direction[1] - dy * direction[0])


def line_intersection(
    p: tuple[float, float],
    r: tuple[float, float],
    q: tuple[float, float],
    s: tuple[float, float],
) -> tuple[float, float, float] | None:
    denom = r[0] * s[1] - r[1] * s[0]
    if abs(denom) <= 1e-6:
        return None
    qp = (q[0] - p[0], q[1] - p[1])
    t = (qp[0] * s[1] - qp[1] * s[0]) / denom
    u = (qp[0] * r[1] - qp[1] * r[0]) / denom
    return (p[0] + t * r[0], p[1] + t * r[1], u)


def point_to_segment_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> tuple[float, float]:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-9:
        return norm(vec(point, start)), 0.0
    t = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / seg_len_sq
    proj = (start[0] + t * dx, start[1] + t * dy)
    return norm(vec(point, proj)), t


def normalize_rotation_rad(angle_deg: float) -> float:
    deg = angle_deg % 360.0
    if 90.0 < deg <= 270.0:
        deg = (deg + 180.0) % 360.0
    return math.radians(deg)


def point_in_bbox(point: tuple[float, float], bbox: list[float], pad: float = 450.0) -> bool:
    return bbox[0] - pad <= point[0] <= bbox[2] + pad and bbox[1] - pad <= point[1] <= bbox[3] + pad


def support_point(column: dict) -> tuple[float, float]:
    support = column.get("beam_support_point", {})
    point = support.get("point", column.get("center", [0.0, 0.0]))
    return float(point[0]), float(point[1])


def column_center(column: dict) -> tuple[float, float]:
    point = column.get("center", [0.0, 0.0])
    return float(point[0]), float(point[1])


def clamp_point_to_bbox(point: tuple[float, float], bbox: list[float], margin: float = 1.0) -> tuple[float, float]:
    x0, y0, x1, y1 = [float(v) for v in bbox]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    lo_x, hi_x = x0 + margin, x1 - margin
    lo_y, hi_y = y0 + margin, y1 - margin
    if lo_x > hi_x:
        lo_x = hi_x = (x0 + x1) * 0.5
    if lo_y > hi_y:
        lo_y = hi_y = (y0 + y1) * 0.5
    return (min(max(float(point[0]), lo_x), hi_x), min(max(float(point[1]), lo_y), hi_y))


def column_support_target(column: dict, point: tuple[float, float]) -> tuple[float, float]:
    bbox = column.get("bbox") or []
    support = support_point(column)
    if len(bbox) != 4:
        return support
    if point_in_bbox(point, bbox, pad=0.0):
        return clamp_point_to_bbox(point, bbox)
    if point_in_bbox(support, bbox, pad=0.0):
        return clamp_point_to_bbox(support, bbox)
    return clamp_point_to_bbox(column_center(column), bbox)


def beam_depth(item: dict | None, default: float = 0.0) -> float:
    if not item:
        return default
    section = item.get("section") or []
    if len(section) >= 2:
        try:
            return float(section[1])
        except Exception:
            return default
    return default


def point_has_beam_support(
    point: tuple[float, float],
    seg_id: str,
    centerlines: dict[str, dict],
    min_support_depth: float = 0.0,
    assignment_by_id: dict[str, dict] | None = None,
    candidate_ids: list[str] | None = None,
) -> bool:
    ids = candidate_ids if candidate_ids is not None else list(centerlines.keys())
    for other_id in ids:
        if other_id == seg_id:
            continue
        other = centerlines.get(other_id)
        if not other:
            continue
        if beam_depth((assignment_by_id or {}).get(other_id), beam_depth(other, 0.0)) + 1e-6 < min_support_depth:
            continue
        dist, t = point_to_segment_distance(point, tuple(other["start"]), tuple(other["end"]))
        if dist <= EXACT_SUPPORT_TOL and -0.08 <= t <= 1.08:
            return True
    return False


def snap_nearby_beam_support(
    point: tuple[float, float],
    seg_id: str,
    centerlines: dict[str, dict],
    min_support_depth: float = 0.0,
    assignment_by_id: dict[str, dict] | None = None,
    candidate_ids: list[str] | None = None,
) -> tuple[float, float] | None:
    ids = candidate_ids if candidate_ids is not None else list(centerlines.keys())
    best = None
    for other_id in ids:
        if other_id == seg_id:
            continue
        other = centerlines.get(other_id)
        if not other:
            continue
        if beam_depth((assignment_by_id or {}).get(other_id), beam_depth(other, 0.0)) + 1e-6 < min_support_depth:
            continue
        os_, oe_ = tuple(other["start"]), tuple(other["end"])
        dist, t = point_to_segment_distance(point, os_, oe_)
        if dist > NEAR_SUPPORT_SNAP_TOL or not (-0.08 <= t <= 1.08):
            continue
        proj = (os_[0] + (oe_[0] - os_[0]) * t, os_[1] + (oe_[1] - os_[1]) * t)
        score = (dist, abs(t - 0.5))
        if best is None or score < best[0]:
            best = (score, proj)
    return best[1] if best is not None else None


def extend_endpoint_to_support(
    point: tuple[float, float],
    other_point: tuple[float, float],
    seg: dict,
    columns: list[dict],
    centerlines: dict[str, dict],
    seg_id: str,
    min_support_depth: float = 0.0,
    assignment_by_id: dict[str, dict] | None = None,
) -> tuple[float, float]:
    direction = unit(vec(other_point, point))
    best_column = None
    best_beam = None

    for col in columns:
        bbox = col.get("bbox") or []
        if len(bbox) == 4 and point_in_bbox(point, bbox, pad=450.0):
            return column_support_target(col, point)

    if point_has_beam_support(point, seg_id, centerlines, min_support_depth, assignment_by_id):
        return point
    nearby_support = snap_nearby_beam_support(point, seg_id, centerlines, min_support_depth, assignment_by_id)
    if nearby_support is not None:
        return nearby_support

    for col in columns:
        bbox = col.get("bbox") or []
        if len(bbox) != 4:
            continue
        sx, sy = support_point(col)
        forward = dot((sx - point[0], sy - point[1]), direction)
        if forward < -SUPPORT_BACKTRACK_TOL or forward > EXTEND_MAX_DIST:
            continue
        lateral = point_line_distance((sx, sy), point, direction)
        if lateral > EXTEND_AXIS_TOL:
            continue
        score = (0 if forward >= 0.0 else 1, abs(forward), lateral)
        if best_column is None or score < best_column[0]:
            best_column = (score, column_support_target(col, point))

    for other_id, other in centerlines.items():
        if other_id == seg_id:
            continue
        if beam_depth((assignment_by_id or {}).get(other_id), 0.0) + 1e-6 < min_support_depth:
            continue
        os_, oe_ = tuple(other["start"]), tuple(other["end"])
        odir = vec(os_, oe_)
        hit = line_intersection(point, direction, os_, odir)
        if hit is None:
            continue
        ix, iy, other_u = hit
        if not (-0.08 <= other_u <= 1.08):
            continue
        forward = dot((ix - point[0], iy - point[1]), direction)
        if forward < -SUPPORT_BACKTRACK_TOL or forward > EXTEND_MAX_DIST:
            continue
        if point_line_distance((ix, iy), os_, unit(odir)) > INTERSECTION_TOL:
            continue
        score = (0 if forward >= 0.0 else 1, abs(forward), abs(other_u - 0.5))
        if best_beam is None or score < best_beam[0]:
            best_beam = (score, (ix, iy))

    if best_column is not None:
        return best_column[1]
    if best_beam is not None:
        return best_beam[1]
    return point


def section_depth(item: dict) -> float:
    return beam_depth(item, 0.0)


def beam_role(item: dict) -> str:
    return str(item.get("role") or "").strip().lower()


def maybe_apply_match_override(
    seg_id: str,
    source_start: tuple[float, float],
    source_end: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
    match_overrides: dict[str, dict],
) -> tuple[tuple[float, float], tuple[float, float]]:
    match = match_overrides.get(seg_id)
    if not match:
        return start, end
    draw_start = match.get("draw_start")
    draw_end = match.get("draw_end")
    if not (isinstance(draw_start, list) and len(draw_start) >= 2 and isinstance(draw_end, list) and len(draw_end) >= 2):
        return start, end
    new_start = (float(draw_start[0]), float(draw_start[1]))
    new_end = (float(draw_end[0]), float(draw_end[1]))
    if norm(vec(source_start, new_start)) > MATCH_OVERRIDE_MAX_DIST:
        new_start = start
    if norm(vec(source_end, new_end)) > MATCH_OVERRIDE_MAX_DIST:
        new_end = end
    return new_start, new_end


def intersect_support_point(
    point: tuple[float, float],
    other_point: tuple[float, float],
    seg_id: str,
    centerlines: dict[str, dict],
    candidate_ids: list[str],
    min_support_depth: float = 0.0,
    assignment_by_id: dict[str, dict] | None = None,
) -> tuple[float, float] | None:
    if point_has_beam_support(point, seg_id, centerlines, min_support_depth, assignment_by_id, candidate_ids):
        return point
    direction = unit(vec(other_point, point))
    best = None
    for other_id in candidate_ids:
        if other_id == seg_id:
            continue
        other = centerlines.get(other_id)
        if not other:
            continue
        if beam_depth((assignment_by_id or {}).get(other_id), beam_depth(other, 0.0)) + 1e-6 < min_support_depth:
            continue
        os_, oe_ = tuple(other["start"]), tuple(other["end"])
        odir = vec(os_, oe_)
        hit = line_intersection(point, direction, os_, odir)
        if hit is None:
            continue
        ix, iy, other_u = hit
        if not (-0.08 <= other_u <= 1.08):
            continue
        forward = dot((ix - point[0], iy - point[1]), direction)
        if forward < -SUPPORT_BACKTRACK_TOL or forward > EXTEND_MAX_DIST:
            continue
        if point_line_distance((ix, iy), os_, unit(odir)) > INTERSECTION_TOL:
            continue
        score = (0 if forward >= 0.0 else 1, abs(forward), abs(other_u - 0.5))
        if best is None or score < best[0]:
            best = (score, (ix, iy))
    return best[1] if best is not None else None


def main(config_path: str | None = None) -> int:
    if Autocad is None or APoint is None or aDouble is None:
        raise RuntimeError("缺少 pyautocad 依赖，无法连接 AutoCAD")
    cfg = load_config(config_path)
    centerlines = {
        item["id"]: item
        for item in json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8")).get("centerlines", [])
    }
    assignments = list(json.loads(out_path(cfg, "beam_span_rule_rebuild_result.json").read_text(encoding="utf-8")).get("segments", []))
    columns = list(json.loads(out_path(cfg, "column_index_for_beams.json").read_text(encoding="utf-8")).get("columns", []))

    run_match_path = out_path(cfg, "beam_run_match_result.json")
    match_overrides = {}
    if run_match_path.exists():
        data = json.loads(run_match_path.read_text(encoding="utf-8"))
        match_overrides = {it["segment_id"]: it for it in data.get("segment_runs", []) if it.get("segment_id")}

    result_json = out_path(cfg, "beam_run_rebuild_result.json")

    acad = Autocad(create_if_not_exists=False)
    doc = activate_main_doc(acad, cfg)

    ensure_layer(doc, RUN_LAYER, RUN_COLOR)
    ensure_layer(doc, RUN_ID_LAYER, RUN_ID_COLOR)
    clear_layer(doc, RUN_LAYER)
    clear_layer(doc, RUN_ID_LAYER)

    assignment_by_id = {item.get("segment_id"): item for item in assignments}
    main_ids = [
        item["segment_id"]
        for item in sorted(assignments, key=lambda x: -section_depth(x))
        if beam_role(item) == "main" and item.get("segment_id") in centerlines
    ]
    secondary_ids = [
        item["segment_id"]
        for item in sorted(assignments, key=lambda x: -section_depth(x))
        if beam_role(item) != "main" and item.get("segment_id") in centerlines
    ]

    raw_items = []
    for item in assignments:
        seg_id = item.get("segment_id")
        seg = centerlines.get(seg_id)
        if not seg:
            continue
        start = tuple(seg["start"])
        end = tuple(seg["end"])
        role = beam_role(item)
        current_depth = section_depth(item)
        start = extend_endpoint_to_support(start, end, seg, columns, centerlines, seg_id, current_depth, assignment_by_id)
        end = extend_endpoint_to_support(end, start, seg, columns, centerlines, seg_id, current_depth, assignment_by_id)
        if role != "main":
            hit_s = intersect_support_point(start, end, seg_id, centerlines, main_ids, current_depth, assignment_by_id)
            if hit_s is None:
                hit_s = intersect_support_point(start, end, seg_id, centerlines, secondary_ids, current_depth, assignment_by_id)
            if hit_s is not None:
                start = hit_s
            hit_e = intersect_support_point(end, start, seg_id, centerlines, main_ids, current_depth, assignment_by_id)
            if hit_e is None:
                hit_e = intersect_support_point(end, start, seg_id, centerlines, secondary_ids, current_depth, assignment_by_id)
            if hit_e is not None:
                end = hit_e
        start, end = maybe_apply_match_override(seg_id, tuple(seg["start"]), tuple(seg["end"]), start, end, match_overrides)
        raw_items.append(
            {
                "segment_id": seg_id,
                "assigned_mark": item.get("assigned_mark") or seg_id,
                "label": item.get("assigned_mark") or seg_id,
                "start": [round(start[0], 2), round(start[1], 2)],
                "end": [round(end[0], 2), round(end[1], 2)],
                "draw_start": [round(start[0], 2), round(start[1], 2)],
                "draw_end": [round(end[0], 2), round(end[1], 2)],
                "source_centerline_start": list(seg["start"]),
                "source_centerline_end": list(seg["end"]),
            }
        )

    drawn = 0
    for item in raw_items:
        seg = centerlines[item["segment_id"]]
        s, e = tuple(item["start"]), tuple(item["end"])
        pline = doc.ModelSpace.AddLightWeightPolyline(aDouble(s[0], s[1], e[0], e[1]))
        pline.Layer = RUN_LAYER
        try:
            pline.ConstantWidth = WIDTH
        except Exception:
            pass
        mx, my = midpoint(s, e)
        txt = doc.ModelSpace.AddText(item["assigned_mark"], APoint(mx, my, 0), TEXT_HEIGHT)
        txt.Layer = RUN_ID_LAYER
        try:
            txt.Rotation = normalize_rotation_rad(float(seg.get("angle_deg", 0.0)))
        except Exception:
            pass
        drawn += 1

    result_json.write_text(
        json.dumps(
            {
                "document": doc.Name,
                "segment_count": len(assignments),
                "drawn_run_count": drawn,
                "items": raw_items,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print("document:", doc.Name)
    print("drawn_run_count:", drawn)
    print("json:", result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
