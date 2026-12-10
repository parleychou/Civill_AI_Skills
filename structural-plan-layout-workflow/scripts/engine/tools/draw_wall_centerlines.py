# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import APoint, Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from cad_axes_columns import build_axis_boundary_polygon
from tools.draw_axes_and_columns import (
    TARGET_DWG_NAME,
    add_lwpolyline,
    ensure_layer,
    extract_layout_geometry,
    point_in_polygon,
    resolve_target_document,
)
from tools.draw_main_beams import clear_layers
from wall_centerline import build_wall_centerlines, extract_wall_geometries


OUTPUT_LAYERS = {
    "wall_centerline": {"name": "wall_centerline_auto", "color": 6},
    "wall_id": {"name": "wall_id_auto", "color": 6},
}


def build_wall_centerline_set(geometry):
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    if geometry.get("axes"):
        boundary = build_axis_boundary_polygon(geometry["axes"], offset=2000.0)
        wall_centerlines = [
            line
            for line in wall_centerlines
            if point_in_polygon(
                [
                    (float(line["start"][0]) + float(line["end"][0])) / 2.0,
                    (float(line["start"][1]) + float(line["end"][1])) / 2.0,
                ],
                boundary,
            )
        ]
    return {
        "walls": walls,
        "openings": openings,
        "wall_centerlines": wall_centerlines,
    }


def draw_text(model, position, text_value, layer_name, text_height):
    text = model.AddText(text_value, APoint(float(position[0]), float(position[1]), 0.0), float(text_height))
    text.Layer = layer_name
    return text


def activate_layer(doc, layer_name, color):
    layer = ensure_layer(doc, layer_name, color)
    for attr, value in (("LayerOn", True), ("Freeze", False), ("Lock", False)):
        try:
            setattr(layer, attr, value)
        except Exception:
            pass
    return layer


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    for cfg in OUTPUT_LAYERS.values():
        activate_layer(doc, cfg["name"], cfg["color"])
    removed = clear_layers(doc, [cfg["name"] for cfg in OUTPUT_LAYERS.values()])

    geometry = extract_layout_geometry(doc)
    wall_set = build_wall_centerline_set(geometry)

    model = doc.ModelSpace
    wall_count = 0
    wall_id_count = 0
    for idx, line in enumerate(wall_set["wall_centerlines"], start=1):
        centerline = add_lwpolyline(model, [line["start"], line["end"]], closed=False)
        centerline.Layer = OUTPUT_LAYERS["wall_centerline"]["name"]
        try:
            centerline.ConstantWidth = 120.0
        except Exception:
            pass
        wall_count += 1
        center = [
            round((float(line["start"][0]) + float(line["end"][0])) / 2.0, 3),
            round((float(line["start"][1]) + float(line["end"][1])) / 2.0, 3),
        ]
        draw_text(model, center, f"WALL-{idx:03d}", OUTPUT_LAYERS["wall_id"]["name"], 300.0)
        wall_id_count += 1

    try:
        doc.Regen(1)
    except Exception:
        pass

    print("doc", doc.Name)
    print("removed", removed)
    print("walls", len(wall_set["walls"]))
    print("wall_centerlines", wall_count)
    print("wall_ids", wall_id_count)


if __name__ == "__main__":
    main()
