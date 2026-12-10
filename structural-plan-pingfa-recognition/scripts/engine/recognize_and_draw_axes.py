from __future__ import annotations

import io
import json
import math
import sys

from pyautocad import ACAD, APoint, Autocad

from axis_recognition import AxisLine, build_axes
from pingfa_config import (
    activate_main_doc,
    affine_apply,
    clear_layer,
    ensure_layer,
    entity_polyline_points,
    iter_space_entities,
    layer_matches,
    load_config,
    out_path,
)

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

AXIS_LAYER = "grid_axis_auto"
AXIS_ID_LAYER = "grid_axis_id_auto"
LAYER_COLORS = {
    AXIS_LAYER: 5,
    AXIS_ID_LAYER: 5,
}
TEXT_HEIGHT = 420.0
CIRCLE_RADIUS = 460.0
LABEL_OFFSET = 900.0


def extract_grid_lines(doc, cfg: dict) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    inc = cfg["layers"].get("axis", ["AXIS", "DOTE", "GRID"])
    exc = cfg["layers"].get("axis_exclude", ["TEXT", "DIM", "NUM", "AUTO"])
    allowed_blocks = cfg.get("blocks", {}).get("axis") or None
    max_depth = int(cfg.get("options", {}).get("max_block_depth", 6))

    lines: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for obj, layer, tf, _stack in iter_space_entities(doc, allowed_blocks=allowed_blocks, max_depth=max_depth):
        if not layer_matches(layer, inc, exc):
            continue
        obj_name = getattr(obj, "ObjectName", "")
        if obj_name == "AcDbLine":
            try:
                p1 = affine_apply(tf, (float(obj.StartPoint[0]), float(obj.StartPoint[1])))
                p2 = affine_apply(tf, (float(obj.EndPoint[0]), float(obj.EndPoint[1])))
            except Exception:
                continue
            if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) >= 200.0:
                lines.append((p1, p2))
        elif obj_name in {"AcDbPolyline", "AcDb2dPolyline"}:
            try:
                pts = [affine_apply(tf, pt) for pt in entity_polyline_points(obj)]
            except Exception:
                continue
            for a, b in zip(pts, pts[1:]):
                if math.hypot(b[0] - a[0], b[1] - a[1]) >= 200.0:
                    lines.append((a, b))
    return lines


def draw_axis_bubble(model, x: float, y: float, label: str, layer: str) -> None:
    circle = model.AddCircle(APoint(x, y, 0), CIRCLE_RADIUS)
    circle.Layer = layer
    text = model.AddText(label, APoint(x, y, 0), TEXT_HEIGHT)
    text.Layer = layer
    text.Alignment = ACAD.acAlignmentMiddleCenter
    text.TextAlignmentPoint = APoint(x, y, 0)


def draw_axis(model, axis: AxisLine) -> None:
    line = model.AddLine(
        APoint(axis.start[0], axis.start[1], 0),
        APoint(axis.end[0], axis.end[1], 0),
    )
    line.Layer = AXIS_LAYER
    if axis.orientation == "vertical":
        draw_axis_bubble(model, axis.coord, axis.start[1] - LABEL_OFFSET, axis.label, AXIS_ID_LAYER)
        draw_axis_bubble(model, axis.coord, axis.end[1] + LABEL_OFFSET, axis.label, AXIS_ID_LAYER)
    else:
        draw_axis_bubble(model, axis.start[0] - LABEL_OFFSET, axis.coord, axis.label, AXIS_ID_LAYER)
        draw_axis_bubble(model, axis.end[0] + LABEL_OFFSET, axis.coord, axis.label, AXIS_ID_LAYER)


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    result_json = out_path(cfg, "axis_recognition_result.json")

    for layer_name in (AXIS_LAYER, AXIS_ID_LAYER):
        ensure_layer(doc, layer_name, LAYER_COLORS[layer_name])
        clear_layer(doc, layer_name)

    raw_lines = extract_grid_lines(doc, cfg)
    cluster_tol = float(cfg.get("tolerances", {}).get("axis_cluster_tol", 120.0))
    vertical_axes, horizontal_axes = build_axes(raw_lines, tol=cluster_tol)

    for axis in vertical_axes + horizontal_axes:
        draw_axis(doc.ModelSpace, axis)

    payload = {
        "document": doc.Name,
        "source_layers": cfg["layers"].get("axis", []),
        "source_blocks": cfg.get("blocks", {}).get("axis", []),
        "raw_line_count": len(raw_lines),
        "vertical_count": len(vertical_axes),
        "horizontal_count": len(horizontal_axes),
        "vertical_axes": [
            {
                "label": a.label,
                "coord": round(a.coord, 2),
                "start": [round(a.start[0], 2), round(a.start[1], 2)],
                "end": [round(a.end[0], 2), round(a.end[1], 2)],
            }
            for a in vertical_axes
        ],
        "horizontal_axes": [
            {
                "label": a.label,
                "coord": round(a.coord, 2),
                "start": [round(a.start[0], 2), round(a.start[1], 2)],
                "end": [round(a.end[0], 2), round(a.end[1], 2)],
            }
            for a in horizontal_axes
        ],
    }
    result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("document:", doc.Name)
    print("raw_line_count:", len(raw_lines))
    print("vertical_axes:", [f"{a.label}@{round(a.coord)}" for a in vertical_axes])
    print("horizontal_axes:", [f"{a.label}@{round(a.coord)}" for a in horizontal_axes])
    print("json:", result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
