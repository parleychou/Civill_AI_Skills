# -*- coding: utf-8 -*-
import math
import os
import sys

try:
    from pyautocad import APoint, Autocad, aDouble
except ImportError:
    APoint = Autocad = aDouble = None
try:
    from comtypes.client import GetBestInterface
except Exception:
    GetBestInterface = None


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from cad_axes_columns import (
    build_axis_boundary_polygon,
    detect_column_rectangles,
    detect_columns_from_polylines,
    polyline_to_segments,
    detect_regions_from_lines,
    detect_regions_from_polylines,
    normalize_axis_segments,
)
from project_config import normalize_layer_config, strip_layer_prefix


TARGET_DWG_NAME = os.environ.get("PLAN_TARGET_DWG_NAME", "2F2")
AXIS_LAYER = "通-轴网-轴线"
COLUMN_LAYER = "建-结构-钢砼"
BASE_LOOK_LINE_LAYERS = {"建-看线-平剖面", "建-看线1", "建-看线-楼板开洞"}
ROOF_LOOK_LINE_LAYERS = {"建-看线3"}
LOOK_LINE_LAYERS = BASE_LOOK_LINE_LAYERS | ROOF_LOOK_LINE_LAYERS
OPENING_LAYER = "建-看线-楼板开洞"
STAIR_LAYER = "楼梯间轮廓线"
WALL_LAYERS = {"建-结构-气体", "建-结构-砌体"}
DOOR_WINDOW_LAYER = "建-饰材-平面门窗"

OUTPUT_LAYERS = {
    "boundary": {"name": "project_boundary_auto", "color": 3},
    "axis": {"name": "grid_axis_auto", "color": 5},
    "axis_id": {"name": "grid_axis_id_auto", "color": 5},
    "column_outline": {"name": "column_outline_auto", "color": 1},
    "column_mark": {"name": "column_mark_auto", "color": 1},
    "column_id": {"name": "column_id_auto", "color": 2},
}


def ensure_layer(doc, layer_name, color):
    for layer in doc.Layers:
        try:
            if layer.Name != layer_name:
                continue
        except Exception:
            continue
        try:
            layer.color = color
        except Exception:
            pass
        return layer
    layer = doc.Layers.Add(layer_name)
    try:
        layer.color = color
    except Exception:
        pass
    return layer


def clear_layers(doc, layer_names):
    model = doc.ModelSpace
    entities = []
    for idx in range(model.Count):
        try:
            entities.append(model.Item(idx))
        except Exception:
            continue
    removed = 0
    for entity in entities:
        try:
            if getattr(entity, "Layer", "") in layer_names:
                entity.Delete()
                removed += 1
        except Exception:
            continue
    return removed


def _normalize_document_name(name):
    text = str(name or "").strip().lower()
    if not text:
        return ""
    if text.endswith(".dwg"):
        text = text[:-4]
    return text


def is_roof_floor_document(name, roof_floors=None, is_roof=None):
    if is_roof is not None:
        return bool(is_roof)
    normalized = _normalize_document_name(name)
    if roof_floors is not None:
        normalized_roofs = {_normalize_document_name(item) for item in roof_floors if item}
        return normalized in normalized_roofs
    return normalized.startswith("7f") or normalized in {"rf", "r1f", "roof"} or "屋面" in normalized


def resolve_layer_sets(layer_config=None, doc_name="", roof_floors=None, is_roof=None):
    cfg = normalize_layer_config(layer_config)
    roof = is_roof_floor_document(doc_name, roof_floors=roof_floors, is_roof=is_roof)
    axis_layers = set(cfg["axis"])
    column_layers = set(cfg["column"])
    opening_layers = set(cfg["opening"])
    base_look = set(cfg["look_lines"]) | opening_layers
    roof_look = set(cfg["roof_look_lines"])
    active_look = (base_look | roof_look) if roof else base_look
    # Openings must come only from the configured opening layers; look-line layers hold the
    # slab/floor outline and would otherwise swallow the whole plan as one giant hole.
    active_opening = opening_layers
    stair_layers = set(cfg["stair"])
    wall_layers = set(cfg["wall"])
    door_window_layers = set(cfg["door_window"])
    return {
        "is_roof": roof,
        "axis": axis_layers,
        "column": column_layers,
        "active_look": active_look,
        "active_opening": active_opening,
        "opening": opening_layers,
        "stair": stair_layers,
        "wall": wall_layers,
        "door_window": door_window_layers,
        "line_layers": axis_layers | column_layers | stair_layers | door_window_layers | active_look | wall_layers,
        "poly_layers": axis_layers | column_layers | opening_layers | stair_layers | door_window_layers | active_look | wall_layers,
    }


def look_line_layers_for_document(name, layer_config=None, is_roof=None):
    if layer_config is not None or is_roof is not None:
        return resolve_layer_sets(layer_config, doc_name=name, is_roof=is_roof)["active_look"]
    if is_roof_floor_document(name):
        return LOOK_LINE_LAYERS
    return BASE_LOOK_LINE_LAYERS


def opening_layers_for_document(name, layer_config=None, is_roof=None):
    if layer_config is not None or is_roof is not None:
        return resolve_layer_sets(layer_config, doc_name=name, is_roof=is_roof)["active_opening"]
    return {OPENING_LAYER}


def resolve_target_document(acad, target_name):
    normalized_target = _normalize_document_name(target_name)
    active_doc = acad.doc
    if not normalized_target:
        return active_doc
    if _normalize_document_name(getattr(active_doc, "Name", "")) == normalized_target:
        return active_doc
    for doc in acad.app.Documents:
        try:
            if _normalize_document_name(getattr(doc, "Name", "")) == normalized_target:
                doc.Activate()
                return doc
        except Exception:
            continue
    return active_doc


def compose_transform(base, insertion, rotation, scale_x, scale_y):
    return {
        "tx": base["tx"] + insertion[0],
        "ty": base["ty"] + insertion[1],
        "rotation": base["rotation"] + rotation,
        "sx": base["sx"] * scale_x,
        "sy": base["sy"] * scale_y,
    }


def transform_point(point, transform):
    x = float(point[0]) * transform["sx"]
    y = float(point[1]) * transform["sy"]
    angle = transform["rotation"]
    xr = x * math.cos(angle) - y * math.sin(angle)
    yr = x * math.sin(angle) + y * math.cos(angle)
    return [round(xr + transform["tx"], 3), round(yr + transform["ty"], 3)]


def entity_effective_layer(entity_layer, inherited_layer=""):
    layer = str(entity_layer or "")
    parent = str(inherited_layer or "")
    if layer == "0" and parent:
        return strip_layer_prefix(parent)
    return strip_layer_prefix(layer)


def line_payload(entity, transform, effective_layer=None):
    start = transform_point(entity.StartPoint, transform)
    end = transform_point(entity.EndPoint, transform)
    return {"layer": effective_layer or entity.Layer, "start": start, "end": end}


def polyline_points(entity, transform):
    try:
        coords = list(entity.Coordinates)
    except Exception:
        try:
            from comtypes.client import GetBestInterface

            best_entity = GetBestInterface(entity)
            coords = list(best_entity.Coordinates)
        except Exception:
            coords = None
    if coords is None:
        points = []
        vertex_count = int(getattr(entity, "NumberOfVertices", 0) or getattr(entity, "Count", 0) or 0)
        for idx in range(vertex_count):
            points.append(transform_point(entity.Coordinate(idx), transform))
        if points:
            return points
        raise AttributeError("Polyline has no readable coordinate sequence")
    points = []
    step = 2 if entity.ObjectName == "AcDbPolyline" else 3
    for idx in range(0, len(coords), step):
        points.append(transform_point((coords[idx], coords[idx + 1]), transform))
    return points


def polyline_payload(entity, transform, effective_layer=None):
    return {
        "layer": effective_layer or entity.Layer,
        "closed": bool(getattr(entity, "Closed", False)),
        "points": polyline_points(entity, transform),
    }


def arc_to_segments(entity, transform, segment_count=8):
    try:
        center = (float(entity.Center[0]), float(entity.Center[1]))
        radius = float(entity.Radius)
        start_angle = float(entity.StartAngle)
        end_angle = float(entity.EndAngle)
    except Exception:
        return []
    if end_angle <= start_angle:
        end_angle += math.pi * 2.0
    count = max(4, int(segment_count))
    step = (end_angle - start_angle) / float(count)
    points = []
    for idx in range(count + 1):
        angle = start_angle + step * float(idx)
        local_point = (
            center[0] + radius * math.cos(angle),
            center[1] + radius * math.sin(angle),
        )
        points.append(transform_point(local_point, transform))
    segments = []
    for idx in range(len(points) - 1):
        segments.append({"start": points[idx], "end": points[idx + 1]})
    return segments


def block_name(entity):
    for attr in ("EffectiveName", "Name"):
        try:
            value = getattr(entity, attr)
            if value:
                return str(value)
        except Exception:
            continue
    return None


def iter_block_entities(doc, container, transform, raw_lines, raw_polylines, inherited_layer="", layer_sets=None):
    if layer_sets is None:
        line_layers = {AXIS_LAYER, COLUMN_LAYER, STAIR_LAYER, DOOR_WINDOW_LAYER} | LOOK_LINE_LAYERS | WALL_LAYERS
        poly_layers = {AXIS_LAYER, COLUMN_LAYER, OPENING_LAYER, STAIR_LAYER, DOOR_WINDOW_LAYER} | LOOK_LINE_LAYERS | WALL_LAYERS
        door_window_layers = {DOOR_WINDOW_LAYER}
    else:
        line_layers = layer_sets["line_layers"]
        poly_layers = layer_sets["poly_layers"]
        door_window_layers = layer_sets["door_window"]
    count = getattr(container, "Count", 0)
    for idx in range(count):
        try:
            entity = container.Item(idx)
        except Exception:
            continue
        object_name = str(getattr(entity, "ObjectName", "") or "")
        if object_name in {"AcDbZombieEntity", "AcDbProxyEntity", "AcDbOle2Frame", "AcDbRasterImage"}:
            continue
        if GetBestInterface is not None:
            try:
                entity = GetBestInterface(entity)
            except Exception:
                pass
        layer = str(getattr(entity, "Layer", "") or "")
        effective_layer = entity_effective_layer(layer, inherited_layer)
        object_name = str(getattr(entity, "ObjectName", "") or object_name)
        if object_name == "AcDbLine" and effective_layer in line_layers:
            raw_lines.append(line_payload(entity, transform, effective_layer=effective_layer))
            continue
        if object_name in {"AcDbPolyline", "AcDb2dPolyline"} and effective_layer in poly_layers:
            raw_polylines.append(polyline_payload(entity, transform, effective_layer=effective_layer))
            continue
        if object_name == "AcDbArc" and effective_layer in door_window_layers:
            for segment in arc_to_segments(entity, transform):
                raw_lines.append({"layer": effective_layer, "start": segment["start"], "end": segment["end"]})
            continue
        if object_name == "AcDbBlockReference":
            name = block_name(entity)
            if not name:
                continue
            try:
                block = doc.Blocks.Item(name)
            except Exception:
                continue
            insertion = (float(entity.InsertionPoint[0]), float(entity.InsertionPoint[1]))
            rotation = float(getattr(entity, "Rotation", 0.0) or 0.0)
            scale_x = float(getattr(entity, "XScaleFactor", 1.0) or 1.0)
            scale_y = float(getattr(entity, "YScaleFactor", 1.0) or 1.0)
            nested = compose_transform(transform, insertion, rotation, scale_x, scale_y)
            nested_inherited_layer = effective_layer if effective_layer != "0" else inherited_layer
            iter_block_entities(
                doc,
                block,
                nested,
                raw_lines,
                raw_polylines,
                inherited_layer=nested_inherited_layer,
                layer_sets=layer_sets,
            )


def point_in_polygon(point, polygon):
    if len(polygon) < 3:
        return False
    x, y = float(point[0]), float(point[1])
    inside = False
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = float(current[0]), float(current[1])
        x2, y2 = float(previous[0]), float(previous[1])
        if (y1 > y) != (y2 > y):
            intersection_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < intersection_x:
                inside = not inside
        previous = current
    return inside


def filter_columns_to_axis_boundary(columns, axes, offset=2000.0):
    if not axes:
        return columns
    boundary = build_axis_boundary_polygon(axes, offset=offset)
    filtered = [
        column
        for column in columns
        if point_in_polygon(column["center"], boundary)
    ]
    for idx, column in enumerate(filtered, start=1):
        column["id"] = f"C{idx:03d}"
    return filtered


def extract_axes_and_columns(doc, layer_config=None):
    layer_sets = resolve_layer_sets(layer_config, doc_name=getattr(doc, "Name", ""))
    raw_lines = []
    raw_polylines = []
    base_transform = {"tx": 0.0, "ty": 0.0, "rotation": 0.0, "sx": 1.0, "sy": 1.0}
    iter_block_entities(doc, doc.ModelSpace, base_transform, raw_lines, raw_polylines, layer_sets=layer_sets)

    axis_lines = [line for line in raw_lines if line.get("layer") in layer_sets["axis"]]
    for poly in raw_polylines:
        if poly.get("layer") in layer_sets["axis"]:
            axis_lines.extend(polyline_to_segments(poly))
    column_lines = [line for line in raw_lines if line.get("layer") in layer_sets["column"]]
    column_polylines = [poly for poly in raw_polylines if poly.get("layer") in layer_sets["column"]]

    axes = normalize_axis_segments(axis_lines)
    columns = detect_column_rectangles(column_lines)
    poly_columns = detect_columns_from_polylines(column_polylines)

    seen = set()
    merged_columns = []
    for column in columns + poly_columns:
        key = (round(column["center"][0], 1), round(column["center"][1], 1))
        if key in seen:
            continue
        seen.add(key)
        column["id"] = f"C{len(merged_columns)+1:03d}"
        merged_columns.append(column)
    return axes, filter_columns_to_axis_boundary(merged_columns, axes)


def _in_region_bbox(pt, region_bbox):
    if not region_bbox or len(region_bbox) != 4:
        return True
    x, y = float(pt[0]), float(pt[1])
    return float(region_bbox[0]) <= x <= float(region_bbox[2]) and float(region_bbox[1]) <= y <= float(region_bbox[3])


def _seg_in_region_bbox(start, end, region_bbox):
    if not region_bbox or len(region_bbox) != 4:
        return True
    mid = ((float(start[0]) + float(end[0])) * 0.5, (float(start[1]) + float(end[1])) * 0.5)
    return _in_region_bbox(start, region_bbox) or _in_region_bbox(end, region_bbox) or _in_region_bbox(mid, region_bbox)


def extract_layout_geometry(doc, layer_config=None, is_roof=None, region_bbox=None):
    doc_name = getattr(doc, "Name", "")
    layer_sets = resolve_layer_sets(layer_config, doc_name=doc_name, is_roof=is_roof)
    active_look_layers = layer_sets["active_look"]
    active_opening_layers = layer_sets["active_opening"]
    raw_lines = []
    raw_polylines = []
    base_transform = {"tx": 0.0, "ty": 0.0, "rotation": 0.0, "sx": 1.0, "sy": 1.0}
    iter_block_entities(doc, doc.ModelSpace, base_transform, raw_lines, raw_polylines, layer_sets=layer_sets)

    if region_bbox and len(region_bbox) == 4:
        raw_lines = [l for l in raw_lines if _seg_in_region_bbox(l["start"], l["end"], region_bbox)]
        raw_polylines = [p for p in raw_polylines if any(_in_region_bbox(pt, region_bbox) for pt in p.get("points", []))]

    axis_lines = [line for line in raw_lines if line.get("layer") in layer_sets["axis"]]
    for poly in raw_polylines:
        if poly.get("layer") in layer_sets["axis"]:
            axis_lines.extend(polyline_to_segments(poly))
    column_lines = [line for line in raw_lines if line.get("layer") in layer_sets["column"]]
    column_polylines = [poly for poly in raw_polylines if poly.get("layer") in layer_sets["column"]]
    look_lines = [line for line in raw_lines if line.get("layer") in active_look_layers]
    blocking_polylines = [poly for poly in raw_polylines if poly.get("layer") in active_look_layers]
    stair_lines = [line for line in raw_lines if line.get("layer") in layer_sets["stair"]]
    stair_polylines = [poly for poly in raw_polylines if poly.get("layer") in layer_sets["stair"]]
    wall_lines = [line for line in raw_lines if line.get("layer") in layer_sets["wall"]]
    wall_polylines = [poly for poly in raw_polylines if poly.get("layer") in layer_sets["wall"]]
    for poly in wall_polylines:
        wall_lines.extend(polyline_to_segments(poly))
    door_window_lines = [line for line in raw_lines if line.get("layer") in layer_sets["door_window"]]
    door_window_polylines = [poly for poly in raw_polylines if poly.get("layer") in layer_sets["door_window"]]
    for poly in blocking_polylines:
        look_lines.extend(polyline_to_segments(poly))

    axes = normalize_axis_segments(axis_lines)
    columns = detect_column_rectangles(column_lines)
    poly_columns = detect_columns_from_polylines(column_polylines)
    seen = set()
    merged_columns = []
    for column in columns + poly_columns:
        key = (round(column["center"][0], 1), round(column["center"][1], 1))
        if key in seen:
            continue
        seen.add(key)
        column["id"] = f"C{len(merged_columns)+1:03d}"
        merged_columns.append(column)
    merged_columns = filter_columns_to_axis_boundary(merged_columns, axes)

    opening_polylines = [poly for poly in raw_polylines if poly.get("layer") in active_opening_layers]
    opening_regions = detect_regions_from_polylines(opening_polylines)
    opening_regions.extend(detect_regions_from_lines(raw_lines, target_layers=active_opening_layers))
    stair_regions = detect_regions_from_polylines(stair_polylines)
    stair_regions.extend(detect_regions_from_lines(stair_lines, target_layers=layer_sets["stair"]))
    if layer_sets["is_roof"]:
        opening_regions.extend(stair_regions)
    return {
        "axes": axes,
        "columns": merged_columns,
        "look_lines": look_lines,
        "opening_regions": opening_regions,
        "stair_regions": stair_regions,
        "wall_lines": wall_lines,
        "wall_polylines": wall_polylines,
        "door_window_lines": door_window_lines,
        "door_window_polylines": door_window_polylines,
        "doc_name": doc_name,
    }


def add_lwpolyline(model, points, closed=False):
    coords = []
    for point in points:
        coords.extend([float(point[0]), float(point[1])])
    pline = model.AddLightWeightPolyline(aDouble(*coords))
    try:
        pline.Closed = closed
    except Exception:
        pass
    return pline


def draw_axes(doc, axes):
    model = doc.ModelSpace
    axis_layer = OUTPUT_LAYERS["axis"]["name"]
    axis_id_layer = OUTPUT_LAYERS["axis_id"]["name"]
    count = 0
    text_count = 0
    for axis in axes:
        line = model.AddLine(APoint(axis["start"][0], axis["start"][1], 0.0), APoint(axis["end"][0], axis["end"][1], 0.0))
        line.Layer = axis_layer
        count += 1
        midx = (axis["start"][0] + axis["end"][0]) / 2.0
        midy = (axis["start"][1] + axis["end"][1]) / 2.0
        text = model.AddText(axis["id"], APoint(midx, midy, 0.0), 250.0)
        text.Layer = axis_id_layer
        text_count += 1
    return count, text_count


def draw_boundary(doc, boundary_points):
    if not boundary_points:
        return 0
    model = doc.ModelSpace
    pline = add_lwpolyline(model, boundary_points, closed=True)
    pline.Layer = OUTPUT_LAYERS["boundary"]["name"]
    return 1


def draw_columns(doc, columns):
    model = doc.ModelSpace
    outline_layer = OUTPUT_LAYERS["column_outline"]["name"]
    mark_layer = OUTPUT_LAYERS["column_mark"]["name"]
    id_layer = OUTPUT_LAYERS["column_id"]["name"]
    outline_count = 0
    mark_count = 0
    text_count = 0
    for column in columns:
        pline = add_lwpolyline(model, column["outline"], closed=True)
        pline.Layer = outline_layer
        outline_count += 1
        center = column.get("actual_center") or column["center"]
        circle = model.AddCircle(APoint(center[0], center[1], 0.0), 120.0)
        circle.Layer = mark_layer
        mark_count += 1
        text = model.AddText(column["id"], APoint(center[0] + 180.0, center[1] + 180.0, 0.0), 220.0)
        text.Layer = id_layer
        text_count += 1
    return outline_count, mark_count, text_count


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    for cfg in OUTPUT_LAYERS.values():
        ensure_layer(doc, cfg["name"], cfg["color"])
    removed = clear_layers(doc, [cfg["name"] for cfg in OUTPUT_LAYERS.values()])
    axes, columns = extract_axes_and_columns(doc)
    boundary = build_axis_boundary_polygon(axes, offset=2000.0)
    boundary_count = draw_boundary(doc, boundary)
    axis_count, axis_texts = draw_axes(doc, axes)
    outline_count, mark_count, column_texts = draw_columns(doc, columns)
    try:
        doc.Regen(1)
    except Exception:
        pass
    print("doc", doc.Name)
    print("removed", removed)
    print("boundary", boundary_count)
    print("axes", axis_count)
    print("axis_texts", axis_texts)
    print("columns", outline_count)
    print("column_marks", mark_count)
    print("column_texts", column_texts)


if __name__ == "__main__":
    main()
