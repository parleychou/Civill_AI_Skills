# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import APoint, Autocad, aDouble


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from floor_naming import resolve_floor_prefix
from floor_layout_pipeline import build_floor_layout
from cad_axes_columns import build_axis_boundary_polygon
from cantilever_layout import beam_number_label as cantilever_beam_number_label, build_cantilever_beams
from edge_beam_layout import beam_number_label as edge_beam_number_label, build_edge_beams
from main_beam_layout import attach_hosting_axes, beam_number_label, build_axis_validation_repair_beams, build_main_beams_from_axes
from secondary_beam_layout import beam_number_label as secondary_beam_number_label, build_secondary_beams
from tools.draw_axes_and_columns import (
    TARGET_DWG_NAME,
    add_lwpolyline,
    ensure_layer,
    extract_layout_geometry,
    resolve_target_document,
)
from wall_centerline import build_wall_centerlines, extract_wall_geometries
OUTPUT_LAYERS = {
    "main_beam": {"name": "main_beam_line_auto", "color": 1, "width": 50.0},
    "cantilever_beam": {"name": "cantilever_beam_line_auto", "color": 6, "width": 50.0},
    "edge_beam": {"name": "edge_beam_line_auto", "color": 3, "width": 50.0},
    "secondary_beam": {"name": "secondary_beam_line_auto", "color": 5, "width": 50.0},
    "beam_size": {"name": "beam_name_auto", "color": 2},
    "beam_id": {"name": "main_beam_id_auto", "color": 4},
    "cantilever_beam_id": {"name": "cantilever_beam_id_auto", "color": 6},
    "edge_beam_id": {"name": "edge_beam_id_auto", "color": 3},
    "secondary_beam_id": {"name": "secondary_beam_id_auto", "color": 5},
    "validation_beam": {"name": "main_beam_validation_auto", "color": 6, "width": 50.0},
    "validation_size": {"name": "beam_validation_name_auto", "color": 6},
    "validation_id": {"name": "main_beam_validation_id_auto", "color": 6},
}

LEGACY_CLEAR_LAYERS = [
    "edge_beam_line_auto",
    "edge_beam_id_auto",
]


def beam_output_keys(beam):
    if beam.get("generation_source") == "axis_validation_repair":
        return ("validation_beam", "validation_size", "validation_id")
    if beam.get("beam_type") == "cantilever_beam":
        return ("cantilever_beam", "beam_size", "cantilever_beam_id")
    if beam.get("beam_type") == "edge_beam":
        return ("edge_beam", "beam_size", "edge_beam_id")
    if beam.get("beam_type") == "secondary_beam":
        return ("secondary_beam", "beam_size", "secondary_beam_id")
    return ("main_beam", "beam_size", "beam_id")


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


def draw_beam(model, beam, layer_name, width):
    pline = add_lwpolyline(model, beam["centerline"], closed=False)
    pline.Layer = layer_name
    try:
        pline.ConstantWidth = float(width)
    except Exception:
        pass
    return pline


def draw_text(model, beam, text_value, layer_name, text_height, offset_y=0.0):
    start, end = beam["centerline"]
    x = (float(start[0]) + float(end[0])) / 2.0
    y = (float(start[1]) + float(end[1])) / 2.0 + float(offset_y)
    text = model.AddText(text_value, APoint(x, y, 0.0), text_height)
    text.Layer = layer_name
    return text


def build_primary_main_beam_sets(geometry, floor_prefix=None):
    axes = geometry["axes"]
    columns = geometry["columns"]
    beams = build_main_beams_from_axes(columns, axes, floor_prefix=floor_prefix)
    validation_beams = build_axis_validation_repair_beams(
        columns,
        axes,
        beams,
        look_lines=geometry["look_lines"],
        opening_regions=geometry["opening_regions"],
        floor_prefix=floor_prefix,
    )
    return beams, validation_beams


def draw_floor_layout(doc, layout):
    model = doc.ModelSpace
    beam_count = 0
    size_count = 0
    id_count = 0
    validation_count = 0
    validation_size_count = 0
    validation_id_count = 0
    cantilever_count = 0
    cantilever_size_count = 0
    cantilever_id_count = 0
    edge_count = 0
    edge_size_count = 0
    edge_id_count = 0
    secondary_count = 0
    secondary_size_count = 0
    secondary_id_count = 0

    for beam in layout["main_beams"]:
        line_key, size_key, id_key = beam_output_keys(beam)
        draw_beam(model, beam, OUTPUT_LAYERS[line_key]["name"], OUTPUT_LAYERS[line_key]["width"])
        beam_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS[size_key]["name"], 250.0, offset_y=0.0)
            size_count += 1
        beam_id = beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS[id_key]["name"], 220.0, offset_y=-260.0)
            id_count += 1

    for beam in layout["validation_beams"]:
        line_key, size_key, id_key = beam_output_keys(beam)
        draw_beam(model, beam, OUTPUT_LAYERS[line_key]["name"], OUTPUT_LAYERS[line_key]["width"])
        validation_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS[size_key]["name"], 250.0, offset_y=0.0)
            validation_size_count += 1
        beam_id = beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS[id_key]["name"], 220.0, offset_y=-260.0)
            validation_id_count += 1

    for beam in layout["cantilever_beams"]:
        line_key, size_key, id_key = beam_output_keys(beam)
        draw_beam(model, beam, OUTPUT_LAYERS[line_key]["name"], OUTPUT_LAYERS[line_key]["width"])
        cantilever_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS[size_key]["name"], 250.0, offset_y=0.0)
            cantilever_size_count += 1
        beam_id = cantilever_beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS[id_key]["name"], 220.0, offset_y=-260.0)
            cantilever_id_count += 1

    for beam in layout["edge_beams"]:
        line_key, size_key, id_key = beam_output_keys(beam)
        draw_beam(model, beam, OUTPUT_LAYERS[line_key]["name"], OUTPUT_LAYERS[line_key]["width"])
        edge_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS[size_key]["name"], 250.0, offset_y=0.0)
            edge_size_count += 1
        beam_id = edge_beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS[id_key]["name"], 220.0, offset_y=-260.0)
            edge_id_count += 1

    for beam in layout["secondary_beams"]:
        line_key, size_key, id_key = beam_output_keys(beam)
        draw_beam(model, beam, OUTPUT_LAYERS[line_key]["name"], OUTPUT_LAYERS[line_key]["width"])
        secondary_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS[size_key]["name"], 250.0, offset_y=0.0)
            secondary_size_count += 1
        beam_id = secondary_beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS[id_key]["name"], 220.0, offset_y=-260.0)
            secondary_id_count += 1

    return {
        "beams": beam_count,
        "beam_sizes": size_count,
        "beam_ids": id_count,
        "validation_beams": validation_count,
        "validation_sizes": validation_size_count,
        "validation_ids": validation_id_count,
        "cantilever_beams": cantilever_count,
        "cantilever_sizes": cantilever_size_count,
        "cantilever_ids": cantilever_id_count,
        "edge_beams": edge_count,
        "edge_sizes": edge_size_count,
        "edge_ids": edge_id_count,
        "secondary_beams": secondary_count,
        "secondary_sizes": secondary_size_count,
        "secondary_ids": secondary_id_count,
    }


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    for cfg in OUTPUT_LAYERS.values():
        ensure_layer(doc, cfg["name"], cfg["color"])
    removed = clear_layers(doc, [cfg["name"] for cfg in OUTPUT_LAYERS.values()] + LEGACY_CLEAR_LAYERS)
    geometry = extract_layout_geometry(doc)
    layout = build_floor_layout(geometry, floor_prefix=resolve_floor_prefix(doc_name=getattr(doc, "Name", "")), doc_name=getattr(doc, "Name", ""))
    counts = draw_floor_layout(doc, layout)
    try:
        doc.Regen(1)
    except Exception:
        pass
    print("doc", doc.Name)
    print("removed", removed)
    for key, value in counts.items():
        print(key, value)
if __name__ == "__main__":
    main()
