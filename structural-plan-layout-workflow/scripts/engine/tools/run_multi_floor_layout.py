# -*- coding: utf-8 -*-
import argparse
import os
import sys
import time
from pathlib import Path

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


from floor_column_propagation import propagate_columns_upward
from floor_layout_pipeline import build_floor_layout
from tools.draw_axes_and_columns import extract_layout_geometry, resolve_target_document
from tools.draw_main_beams import LEGACY_CLEAR_LAYERS, OUTPUT_LAYERS, clear_layers, draw_floor_layout, ensure_layer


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
    file_exists = exists_fn or os.path.exists
    candidates = [_normalize_floor_doc_name(floor_name)]
    if dwg_path:
        candidates.append(_normalize_floor_doc_name(Path(dwg_path).name))

    for candidate in candidates:
        target = retry_com(lambda c=candidate: resolve_fn(acad, c), f"resolve document {floor_name}")
        if _normalize_floor_doc_name(getattr(target, "Name", "")) in candidates:
            return target

    if dwg_path:
        drawing_path = str(Path(dwg_path))
    else:
        base_dir = str(dwg_dir) if dwg_dir else os.getcwd()
        drawing_path = os.path.join(base_dir, f"{floor_name}.dwg")
    if not file_exists(drawing_path):
        raise FileNotFoundError(drawing_path)
    open_document = open_fn or acad.app.Documents.Open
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


def refresh_document(acad, doc, floor_name, resolver=None):
    resolve_fn = resolver or resolve_target_document
    try:
        fresh_doc = resolve_fn(acad, floor_name)
        if fresh_doc is not None:
            return fresh_doc
    except Exception:
        pass
    return doc


def prepare_floor_inputs(acad, floors, dwg_dir=None, floor_specs=None, layer_config=None):
    floor_inputs = []
    specs = floor_specs or [{"name": f, "raw_name": f, "dwg": None, "is_roof": None} for f in floors]
    for spec in specs:
        floor_name = spec["name"]
        doc = resolve_or_open_document(
            acad,
            spec.get("raw_name") or floor_name,
            dwg_dir=dwg_dir,
            dwg_path=spec.get("dwg"),
        )
        activate_document(doc, floor_name)
        doc = refresh_document(acad, doc, floor_name)
        for cfg in OUTPUT_LAYERS.values():
            retry_com(
                lambda cfg=cfg, floor_name=floor_name: ensure_layer(
                    refresh_document(acad, doc, floor_name), cfg["name"], cfg["color"]
                ),
                f"ensure layer {cfg['name']}",
            )
        removed = retry_com(
            lambda floor_name=floor_name: clear_layers(
                refresh_document(acad, doc, floor_name),
                [cfg["name"] for cfg in OUTPUT_LAYERS.values()] + LEGACY_CLEAR_LAYERS,
            ),
            f"clear generated layers for {getattr(doc, 'Name', '')}",
        )
        geometry = retry_com(
            lambda floor_name=floor_name, is_roof=spec.get("is_roof"): extract_layout_geometry(
                refresh_document(acad, doc, floor_name),
                layer_config=layer_config,
                is_roof=is_roof,
            ),
            f"extract layout geometry for {getattr(doc, 'Name', '')}",
        )
        doc = refresh_document(acad, doc, floor_name)
        floor_inputs.append(
            {
                "floor_name": floor_name,
                "doc": doc,
                "doc_name": getattr(doc, "Name", ""),
                "is_roof": spec.get("is_roof"),
                "removed": removed,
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
            for item in floor_inputs
        ]
    )
    propagated_by_floor = {item["floor_name"]: item for item in propagated}
    for item in floor_inputs:
        column_state = propagated_by_floor[item["floor_name"]]
        geometry = dict(item["geometry"])
        geometry["columns"] = column_state["columns"]
        item["geometry"] = geometry
        item["inherited_columns"] = int(column_state.get("inherited_count", 0))
    return floor_inputs


def run_floor_layout(floor_input, lower_layout=None, is_top_floor=False, layer_config=None):
    doc = floor_input["doc"]
    activate_document(doc, floor_input["floor_name"])
    for cfg in OUTPUT_LAYERS.values():
        retry_com(lambda cfg=cfg: ensure_layer(doc, cfg["name"], cfg["color"]), f"ensure layer {cfg['name']}")
    layout = build_floor_layout(
        floor_input["geometry"],
        floor_prefix=floor_input["floor_name"],
        doc_name=getattr(doc, "Name", ""),
        lower_layout=lower_layout,
        is_top_floor=is_top_floor,
        layer_config=layer_config,
    )
    counts = retry_com(lambda: draw_floor_layout(doc, layout), f"draw floor layout for {getattr(doc, 'Name', '')}")
    try:
        retry_com(lambda: doc.Regen(1), f"regen {getattr(doc, 'Name', '')}")
    except Exception:
        pass
    report = {
        "doc": getattr(doc, "Name", ""),
        "floor_prefix": layout["floor_prefix"],
        "removed": floor_input["removed"],
        "axes": len(layout["axes"]),
        "columns": len(layout["columns"]),
        "inherited_columns": int(floor_input.get("inherited_columns", 0)),
        "broken_beam_segments": len(layout["broken_beam_segments"]),
        "slabs": len(layout["slabs"]),
        "walls": len(layout["wall_centerlines"]),
    }
    report.update(counts)
    return report, layout


def main():
    parser = argparse.ArgumentParser(description="Run structural layout workflow for multiple floor DWGs")
    parser.add_argument("--floors", default=",".join(DEFAULT_FLOORS), help="Comma-separated floor names like 1F,2F,3F")
    parser.add_argument("--dwg-dir", help="Directory containing floor DWG files")
    args = parser.parse_args()

    floors = [item.strip() for item in str(args.floors).split(",") if item.strip()]
    if not floors:
        floors = list(DEFAULT_FLOORS)

    acad = Autocad(create_if_not_exists=False, visible=False)
    built_layouts = []
    prepared = prepare_floor_inputs(acad, floors, dwg_dir=args.dwg_dir)
    for index, floor_input in enumerate(prepared):
        is_top = (
            bool(floor_input["is_roof"])
            if floor_input.get("is_roof") is not None
            else (index == len(prepared) - 1)
        )
        report, layout = run_floor_layout(
            floor_input,
            lower_layout=built_layouts[-1] if built_layouts else None,
            is_top_floor=is_top,
        )
        built_layouts.append(layout)
        for key, value in report.items():
            print(f"{floor_input['floor_name']}:{key}", value)


if __name__ == "__main__":
    main()
