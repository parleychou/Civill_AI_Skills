from __future__ import annotations

import argparse
import math
import os
import shutil
import sys
from pathlib import Path

try:
    from pyautocad import Autocad
except ImportError:
    Autocad = None
try:
    from comtypes.client import GetBestInterface
except Exception:
    GetBestInterface = None


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from project_config import ensure_yjk_db_on_path, resolve_template_ydb

ensure_yjk_db_on_path()

from floor_naming import resolve_floor_prefix
from cad_axes_columns import build_axis_boundary_polygon, detect_columns_from_polylines
from cantilever_layout import assign_cantilever_section
from cantilever_layout import build_cantilever_beams
from edge_beam_layout import assign_edge_beam_section
from edge_beam_layout import build_edge_beams
from main_beam_layout import assign_main_beam_section
from main_beam_layout import attach_hosting_axes, build_axis_validation_repair_beams, build_main_beams_from_axes
from secondary_beam_layout import assign_secondary_beam_section
from secondary_beam_layout import build_secondary_beams
from slab_topology import _infer_span_directions, _polygon_center, build_slab_topology
from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_layout_geometry, resolve_target_document
from wall_centerline import build_wall_centerlines, extract_wall_geometries
from yjk_db import YJKDatabase


TEMPLATE_YDB = resolve_template_ydb()
OUTPUT_DIR = Path.cwd() / "outputs"
DEFAULT_STD_FLR_ID = 1001
CONCRETE_MAT = 6
RECT_SECTION_KIND = 1
AUTO_COLUMN_LAYER = "column_outline_auto"
AUTO_AXIS_LAYER = "grid_axis_auto"
AUTO_SLAB_LAYER = "slab_outline_auto"
AUTO_BEAM_LAYER_TYPES = {
    "main_beam_line_auto": "main_beam_body",
    "main_beam_validation_auto": "main_beam_body",
    "cantilever_beam_line_auto": "cantilever_beam",
    "edge_beam_line_auto": "edge_beam",
    "secondary_beam_line_auto": "secondary_beam",
}
ROOM_HOLE_COVERAGE_RATIO = 0.9


def point_key(point, ndigits=3):
    return (round(float(point[0]), ndigits), round(float(point[1]), ndigits))


def round_point(point, ndigits=3):
    return [round(float(point[0]), ndigits), round(float(point[1]), ndigits)]


def line_length(start, end):
    return math.hypot(float(end[0]) - float(start[0]), float(end[1]) - float(start[1]))


def normalize_direction(start, end):
    dx = float(end[0]) - float(start[0])
    dy = float(end[1]) - float(start[1])
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return [0.0, 0.0]
    dx /= length
    dy /= length
    if dx < 0 or (abs(dx) <= 1e-9 and dy < 0):
        dx *= -1.0
        dy *= -1.0
    return [dx, dy]


def rotation_deg(start, end):
    return round(math.degrees(math.atan2(float(end[1]) - float(start[1]), float(end[0]) - float(start[0]))), 3)


def round_to_50(value):
    return int(round(float(value) / 50.0) * 50)


def polygon_area(points):
    if len(points) < 3:
        return 0.0
    area = 0.0
    for index, point in enumerate(points):
        next_point = points[(index + 1) % len(points)]
        area += float(point[0]) * float(next_point[1]) - float(next_point[0]) * float(point[1])
    return abs(area) * 0.5


def point_on_segment(point, start, end, tol=1e-6):
    px = float(point[0])
    py = float(point[1])
    x1 = float(start[0])
    y1 = float(start[1])
    x2 = float(end[0])
    y2 = float(end[1])
    cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1)
    if abs(cross) > tol:
        return False
    dot = (px - x1) * (px - x2) + (py - y1) * (py - y2)
    return dot <= tol


def point_in_polygon(point, polygon):
    if len(polygon) < 3:
        return False
    inside = False
    px = float(point[0])
    py = float(point[1])
    for index, start in enumerate(polygon):
        end = polygon[(index + 1) % len(polygon)]
        if point_on_segment(point, start, end):
            return True
        x1 = float(start[0])
        y1 = float(start[1])
        x2 = float(end[0])
        y2 = float(end[1])
        intersects = ((y1 > py) != (y2 > py)) and (px < (x2 - x1) * (py - y1) / ((y2 - y1) or 1e-9) + x1)
        if intersects:
            inside = not inside
    return inside


def polygon_inside_polygon(candidate, host):
    if len(candidate) < 3 or len(host) < 3:
        return False
    return all(point_in_polygon(point, host) for point in candidate)


def format_vertex_value(value):
    rounded = round(float(value), 3)
    if abs(rounded - round(rounded)) <= 1e-6:
        return str(int(round(rounded)))
    return f"{rounded:.3f}".rstrip("0").rstrip(".")


def serialize_vertices(polygon):
    xs = ",".join(format_vertex_value(point[0]) for point in polygon)
    ys = ",".join(format_vertex_value(point[1]) for point in polygon)
    zs = ",".join("0" for _ in polygon)
    return xs, ys, zs


def span_along_direction(polygon, direction):
    if len(polygon) < 2:
        return 0.0
    dx = float(direction[0])
    dy = float(direction[1])
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return 0.0
    dx /= length
    dy /= length
    projections = [float(point[0]) * dx + float(point[1]) * dy for point in polygon]
    return max(projections) - min(projections)


def slab_span_lengths(slab):
    polygon = slab.get("polygon") or []
    short_dir = slab.get("short_span_direction") or [1.0, 0.0]
    long_dir = slab.get("long_span_direction") or [0.0, 1.0]
    short_span = span_along_direction(polygon, short_dir)
    long_span = span_along_direction(polygon, long_dir)
    if short_span > long_span:
        short_span, long_span = long_span, short_span
    return short_span, long_span


def assign_slab_thickness(short_span):
    short_span = float(short_span)
    if short_span <= 3600.0:
        return 120
    if short_span <= 4200.0:
        return 130
    if short_span <= 4800.0:
        return 140
    if short_span <= 5400.0:
        return 150
    if short_span <= 6000.0:
        return 160
    return 180


def opening_coverage_ratio(slab_polygon, opening_polygon):
    slab_area = polygon_area(slab_polygon)
    opening_area = polygon_area(opening_polygon)
    if slab_area <= 1e-6 or opening_area <= 1e-6:
        return 0.0
    if not polygon_inside_polygon(opening_polygon, slab_polygon):
        return 0.0
    return opening_area / slab_area


def annotate_slabs(slabs, opening_regions):
    annotated = []
    opening_polygons = [region.get("polygon") or [] for region in (opening_regions or []) if len(region.get("polygon") or []) >= 3]
    for index, slab in enumerate(slabs, start=1):
        short_span, long_span = slab_span_lengths(slab)
        coverage = 0.0
        for polygon in opening_polygons:
            coverage = max(coverage, opening_coverage_ratio(slab.get("polygon") or [], polygon))
        enriched = dict(slab)
        enriched["id"] = slab.get("id", f"SLAB-{index:03d}")
        enriched["short_span"] = round(short_span, 3)
        enriched["long_span"] = round(long_span, 3)
        enriched["thickness"] = int(assign_slab_thickness(short_span))
        enriched["opening_coverage"] = round(coverage, 6)
        enriched["room_is_hole"] = coverage >= ROOM_HOLE_COVERAGE_RATIO
        annotated.append(enriched)
    return annotated


def infer_secondary_section(beam):
    span = float(beam.get("span") or line_length(beam["start"], beam["end"]))
    wall_thickness = float(beam.get("wall_thickness") or 250.0)
    width = max(200, min(300, round_to_50(wall_thickness)))
    if span <= 4500.0:
        depth = 450
    elif span <= 6000.0:
        depth = 500
    elif span <= 7500.0:
        depth = 550
    else:
        depth = 600
    return {"width": width, "depth": depth, "label": f"{width}x{depth}"}


def beam_section(beam):
    section = beam.get("section")
    if section:
        return section
    beam_type = beam.get("beam_type")
    if beam_type == "cantilever_beam":
        return assign_cantilever_section(beam)
    if beam_type == "edge_beam":
        span = float(beam.get("span") or line_length(beam["start"], beam["end"]))
        return assign_edge_beam_section(span, False)
    if beam_type == "secondary_beam":
        return assign_secondary_beam_section(beam)
    return assign_main_beam_section(beam)


def _polyline_points_from_entity(entity):
    coords = list(getattr(entity, "Coordinates", []) or [])
    if not coords and GetBestInterface is not None:
        try:
            entity = GetBestInterface(entity)
            coords = list(getattr(entity, "Coordinates", []) or [])
        except Exception:
            coords = []
    if not coords:
        points = []
        vertex_count = int(getattr(entity, "NumberOfVertices", 0) or getattr(entity, "Count", 0) or 0)
        for idx in range(vertex_count):
            try:
                point = entity.Coordinate(idx)
            except Exception:
                continue
            points.append(round_point(point))
        return points
    points = []
    step = 2 if getattr(entity, "ObjectName", "") == "AcDbPolyline" else 3
    for idx in range(0, len(coords), step):
        points.append([round(float(coords[idx]), 3), round(float(coords[idx + 1]), 3)])
    return points


def _line_points_from_entity(entity):
    try:
        start = getattr(entity, "StartPoint")
        end = getattr(entity, "EndPoint")
    except Exception:
        if GetBestInterface is None:
            raise
        entity = GetBestInterface(entity)
        start = getattr(entity, "StartPoint")
        end = getattr(entity, "EndPoint")
    return [round_point(start), round_point(end)]


def _column_from_generated_outline(points, column_id):
    unique = []
    seen = set()
    for point in points:
        key = point_key(point)
        if key in seen:
            continue
        seen.add(key)
        unique.append([float(point[0]), float(point[1])])
    if len(unique) < 4:
        return None
    xs = [point[0] for point in unique]
    ys = [point[1] for point in unique]
    width = max(xs) - min(xs)
    height = max(ys) - min(ys)
    if width <= 1.0 or height <= 1.0:
        return None
    center = [round((min(xs) + max(xs)) / 2.0, 3), round((min(ys) + max(ys)) / 2.0, 3)]
    return {
        "id": column_id,
        "outline": [[round(point[0], 3), round(point[1], 3)] for point in unique],
        "center": center,
        "width": round(width, 3),
        "height": round(height, 3),
    }


def _entity_name_and_layer(entity):
    try:
        return str(getattr(entity, "ObjectName", "") or ""), str(getattr(entity, "Layer", "") or ""), entity
    except Exception:
        if GetBestInterface is None:
            raise
        best = GetBestInterface(entity)
        return str(getattr(best, "ObjectName", "") or ""), str(getattr(best, "Layer", "") or ""), best


def collect_drawn_plan_objects_from_entities(entities, doc_name=""):
    axes = []
    columns = []
    beams = []
    slabs = []
    for entity in entities:
        try:
            object_name, layer, entity = _entity_name_and_layer(entity)
        except Exception:
            continue
        if object_name == "AcDbLine" and layer == AUTO_AXIS_LAYER:
            try:
                start, end = _line_points_from_entity(entity)
            except Exception:
                continue
            axes.append(
                {
                    "id": f"AX-{len(axes)+1:03d}",
                    "layer": layer,
                    "start": start,
                    "end": end,
                }
            )
            continue
        if object_name not in {"AcDbPolyline", "AcDb2dPolyline"}:
            continue
        points = _polyline_points_from_entity(entity)
        if layer == AUTO_COLUMN_LAYER and bool(getattr(entity, "Closed", False)):
            column = _column_from_generated_outline(points, f"C{len(columns)+1:03d}")
            if column is not None:
                columns.append(column)
            continue
        if layer == AUTO_SLAB_LAYER and bool(getattr(entity, "Closed", False)) and len(points) >= 3:
            short_dir, long_dir = _infer_span_directions(points)
            slabs.append(
                {
                    "id": f"SLAB-{len(slabs)+1:03d}",
                    "polygon": points,
                    "center": _polygon_center(points),
                    "short_span_direction": short_dir,
                    "long_span_direction": long_dir,
                }
            )
            continue
        beam_type = AUTO_BEAM_LAYER_TYPES.get(layer)
        if not beam_type or bool(getattr(entity, "Closed", False)) or len(points) < 2:
            continue
        start = points[0]
        end = points[-1]
        beams.append(
            {
                "id": f"DRAWN-{len(beams)+1:03d}",
                "beam_type": beam_type,
                "generation_source": "axis_validation_repair" if layer == "main_beam_validation_auto" else None,
                "start": start,
                "end": end,
                "centerline": [start, end],
                "span": round(line_length(start, end), 3),
            }
        )
    return {
        "doc_name": doc_name,
        "axes": axes,
        "columns": columns,
        "beams": beams,
        "slabs": slabs,
    }


def collect_drawn_plan_objects(doc, layer_config=None, is_roof=None):
    entities = []
    try:
        model = doc.ModelSpace
    except Exception:
        if GetBestInterface is None:
            raise
        doc = GetBestInterface(doc)
        model = doc.ModelSpace
    for idx in range(getattr(model, "Count", 0)):
        entity = None
        for _ in range(3):
            try:
                entity = model.Item(idx)
                break
            except Exception:
                entity = None
        if entity is not None:
            entities.append(entity)
    objects = collect_drawn_plan_objects_from_entities(entities, doc_name=getattr(doc, "Name", ""))
    opening_regions = []
    if not objects.get("axes"):
        geometry = extract_layout_geometry(doc, layer_config=layer_config, is_roof=is_roof)
        objects["axes"] = geometry["axes"]
        opening_regions = geometry.get("opening_regions", [])
    objects["opening_regions"] = opening_regions
    topology = build_slab_topology(objects["beams"])
    objects["broken_beam_segments"] = topology["segments"]
    if objects.get("slabs"):
        objects["slabs"] = annotate_slabs(objects["slabs"], opening_regions)
    else:
        objects["slabs"] = annotate_slabs(topology["slabs"], opening_regions)
    return objects


def collect_plan_objects(mode="drawn", target_dwg_name=None, layer_config=None, is_roof=None):
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, target_dwg_name or TARGET_DWG_NAME)
    floor_prefix = resolve_floor_prefix(doc_name=getattr(doc, "Name", ""))
    if mode == "drawn":
        return collect_drawn_plan_objects(doc, layer_config=layer_config, is_roof=is_roof)
    geometry = extract_layout_geometry(doc, layer_config=layer_config, is_roof=is_roof)
    axes = geometry["axes"]
    columns = geometry["columns"]
    boundary_polygon = build_axis_boundary_polygon(axes, offset=2000.0)

    main_beams = build_main_beams_from_axes(columns, axes, floor_prefix=floor_prefix)
    validation_beams = build_axis_validation_repair_beams(
        columns,
        axes,
        main_beams,
        look_lines=geometry["look_lines"],
        opening_regions=geometry["opening_regions"],
        floor_prefix=floor_prefix,
    )
    attached_columns = attach_hosting_axes(columns, axes)
    cantilever_beams = build_cantilever_beams(
        attached_columns,
        main_beams + validation_beams,
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        opening_regions=geometry["opening_regions"],
        floor_prefix=floor_prefix,
    )
    edge_beams = build_edge_beams(
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        main_beams=main_beams + validation_beams,
        cantilever_beams=cantilever_beams,
        existing_edge_beams=[],
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
        floor_prefix=floor_prefix,
    )
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    secondary_beams = build_secondary_beams(
        slabs=None,
        wall_centerlines=wall_centerlines,
        existing_beams=main_beams + validation_beams + cantilever_beams + edge_beams,
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
        floor_prefix=floor_prefix,
    )
    all_beams = main_beams + validation_beams + cantilever_beams + edge_beams + secondary_beams
    topology = build_slab_topology(all_beams)
    slabs = annotate_slabs(topology["slabs"], geometry.get("opening_regions", []))
    return {
        "doc_name": doc.Name,
        "axes": axes,
        "columns": columns,
        "beams": all_beams,
        "broken_beam_segments": topology["segments"],
        "opening_regions": geometry.get("opening_regions", []),
        "slabs": slabs,
    }


class JointCatalog:
    def __init__(self, db: YJKDatabase, std_flr_id: int, allocator):
        self.db = db
        self.std_flr_id = std_flr_id
        self.allocator = allocator
        self.by_point = {}
        self.rows = {}
        self.counter = 0

    def ensure(self, point):
        key = point_key(point)
        if key in self.by_point:
            return self.by_point[key]
        self.counter += 1
        row = self.allocator.insert_row(
            "tblJoint",
            {
                "No_": self.counter,
                "StdFlrID": self.std_flr_id,
                "X": float(key[0]),
                "Y": float(key[1]),
                "HDiff": 0,
                "ListGJidNew": "",
                "ListLoadidNew": "",
                "StateFlag": 0,
            },
        )
        self.by_point[key] = row
        self.rows[row["ID"]] = row
        return row


class GlobalIdAllocator:
    def __init__(self, db: YJKDatabase):
        self.db = db
        next_values = db.get_next_global_identifiers()
        self.next_id = int(next_values["next_id"])
        self.next_idnew = int(next_values["next_idnew"])

    def apply(self, table_name: str, row_data):
        payload = dict(row_data)
        columns = self.db.get_table_columns(table_name)
        if "ID" in columns and "ID" not in payload:
            payload["ID"] = self.next_id
            self.next_id += 1
        if "idNew" in columns and "idNew" not in payload:
            payload["idNew"] = self.next_idnew
            self.next_idnew += 1
        return payload

    def insert_row(self, table_name: str, row_data):
        payload = self.apply(table_name, row_data)
        return self.db.insert_row(table_name, payload, auto_allocate_ids=False)


def clear_target_tables(db: YJKDatabase):
    for table in [
        "tblFloor",
        "tblJoint",
        "tblAxis",
        "tblGrid",
        "tblColSect",
        "tblColSeg",
        "tblBeamSect",
        "tblBeamSeg",
        "tblSlab",
    ]:
        db.execute(f"DELETE FROM '{table}'")


def reset_standard_floor(db: YJKDatabase, allocator: GlobalIdAllocator, story_height_mm: int, story_name: str):
    db.execute(
        "UPDATE tblStdFlr SET No_=?, Height=?, Name=?, StateFlag=0 WHERE ID=?",
        (1, int(story_height_mm), story_name, DEFAULT_STD_FLR_ID),
    )
    floor_row = allocator.insert_row(
        "tblFloor",
        {
            "No_": 1,
            "Name": story_name,
            "StdFlrID": DEFAULT_STD_FLR_ID,
            "LevelB": 0.0,
            "Height": float(story_height_mm),
            "idNewBzc": -1,
            "StateFlag": 0,
        },
    )
    return floor_row


def insert_axes(db: YJKDatabase, allocator: GlobalIdAllocator, std_flr_id: int, axes, joints: JointCatalog):
    rows = []
    for index, axis in enumerate(axes, start=1):
        jt1 = joints.ensure(axis["start"])
        jt2 = joints.ensure(axis["end"])
        row = allocator.insert_row(
            "tblAxis",
            {
                "No_": index,
                "StdFlrID": std_flr_id,
                "Jt1ID": jt1["ID"],
                "Jt2ID": jt2["ID"],
                "Name": axis.get("id", f"AX-{index:03d}"),
                "idNewBzc": -1,
                "idNode1": jt1["idNew"],
                "idNode2": jt2["idNew"],
                "StateFlag": 0,
            },
        )
        rows.append(row)
    return rows


def insert_column_sections(db: YJKDatabase, allocator: GlobalIdAllocator, columns):
    section_rows = {}
    for column in columns:
        width = round(float(column["width"]), 3)
        height = round(float(column["height"]), 3)
        key = (width, height)
        if key in section_rows:
            continue
        row = allocator.insert_row(
            "tblColSect",
            {
                "No_": len(section_rows) + 1,
                "Name": f"C{int(round(width))}x{int(round(height))}",
                "Mat": CONCRETE_MAT,
                "Kind": RECT_SECTION_KIND,
                "ShapeVal": f"{int(round(width))},{int(round(height))}",
                "ShapeVal1": "",
                "ShapeFVal": "",
                "b": width,
                "h": height,
                "StateFlag": 0,
            },
        )
        section_rows[key] = row
    return section_rows


def insert_columns(db: YJKDatabase, allocator: GlobalIdAllocator, std_flr_id: int, columns, joints: JointCatalog, section_rows):
    rows = []
    for index, column in enumerate(columns, start=1):
        joint = joints.ensure(column["center"])
        section = section_rows[(round(float(column["width"]), 3), round(float(column["height"]), 3))]
        outline = column.get("outline") or []
        rotation = 0.0
        if len(outline) >= 2:
            rotation = rotation_deg(outline[0], outline[1])
        row = allocator.insert_row(
            "tblColSeg",
            {
                "No_": index,
                "StdFlrID": std_flr_id,
                "SectID": section["ID"],
                "JtID": joint["ID"],
                "EccX": float(column.get("ecc_x") or 0.0),
                "EccY": float(column.get("ecc_y") or 0.0),
                "Rotation": rotation,
                "HDiffB": 0,
                "idNewBzc": -1,
                "idNewNode": joint["idNew"],
                "idNewDef": section["idNew"],
                "idNewCap": -1,
                "idNewFoot": -1,
                "idNewYZGJ": -1,
                "idNewJG": -1,
                "StateFlag": 0,
                "ExtLength": 0,
            },
        )
        rows.append(row)
    return rows


def insert_beam_sections(db: YJKDatabase, allocator: GlobalIdAllocator, beams):
    section_rows = {}
    for beam in beams:
        section = beam_section(beam)
        width = round(float(section["width"]), 3)
        depth = round(float(section["depth"]), 3)
        key = (width, depth)
        if key in section_rows:
            continue
        row = allocator.insert_row(
            "tblBeamSect",
            {
                "No_": len(section_rows) + 1,
                "Name": f"B{int(round(width))}x{int(round(depth))}",
                "Mat": CONCRETE_MAT,
                "Kind": RECT_SECTION_KIND,
                "ShapeVal": f"{int(round(width))},{int(round(depth))}",
                "ShapeVal1": "",
                "ShapeFVal": "",
                "b": width,
                "h": depth,
                "StateFlag": 0,
            },
        )
        section_rows[key] = row
    return section_rows


def insert_beams(db: YJKDatabase, allocator: GlobalIdAllocator, std_flr_id: int, beams, joints: JointCatalog, section_rows):
    grid_rows = []
    beam_rows = []
    for index, beam in enumerate(beams, start=1):
        start_joint = joints.ensure(beam["start"])
        end_joint = joints.ensure(beam["end"])
        grid = allocator.insert_row(
            "tblGrid",
            {
                "No_": index,
                "StdFlrID": std_flr_id,
                "Jt1ID": start_joint["ID"],
                "Jt2ID": end_joint["ID"],
                "AxisID": None,
                "idNewBzc": -1,
                "idNode1": start_joint["idNew"],
                "idNode2": end_joint["idNew"],
                "idAxis": -1,
                "idCen": -1,
                "StateFlag": 0,
            },
        )
        section = beam_section(beam)
        sect_row = section_rows[(round(float(section["width"]), 3), round(float(section["depth"]), 3))]
        beam_row = allocator.insert_row(
            "tblBeamSeg",
            {
                "No_": index,
                "StdFlrID": std_flr_id,
                "SectID": sect_row["ID"],
                "GridID": grid["ID"],
                "Ecc": 0,
                "HDiff1": 0,
                "HDiff2": 0,
                "Rotation": 0.0,
                "JYDef": "",
                "idNewBzc": -1,
                "idGrid": grid["idNew"],
                "idDef": sect_row["idNew"],
                "defYidNew": "",
                "StateFlag": 0,
                "Ecc2": 0,
                "NoSlab": 0,
            },
        )
        grid_rows.append(grid)
        beam_rows.append(beam_row)
    return grid_rows, beam_rows


def insert_slabs(db: YJKDatabase, allocator: GlobalIdAllocator, std_flr_id: int, slabs):
    rows = []
    for index, slab in enumerate(slabs, start=1):
        polygon = slab.get("polygon") or []
        vertex_x, vertex_y, vertex_z = serialize_vertices(polygon)
        row = allocator.insert_row(
            "tblSlab",
            {
                "No_": index,
                "StdFlrID": std_flr_id,
                "GridsID": "",
                "VertexX": vertex_x,
                "VertexY": vertex_y,
                "VertexZ": vertex_z,
                "RoomIsHole": 1 if slab.get("room_is_hole") else 0,
                "Thickness": int(slab.get("thickness") or 0),
                "cc": 0,
                "dead": 999.0,
                "live": 999.0,
                "TransWay": 0,
                "Ang1": 0.0,
                "Ang2": 0.0,
                "nEdgeSupport": 0,
                "EdgeSupport": "",
                "idShape": 1,
                "Xc": round(float((slab.get("center") or [0.0, 0.0])[0]), 3),
                "Yc": round(float((slab.get("center") or [0.0, 0.0])[1]), 3),
                "StateFlag": 0,
            },
        )
        rows.append(row)
    return rows


def build_output_path(doc_name: str) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = Path(doc_name).stem
    return OUTPUT_DIR / f"{stem}_columns_beams_h3000.ydb"


def export_plan_to_ydb(
    output_path: Path | None = None,
    story_height_mm: int = 3000,
    mode: str = "drawn",
    target_dwg_name: str | None = None,
    layer_config=None,
    is_roof: bool | None = None,
    template_ydb: Path | None = None,
):
    objects = collect_plan_objects(
        mode=mode,
        target_dwg_name=target_dwg_name,
        layer_config=layer_config,
        is_roof=is_roof,
    )
    doc_name = objects["doc_name"]
    output = Path(output_path) if output_path else build_output_path(doc_name)
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(template_ydb) if template_ydb else TEMPLATE_YDB, output)

    db = YJKDatabase(str(output))
    try:
        clear_target_tables(db)
        allocator = GlobalIdAllocator(db)
        story_name = Path(doc_name).stem
        floor_row = reset_standard_floor(db, allocator, story_height_mm, story_name)
        joints = JointCatalog(db, DEFAULT_STD_FLR_ID, allocator)
        axis_rows = insert_axes(db, allocator, DEFAULT_STD_FLR_ID, objects["axes"], joints)
        column_sections = insert_column_sections(db, allocator, objects["columns"])
        column_rows = insert_columns(db, allocator, DEFAULT_STD_FLR_ID, objects["columns"], joints, column_sections)
        beam_sections = insert_beam_sections(db, allocator, objects["beams"])
        grid_rows, beam_rows = insert_beams(db, allocator, DEFAULT_STD_FLR_ID, objects["beams"], joints, beam_sections)
        slab_rows = insert_slabs(db, allocator, DEFAULT_STD_FLR_ID, objects.get("slabs", []))
    finally:
        db.close()

    return {
        "output_path": str(output),
        "doc_name": doc_name,
        "story_height_mm": story_height_mm,
        "axes": len(objects["axes"]),
        "columns": len(objects["columns"]),
        "beams": len(objects["beams"]),
        "broken_beam_segments": len(objects.get("broken_beam_segments", [])),
        "floor_rows": 1,
        "joint_rows": len(joints.by_point),
        "axis_rows": len(axis_rows),
        "grid_rows": len(grid_rows),
        "column_section_rows": len(column_sections),
        "column_rows": len(column_rows),
        "beam_section_rows": len(beam_sections),
        "beam_rows": len(beam_rows),
        "slab_rows": len(slab_rows),
        "room_hole_rows": sum(1 for slab in objects.get("slabs", []) if slab.get("room_is_hole")),
        "beam_type_breakdown": summarize_beams(objects["beams"]),
    }


def summarize_beams(beams):
    summary = {}
    for beam in beams:
        key = beam.get("beam_type", "unknown")
        summary[key] = summary.get(key, 0) + 1
    return summary


def main():
    parser = argparse.ArgumentParser(description="Export extracted plan columns and beams to YJK .ydb")
    parser.add_argument("--output", help="Output .ydb path")
    parser.add_argument("--height", type=int, default=3000, help="Story height in mm")
    parser.add_argument("--mode", choices=["drawn", "generated"], default="drawn", help="Collection mode for plan objects")
    args = parser.parse_args()

    report = export_plan_to_ydb(
        output_path=Path(args.output) if args.output else None,
        story_height_mm=int(args.height),
        mode=args.mode,
    )
    for key, value in report.items():
        print(key, value)


if __name__ == "__main__":
    main()
