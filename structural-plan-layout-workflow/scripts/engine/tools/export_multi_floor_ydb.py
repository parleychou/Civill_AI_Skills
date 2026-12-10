# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import re
import shutil
import sys
import time
from pathlib import Path

try:
    from pyautocad import Autocad
except ImportError:
    Autocad = None


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from project_config import ensure_yjk_db_on_path, resolve_template_ydb

ensure_yjk_db_on_path()

from cad_axes_columns import build_axis_boundary_polygon
from floor_alignment import compute_axis_alignment_translation, translate_floor_layout
from floor_column_propagation import propagate_columns_upward
from floor_naming import normalize_floor_prefix
from floor_layout_pipeline import build_floor_layout
from tools.draw_axes_and_columns import extract_layout_geometry, resolve_target_document
from tools.export_plan_to_ydb import (
    DEFAULT_STD_FLR_ID,
    OUTPUT_DIR,
    TEMPLATE_YDB,
    GlobalIdAllocator,
    JointCatalog,
    collect_drawn_plan_objects,
    insert_axes,
    insert_beam_sections,
    insert_beams,
    insert_column_sections,
    insert_columns,
    insert_slabs,
)
from yjk_db import YJKDatabase


DEFAULT_FLOORS = ["2F", "3F", "4F", "5F", "6F"]
COM_RETRY_COUNT = 8
COM_RETRY_DELAY_SEC = 1.0


def retry_com(action, label):
    last_error = None
    for _ in range(COM_RETRY_COUNT):
        try:
            return action()
        except Exception as exc:
            last_error = exc
            time.sleep(COM_RETRY_DELAY_SEC)
    raise RuntimeError(f"{label} failed after {COM_RETRY_COUNT} retries: {last_error}")


def _normalize_floor_doc_name(name):
    text = str(name or "").strip().lower()
    if text.endswith(".dwg"):
        text = text[:-4]
    return text


def resolve_or_open_document(
    acad,
    floor_name,
    resolver=None,
    exists_fn=None,
    open_fn=None,
    dwg_dir=None,
    dwg_path=None,
):
    resolve_fn = resolver or resolve_target_document
    file_exists = exists_fn or Path.exists
    candidates = [_normalize_floor_doc_name(floor_name)]
    if dwg_path:
        candidates.append(_normalize_floor_doc_name(Path(dwg_path).name))

    for candidate in candidates:
        target = retry_com(lambda c=candidate: resolve_fn(acad, c), f"resolve document {floor_name}")
        target_name = retry_com(lambda: str(getattr(target, "Name", "") or ""), f"read document name {floor_name}")
        if _normalize_floor_doc_name(target_name) in candidates:
            return target

    if dwg_path:
        drawing_path = Path(dwg_path)
    else:
        base_dir = Path(dwg_dir) if dwg_dir else Path.cwd()
        drawing_path = base_dir / f"{floor_name}.dwg"
    if not file_exists(drawing_path):
        raise FileNotFoundError(str(drawing_path))
    open_document = open_fn or (lambda path: acad.app.Documents.Open(str(path)))
    doc = retry_com(lambda: open_document(drawing_path), f"open document {floor_name}")
    try:
        retry_com(lambda: doc.Activate(), f"activate document {floor_name}")
    except Exception:
        pass
    return doc


def activate_document(doc, floor_name):
    try:
        retry_com(lambda: doc.Activate(), f"activate document {floor_name}")
    except Exception:
        pass


def collect_doc_geometry(doc, floor_name, layer_config=None, is_roof=None):
    activate_document(doc, floor_name)
    geometry = extract_layout_geometry(doc, layer_config=layer_config, is_roof=is_roof)
    if not geometry.get("axes"):
        raise RuntimeError(f"no axes extracted for {floor_name}")
    return geometry


def parse_floor_no(floor_name, fallback_index: int = 1):
    text = normalize_floor_prefix(floor_name, default="")
    match = re.match(r"^(\d+)F$", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return int(fallback_index)


def build_output_path(floors, output_dir: Path | None = None):
    target_dir = Path(output_dir) if output_dir else OUTPUT_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{floors[0]}_{floors[-1]}_building_model"
    return target_dir / f"{stem}.ydb"


def load_template_std_rows(db: YJKDatabase):
    std_row = db.query("SELECT * FROM tblStdFlr WHERE ID=?", (DEFAULT_STD_FLR_ID,))[0]
    std_columns = db.get_table_columns("tblStdFlr")
    std_payload = dict(zip(std_columns, std_row))
    para_columns = db.get_table_columns("tblStdFlrPara")
    para_rows = [
        dict(zip(para_columns, row))
        for row in db.query("SELECT * FROM tblStdFlrPara WHERE StdFlrID=?", (DEFAULT_STD_FLR_ID,))
    ]
    return std_payload, para_rows


def clear_multi_floor_target_tables(db: YJKDatabase):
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
        "tblStdFlrPara",
        "tblStdFlr",
    ]:
        db.execute(f"DELETE FROM '{table}'")


def defer_database_commits(db: YJKDatabase):
    original_execute = db.execute

    def execute_without_commit(sql, params=None):
        if params:
            db.cursor.execute(sql, params)
        else:
            db.cursor.execute(sql)

    db.execute = execute_without_commit
    return original_execute


class DatabaseInsertStack:
    def __init__(self, db: YJKDatabase):
        self.db = db
        self.column_cache = {}
        self.groups = {}
        self.row_count = 0

    def table_columns(self, table_name):
        if table_name not in self.column_cache:
            self.column_cache[table_name] = self.db.get_table_columns(table_name)
        return self.column_cache[table_name]

    def insert_row(self, table_name: str, row_data, auto_allocate_ids: bool = False):
        if auto_allocate_ids:
            raise ValueError("DatabaseInsertStack does not allocate IDs; use StackedGlobalIdAllocator")
        payload = dict(row_data)
        table_columns = self.table_columns(table_name)
        insert_columns = tuple(column for column in table_columns if column in payload)
        if not insert_columns:
            raise ValueError(f"no matching columns found for table {table_name}")
        key = (table_name, insert_columns)
        values = tuple(payload[column] for column in insert_columns)
        self.groups.setdefault(key, []).append(values)
        self.row_count += 1
        return payload

    def flush(self):
        flushed = 0
        for (table_name, insert_columns), rows in self.groups.items():
            if not rows:
                continue
            placeholders = ", ".join(["?"] * len(insert_columns))
            sql = f"INSERT INTO '{table_name}' ({', '.join(insert_columns)}) VALUES ({placeholders})"
            self.db.cursor.executemany(sql, rows)
            flushed += len(rows)
        self.groups.clear()
        self.row_count = 0
        return flushed


class StackedGlobalIdAllocator(GlobalIdAllocator):
    def __init__(self, db: YJKDatabase, insert_stack: DatabaseInsertStack):
        super().__init__(db)
        self.insert_stack = insert_stack

    def insert_row(self, table_name: str, row_data):
        payload = self.apply(table_name, row_data)
        return self.insert_stack.insert_row(table_name, payload, auto_allocate_ids=False)


def insert_standard_floors(
    db,
    allocator,
    floor_specs,
    template_std_row,
    template_para_rows,
    story_height_mm,
):
    """Insert unique tblStdFlr rows and natural tblFloor rows (supports standard-floor reuse & variable heights)."""
    std_rows = {}
    floor_rows = {}
    inserted_std_ids = set()
    std_no_counter = 0

    for spec in floor_specs:
        std_id = spec["std_flr_id"]
        std_key = spec.get("std_flr_key") or spec["floor_name"]
        floor_no = spec["floor_no"]
        floor_name = spec["floor_name"]
        level_b = spec["level_b"]
        floor_height = int(spec.get("height") or story_height_mm)

        if std_id not in inserted_std_ids:
            std_no_counter += 1
            std_payload = {key: value for key, value in template_std_row.items() if key not in {"ID", "idNew"}}
            std_payload["ID"] = std_id
            std_payload["No_"] = spec.get("std_no", std_no_counter)
            std_payload["Height"] = floor_height
            std_payload["Name"] = std_key
            std_payload["StateFlag"] = 0
            std_row = allocator.insert_row("tblStdFlr", std_payload)
            std_rows[std_key] = std_row
            inserted_std_ids.add(std_id)

            for para in template_para_rows:
                para_payload = dict(para)
                para_payload["StdFlrID"] = std_id
                db.insert_row("tblStdFlrPara", para_payload, auto_allocate_ids=False)

        floor_row = allocator.insert_row(
            "tblFloor",
            {
                "No_": floor_no,
                "Name": floor_name,
                "StdFlrID": std_id,
                "LevelB": float(level_b),
                "Height": float(floor_height),
                "idNewBzc": -1,
                "StateFlag": 0,
            },
        )
        floor_rows[floor_name] = floor_row
    return std_rows, floor_rows


def build_drawn_floor_layout(floor_name, objects):
    beams = list(objects.get("beams", []))
    main_beams = [beam for beam in beams if beam.get("beam_type") == "main_beam_body"]
    validation_beams = [
        beam for beam in main_beams if beam.get("generation_source") == "axis_validation_repair"
    ]
    main_beams = [
        beam for beam in main_beams if beam.get("generation_source") != "axis_validation_repair"
    ]
    cantilever_beams = [beam for beam in beams if beam.get("beam_type") == "cantilever_beam"]
    edge_beams = [beam for beam in beams if beam.get("beam_type") == "edge_beam"]
    secondary_beams = [beam for beam in beams if beam.get("beam_type") == "secondary_beam"]
    axes = list(objects.get("axes", []))
    return {
        "floor_prefix": normalize_floor_prefix(floor_name),
        "axes": axes,
        "columns": list(objects.get("columns", [])),
        "boundary_polygon": build_axis_boundary_polygon(axes, offset=2000.0) if axes else [],
        "main_beams": main_beams,
        "validation_beams": validation_beams,
        "cantilever_beams": cantilever_beams,
        "edge_beams": edge_beams,
        "secondary_beams": secondary_beams,
        "beams": beams,
        "broken_beam_segments": list(objects.get("broken_beam_segments", [])),
        "slabs": list(objects.get("slabs", [])),
        "walls": [],
        "wall_centerlines": [],
        "inherited_columns": 0,
    }


def _normalize_input_specs(floors=None, floor_specs=None, story_height_mm=3000, dwg_dir=None):
    if floor_specs:
        return [dict(item) for item in floor_specs]
    names = list(floors or DEFAULT_FLOORS)
    specs = []
    for idx, name in enumerate(names, start=1):
        norm = normalize_floor_prefix(name)
        dwg_path = str((Path(dwg_dir) / f"{name}.dwg").resolve()) if dwg_dir else None
        specs.append(
            {
                "name": norm,
                "raw_name": name,
                "dwg": dwg_path,
                "height": int(story_height_mm),
                "std_flr": norm,
                "is_roof": None,
                "floor_no": parse_floor_no(norm, fallback_index=idx),
            }
        )
    return specs


def collect_drawn_floor_layouts(floors, dwg_dir=None, floor_specs=None, layer_config=None):
    specs = _normalize_input_specs(floors=floors, floor_specs=floor_specs, dwg_dir=dwg_dir)
    acad = Autocad(create_if_not_exists=False, visible=False)
    floor_layouts = []
    seen_std = {}
    for spec in specs:
        floor_name = spec["name"]
        std_key = spec.get("std_flr") or floor_name
        if std_key in seen_std:
            floor_layouts.append(
                {
                    "floor_name": floor_name,
                    "std_flr": std_key,
                    "doc_name": seen_std[std_key]["doc_name"],
                    "layout": seen_std[std_key]["layout"],
                    "reused_std_flr": True,
                }
            )
            continue

        def collect_for_floor(spec=spec, floor_name=floor_name):
            doc = resolve_or_open_document(
                acad,
                spec.get("raw_name") or floor_name,
                dwg_dir=dwg_dir,
                dwg_path=spec.get("dwg"),
            )
            activate_document(doc, floor_name)
            objects = collect_drawn_plan_objects(doc, layer_config=layer_config, is_roof=spec.get("is_roof"))
            if not objects.get("axes"):
                raise RuntimeError(f"no generated axes found for {floor_name}")
            if not objects.get("columns"):
                raise RuntimeError(f"no generated columns found for {floor_name}")
            if not objects.get("beams"):
                raise RuntimeError(f"no generated beams found for {floor_name}")
            return doc, objects

        doc, objects = retry_com(collect_for_floor, f"collect drawn auto layers for {floor_name}")
        layout = build_drawn_floor_layout(floor_name, objects)
        record = {
            "floor_name": floor_name,
            "std_flr": std_key,
            "doc_name": getattr(doc, "Name", ""),
            "layout": layout,
            "reused_std_flr": False,
        }
        seen_std[std_key] = record
        floor_layouts.append(record)
    return floor_layouts


def collect_generated_floor_layouts(floors, dwg_dir=None, floor_specs=None, layer_config=None):
    specs = _normalize_input_specs(floors=floors, floor_specs=floor_specs, dwg_dir=dwg_dir)
    acad = Autocad(create_if_not_exists=False, visible=False)
    unique_specs = []
    seen_std = set()
    for spec in specs:
        std_key = spec.get("std_flr") or spec["name"]
        if std_key in seen_std:
            continue
        seen_std.add(std_key)
        unique_specs.append(spec)

    prepared = []
    for spec in unique_specs:
        floor_name = spec["name"]
        geometry = retry_com(
            lambda spec=spec, floor_name=floor_name: collect_doc_geometry(
                resolve_or_open_document(
                    acad,
                    spec.get("raw_name") or floor_name,
                    dwg_dir=dwg_dir,
                    dwg_path=spec.get("dwg"),
                ),
                floor_name,
                layer_config=layer_config,
                is_roof=spec.get("is_roof"),
            ),
            f"extract columns and axes for {floor_name}",
        )
        prepared.append(
            {
                "floor_name": floor_name,
                "std_flr": spec.get("std_flr") or floor_name,
                "doc_name": geometry.get("doc_name") or f"{floor_name}.dwg",
                "is_roof": spec.get("is_roof"),
                "geometry": geometry,
            }
        )

    propagated = propagate_columns_upward(
        [
            {
                "floor_name": item["floor_name"],
                "axes": item["geometry"]["axes"],
                "columns": item["geometry"]["columns"],
            }
            for item in prepared
        ]
    )
    propagated_by_floor = {item["floor_name"]: item for item in propagated}

    layout_by_std = {}
    previous_layout = None
    for index, item in enumerate(prepared):
        column_state = propagated_by_floor[item["floor_name"]]
        geometry = dict(item["geometry"])
        geometry["columns"] = column_state["columns"]
        is_top = bool(item["is_roof"]) if item["is_roof"] is not None else (index == len(prepared) - 1)
        layout = build_floor_layout(
            geometry,
            floor_prefix=item["floor_name"],
            doc_name=item["doc_name"],
            lower_layout=previous_layout,
            is_top_floor=is_top,
            layer_config=layer_config,
        )
        layout["inherited_columns"] = int(column_state.get("inherited_count", 0))
        layout_by_std[item["std_flr"]] = {"doc_name": item["doc_name"], "layout": dict(layout)}
        previous_layout = layout

    layouts = []
    emitted_std = set()
    for spec in specs:
        std_key = spec.get("std_flr") or spec["name"]
        built = layout_by_std[std_key]
        reused = std_key in emitted_std
        emitted_std.add(std_key)
        layouts.append(
            {
                "floor_name": spec["name"],
                "std_flr": std_key,
                "doc_name": built["doc_name"],
                "layout": built["layout"],
                "reused_std_flr": reused,
            }
        )
    return layouts


def collect_floor_layouts(floors, source="drawn", dwg_dir=None, floor_specs=None, layer_config=None):
    if source == "drawn":
        return collect_drawn_floor_layouts(floors, dwg_dir=dwg_dir, floor_specs=floor_specs, layer_config=layer_config)
    if source == "generated":
        return collect_generated_floor_layouts(floors, dwg_dir=dwg_dir, floor_specs=floor_specs, layer_config=layer_config)
    raise ValueError(f"unsupported export source: {source}")


def align_floor_layouts(floor_layouts):
    reference = floor_layouts[0]
    aligned = []
    reference_axes = reference["layout"]["axes"]
    for item in floor_layouts:
        if item is reference:
            transform = {"dx": 0.0, "dy": 0.0, "matched_axes": len(reference_axes)}
        else:
            transform = compute_axis_alignment_translation(reference_axes, item["layout"]["axes"])
        aligned.append(
            {
                "floor_name": item["floor_name"],
                "std_flr": item.get("std_flr") or item["floor_name"],
                "doc_name": item["doc_name"],
                "reused_std_flr": bool(item.get("reused_std_flr", False)),
                "transform": transform,
                "layout": translate_floor_layout(item["layout"], transform),
            }
        )
    return aligned


def export_multi_floor_ydb(
    output_path: Path | None = None,
    floors=None,
    story_height_mm: int = 3000,
    source: str = "drawn",
    dwg_dir: Path | None = None,
    output_dir: Path | None = None,
    floor_specs=None,
    layer_config=None,
    base_elevation_mm: float = 0.0,
    template_ydb: Path | None = None,
):
    specs_input = _normalize_input_specs(
        floors=floors,
        floor_specs=floor_specs,
        story_height_mm=story_height_mm,
        dwg_dir=dwg_dir,
    )
    floor_names = [spec["name"] for spec in specs_input]
    floor_layouts = collect_floor_layouts(
        floor_names,
        source=source,
        dwg_dir=dwg_dir,
        floor_specs=specs_input,
        layer_config=layer_config,
    )
    aligned_layouts = align_floor_layouts(floor_layouts)

    output = Path(output_path) if output_path else build_output_path(floor_names, output_dir=output_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(template_ydb) if template_ydb else TEMPLATE_YDB, output)

    db = YJKDatabase(str(output))
    original_execute = defer_database_commits(db)
    original_insert_row = db.insert_row
    insert_stack = None
    try:
        template_std_row, template_para_rows = load_template_std_rows(db)
        clear_multi_floor_target_tables(db)
        insert_stack = DatabaseInsertStack(db)
        db.insert_row = insert_stack.insert_row
        allocator = StackedGlobalIdAllocator(db, insert_stack)

        std_id_by_key = {}
        db_floor_specs = []
        current_level_b = float(base_elevation_mm)
        for index, (spec, item) in enumerate(zip(specs_input, aligned_layouts), start=1):
            std_key = item.get("std_flr") or item["floor_name"]
            if std_key not in std_id_by_key:
                std_id_by_key[std_key] = DEFAULT_STD_FLR_ID + len(std_id_by_key)
            floor_height = int(spec.get("height") or story_height_mm)
            db_floor_specs.append(
                {
                    "floor_name": item["floor_name"],
                    "std_flr_key": std_key,
                    "floor_no": int(spec.get("floor_no") or parse_floor_no(item["floor_name"], fallback_index=index)),
                    "std_flr_id": std_id_by_key[std_key],
                    "height": floor_height,
                    "level_b": current_level_b,
                }
            )
            current_level_b += float(floor_height)

        std_rows, floor_rows = insert_standard_floors(
            db, allocator, db_floor_specs, template_std_row, template_para_rows, story_height_mm
        )

        # Collect sections only from unique standard floors
        unique_std_items = []
        seen_std_ids = set()
        for spec, item in zip(db_floor_specs, aligned_layouts):
            if spec["std_flr_id"] in seen_std_ids:
                continue
            seen_std_ids.add(spec["std_flr_id"])
            unique_std_items.append((spec, item))

        all_columns = []
        all_beams = []
        for _, item in unique_std_items:
            all_columns.extend(item["layout"]["columns"])
            all_beams.extend(item["layout"]["beams"])
        column_sections = insert_column_sections(db, allocator, all_columns)
        beam_sections = insert_beam_sections(db, allocator, all_beams)

        axis_rows = []
        column_rows = []
        grid_rows = []
        beam_rows = []
        slab_rows = []
        joint_count = 0
        for spec, item in unique_std_items:
            std_flr_id = spec["std_flr_id"]
            layout = item["layout"]
            joints = JointCatalog(db, std_flr_id, allocator)
            axis_rows.extend(insert_axes(db, allocator, std_flr_id, layout["axes"], joints))
            column_rows.extend(insert_columns(db, allocator, std_flr_id, layout["columns"], joints, column_sections))
            local_grid_rows, local_beam_rows = insert_beams(
                db, allocator, std_flr_id, layout["beams"], joints, beam_sections
            )
            grid_rows.extend(local_grid_rows)
            beam_rows.extend(local_beam_rows)
            slab_rows.extend(insert_slabs(db, allocator, std_flr_id, layout.get("slabs", [])))
            joint_count += len(joints.by_point)
        stacked_insert_rows = insert_stack.flush()
        db.conn.commit()
    finally:
        db.insert_row = original_insert_row
        db.execute = original_execute
        db.close()

    return {
        "output_path": str(output),
        "floors": floor_names,
        "story_heights_mm": [spec["height"] for spec in db_floor_specs],
        "source": source,
        "std_floor_rows": len(std_rows),
        "floor_rows": len(floor_rows),
        "joint_rows": joint_count,
        "axis_rows": len(axis_rows),
        "grid_rows": len(grid_rows),
        "column_section_rows": len(column_sections),
        "column_rows": len(column_rows),
        "beam_section_rows": len(beam_sections),
        "beam_rows": len(beam_rows),
        "slab_rows": len(slab_rows),
        "stacked_insert_rows": stacked_insert_rows,
        "aligned_floor_transforms": {item["floor_name"]: item["transform"] for item in aligned_layouts},
        "beam_type_breakdown": {
            item["floor_name"]: {
                "inherited_columns": int(item["layout"].get("inherited_columns", 0)),
                "main_beams": len(item["layout"]["main_beams"]),
                "validation_beams": len(item["layout"]["validation_beams"]),
                "cantilever_beams": len(item["layout"]["cantilever_beams"]),
                "edge_beams": len(item["layout"]["edge_beams"]),
                "secondary_beams": len(item["layout"]["secondary_beams"]),
            }
            for item in aligned_layouts
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Export aligned multi-floor building model to YDB")
    parser.add_argument("--floors", default=",".join(DEFAULT_FLOORS), help="Comma-separated floor names like 1F,2F,3F")
    parser.add_argument("--output", help="Output YDB path")
    parser.add_argument("--height", type=int, default=3000, help="Story height in mm")
    parser.add_argument(
        "--source",
        choices=["drawn", "generated"],
        default="drawn",
        help="drawn reads generated CAD auto layers; generated rebuilds layouts from source geometry",
    )
    parser.add_argument("--dwg-dir", help="Directory containing floor DWG files")
    args = parser.parse_args()

    floors = [item.strip() for item in str(args.floors).split(",") if item.strip()]
    report = export_multi_floor_ydb(
        output_path=Path(args.output) if args.output else None,
        floors=floors or DEFAULT_FLOORS,
        story_height_mm=int(args.height),
        source=args.source,
        dwg_dir=Path(args.dwg_dir) if args.dwg_dir else None,
    )
    for key, value in report.items():
        print(key, value)


if __name__ == "__main__":
    main()
