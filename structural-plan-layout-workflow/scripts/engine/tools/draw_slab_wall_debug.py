# -*- coding: utf-8 -*-
import math
import os
import sys

from pyautocad import APoint, Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from cad_axes_columns import build_axis_boundary_polygon
from cantilever_layout import build_cantilever_beams
from edge_beam_layout import build_edge_beams
from main_beam_layout import attach_hosting_axes, build_axis_validation_repair_beams, build_main_beams_from_axes
from slab_topology import build_slabs_from_beams
from tools.draw_axes_and_columns import TARGET_DWG_NAME, add_lwpolyline, ensure_layer, extract_layout_geometry, resolve_target_document
from tools.draw_main_beams import clear_layers
from wall_centerline import build_wall_centerlines, extract_wall_geometries
DEBUG_LAYERS = {
    "secondary_beam": {"name": "secondary_beam_line_auto", "color": 5},
    "secondary_beam_id": {"name": "secondary_beam_id_auto", "color": 5},
    "slab_outline": {"name": "slab_outline_auto", "color": 141},
    "slab_id": {"name": "slab_id_auto", "color": 141},
    "wall_centerline": {"name": "wall_centerline_auto", "color": 6},
    "wall_id": {"name": "wall_id_auto", "color": 6},
}

LEGACY_CLEAR_LAYERS = [
    "wall_outline_auto",
]


def _draw_text(model, position, text_value, layer_name, text_height):
    text = model.AddText(text_value, APoint(float(position[0]), float(position[1]), 0.0), float(text_height))
    text.Layer = layer_name
    return text


def _activate_layer(doc, layer_name, color):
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
    for cfg in DEBUG_LAYERS.values():
        _activate_layer(doc, cfg["name"], cfg["color"])
    removed = clear_layers(doc, [cfg["name"] for cfg in DEBUG_LAYERS.values()] + LEGACY_CLEAR_LAYERS)

    geometry = extract_layout_geometry(doc)
    axes = geometry["axes"]
    columns = geometry["columns"]
    main_beams = build_main_beams_from_axes(columns, axes)
    validation_beams = build_axis_validation_repair_beams(
        columns,
        axes,
        main_beams,
        look_lines=geometry["look_lines"],
        opening_regions=geometry["opening_regions"],
    )
    attached_columns = attach_hosting_axes(columns, axes)
    boundary_polygon = build_axis_boundary_polygon(axes, offset=2000.0)
    cantilever_beams = build_cantilever_beams(
        attached_columns,
        main_beams + validation_beams,
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        opening_regions=geometry["opening_regions"],
    )
    edge_beams = build_edge_beams(
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        main_beams=main_beams + validation_beams,
        cantilever_beams=cantilever_beams,
        existing_edge_beams=[],
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
    )

    slabs = build_slabs_from_beams(main_beams + validation_beams + cantilever_beams + edge_beams)
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    model = doc.ModelSpace
    slab_count = 0
    for idx, slab in enumerate(slabs, start=1):
        outline = add_lwpolyline(model, slab["polygon"], closed=True)
        outline.Layer = DEBUG_LAYERS["slab_outline"]["name"]
        slab_count += 1
        _draw_text(model, slab["center"], f"SLAB-{idx:03d}", DEBUG_LAYERS["slab_id"]["name"], 220.0)

    wall_count = 0
    for idx, line in enumerate(wall_centerlines, start=1):
        centerline = add_lwpolyline(model, [line["start"], line["end"]], closed=False)
        centerline.Layer = DEBUG_LAYERS["wall_centerline"]["name"]
        try:
            centerline.ConstantWidth = 120.0
        except Exception:
            pass
        wall_count += 1
        center = [
            round((float(line["start"][0]) + float(line["end"][0])) / 2.0, 3),
            round((float(line["start"][1]) + float(line["end"][1])) / 2.0, 3),
        ]
        _draw_text(model, center, f"WALL-{idx:03d}", DEBUG_LAYERS["wall_id"]["name"], 300.0)

    try:
        doc.Regen(1)
    except Exception:
        pass

    print("doc", doc.Name)
    print("removed", removed)
    print("slabs", slab_count)
    print("walls", len(walls))
    print("wall_centerlines", wall_count)


if __name__ == "__main__":
    main()
