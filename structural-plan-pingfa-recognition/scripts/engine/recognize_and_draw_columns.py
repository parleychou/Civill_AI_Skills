from __future__ import annotations

import io
import json
import math
import re
import sys

from pyautocad import ACAD, APoint, Autocad, aDouble

from column_recognition import infer_column_geometry, nearest_axis, sort_columns_for_numbering
from pingfa_config import (
    activate_main_doc,
    affine_apply,
    clear_layer,
    ensure_layer,
    entity_polyline_points,
    entity_text_point,
    entity_text_string,
    iter_space_entities,
    layer_matches,
    load_config,
    out_path,
)
from pingfa_parser import normalize_cad_text

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

OUTLINE_LAYER = "column_outline_auto"
MARK_LAYER = "column_mark_auto"
ID_LAYER = "column_id_auto"
LAYER_COLORS = {
    OUTLINE_LAYER: 3,
    MARK_LAYER: 3,
    ID_LAYER: 3,
}
TEXT_HEIGHT = 240.0
COL_MARK_RE = re.compile(r"(?<![A-Za-z])(ZHZ|KZ|XZ|LZ|QZ)\s*(\d+[A-Za-z]?)", re.IGNORECASE)


def load_axes(cfg: dict) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    axis_json = out_path(cfg, "axis_recognition_result.json")
    data = json.loads(axis_json.read_text(encoding="utf-8"))
    vertical = [(item["label"], float(item["coord"])) for item in data.get("vertical_axes", [])]
    horizontal = [(item["label"], float(item["coord"])) for item in data.get("horizontal_axes", [])]
    return vertical, horizontal


def extract_columns_and_texts(doc, cfg: dict) -> tuple[list[dict], list[dict]]:
    col_inc = cfg["layers"].get("column", ["COLS", "COLUMN", "柱"])
    col_exc = cfg["layers"].get("column_exclude", ["TEXT", "DIM", "HATCH", "AUTO"])
    txt_inc = cfg["layers"].get("column_text", ["COLS-TEXT", "COL-TEXT", "柱标注"])
    allowed_blocks = cfg.get("blocks", {}).get("column") or None
    max_depth = int(cfg.get("options", {}).get("max_block_depth", 6))
    min_sz = float(cfg.get("tolerances", {}).get("column_min_size", 180.0))
    max_sz = float(cfg.get("tolerances", {}).get("column_max_size", 3000.0))

    raw_columns: list[dict] = []
    col_texts: list[dict] = []
    seen_centers: set[tuple[int, int, int, int]] = set()

    for obj, layer, tf, _stack in iter_space_entities(doc, allowed_blocks=allowed_blocks, max_depth=max_depth):
        obj_name = getattr(obj, "ObjectName", "")
        if obj_name in {"AcDbPolyline", "AcDb2dPolyline"} and layer_matches(layer, col_inc, col_exc):
            try:
                pts = [affine_apply(tf, pt) for pt in entity_polyline_points(obj)]
            except Exception:
                continue
            if len(pts) < 4:
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            w = max(xs) - min(xs)
            h = max(ys) - min(ys)
            if not (min_sz <= w <= max_sz and min_sz <= h <= max_sz):
                continue
            cx = (min(xs) + max(xs)) / 2.0
            cy = (min(ys) + max(ys)) / 2.0
            dedup_key = (round(cx / 10.0), round(cy / 10.0), round(w / 10.0), round(h / 10.0))
            if dedup_key in seen_centers:
                continue
            seen_centers.add(dedup_key)
            size, angle_deg = infer_column_geometry(pts)
            raw_columns.append(
                {
                    "layer": layer,
                    "points": pts,
                    "center": (cx, cy),
                    "bbox": (min(xs), min(ys), max(xs), max(ys)),
                    "size": size,
                    "angle_deg": angle_deg,
                }
            )
        elif obj_name in {"AcDbText", "AcDbMText"} and (
            layer_matches(layer, txt_inc) or layer_matches(layer, col_inc, ["AUTO"])
        ):
            raw = entity_text_string(obj)
            cleaned = normalize_cad_text(raw)
            m = COL_MARK_RE.search(cleaned)
            if not m:
                continue
            pt = entity_text_point(obj)
            if pt is None:
                continue
            wx, wy = affine_apply(tf, pt)
            col_texts.append(
                {
                    "mark": f"{m.group(1).upper()}{m.group(2)}",
                    "raw": raw,
                    "cleaned": cleaned,
                    "point": (wx, wy),
                    "layer": layer,
                }
            )
    return raw_columns, col_texts


def attach_nearest_column_mark(col: dict, col_texts: list[dict], max_dist: float = 2500.0) -> str | None:
    if not col_texts:
        return None
    cx, cy = col["center"]
    best = None
    for item in col_texts:
        d = math.hypot(item["point"][0] - cx, item["point"][1] - cy)
        if d <= max_dist and (best is None or d < best[0]):
            best = (d, item["mark"])
    return best[1] if best else None


def draw_column_outline(model, points: list[tuple[float, float]]) -> None:
    coords: list[float] = []
    for x, y in points:
        coords.extend([x, y, 0.0])
    poly = model.AddPolyline(aDouble(*coords))
    poly.Closed = True
    poly.Layer = OUTLINE_LAYER


def draw_column_mark(model, center: tuple[float, float], size: tuple[float, float]) -> None:
    cx, cy = center
    r = max(80.0, min(size) * 0.18)
    circle = model.AddCircle(APoint(cx, cy, 0), r)
    circle.Layer = MARK_LAYER
    l1 = model.AddLine(APoint(cx - r, cy, 0), APoint(cx + r, cy, 0))
    l1.Layer = MARK_LAYER
    l2 = model.AddLine(APoint(cx, cy - r, 0), APoint(cx, cy + r, 0))
    l2.Layer = MARK_LAYER


def draw_column_id(model, center: tuple[float, float], label: str) -> None:
    text = model.AddText(label, APoint(center[0], center[1], 0), TEXT_HEIGHT)
    text.Layer = ID_LAYER
    text.Alignment = ACAD.acAlignmentMiddleCenter
    text.TextAlignmentPoint = APoint(center[0], center[1], 0)


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    result_json = out_path(cfg, "column_recognition_result.json")

    for layer_name in (OUTLINE_LAYER, MARK_LAYER, ID_LAYER):
        ensure_layer(doc, layer_name, LAYER_COLORS[layer_name])
        clear_layer(doc, layer_name)

    vertical_axes, horizontal_axes = load_axes(cfg)
    raw_columns, col_texts = extract_columns_and_texts(doc, cfg)
    ordered = sort_columns_for_numbering(raw_columns)

    records = []
    for idx, col in enumerate(ordered, start=1):
        cid = f"C{idx:02d}"
        cx, cy = col["center"]
        x_axis = nearest_axis(cx, vertical_axes) if vertical_axes else None
        y_axis = nearest_axis(cy, horizontal_axes) if horizontal_axes else None
        mark = attach_nearest_column_mark(col, col_texts)
        draw_column_outline(doc.ModelSpace, col["points"])
        draw_column_mark(doc.ModelSpace, col["center"], col["size"])
        draw_column_id(doc.ModelSpace, col["center"], mark or cid)
        records.append(
            {
                "id": cid,
                "mark": mark,
                "grid": f"{x_axis.label}-{y_axis.label}" if (x_axis and y_axis) else "",
                "layer": col["layer"],
                "center": [round(cx, 2), round(cy, 2)],
                "bbox": [round(v, 2) for v in col["bbox"]],
                "size": [round(col["size"][0], 2), round(col["size"][1], 2)],
                "angle_deg": round(col["angle_deg"], 2),
                "x_axis": {
                    "label": x_axis.label,
                    "coord": round(x_axis.coord, 2),
                    "offset": round(x_axis.offset, 2),
                } if x_axis else None,
                "y_axis": {
                    "label": y_axis.label,
                    "coord": round(y_axis.coord, 2),
                    "offset": round(y_axis.offset, 2),
                } if y_axis else None,
                "points": [[round(x, 2), round(y, 2)] for x, y in col["points"]],
            }
        )

    payload = {
        "document": doc.Name,
        "source_layers": cfg["layers"].get("column", []),
        "source_blocks": cfg.get("blocks", {}).get("column", []),
        "column_count": len(records),
        "column_text_count": len(col_texts),
        "columns": records,
    }
    result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("document:", doc.Name)
    print("column_count:", len(records))
    print("column_text_count:", len(col_texts))
    print("json:", result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
