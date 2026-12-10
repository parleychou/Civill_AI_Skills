# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from floor_layout_pipeline import build_floor_layout
from floor_naming import resolve_floor_prefix
from tools.draw_axes_and_columns import TARGET_DWG_NAME, ensure_layer, extract_layout_geometry, resolve_target_document
from tools.draw_main_beams import OUTPUT_LAYERS, beam_output_keys, clear_layers, draw_beam, draw_text
from main_beam_layout import beam_number_label
from cantilever_layout import beam_number_label as cantilever_beam_number_label
from edge_beam_layout import beam_number_label as edge_beam_number_label


PRIMARY_EDGE_LAYERS = [
    OUTPUT_LAYERS["main_beam"]["name"],
    OUTPUT_LAYERS["beam_size"]["name"],
    OUTPUT_LAYERS["beam_id"]["name"],
    OUTPUT_LAYERS["validation_beam"]["name"],
    OUTPUT_LAYERS["validation_size"]["name"],
    OUTPUT_LAYERS["validation_id"]["name"],
    OUTPUT_LAYERS["cantilever_beam"]["name"],
    OUTPUT_LAYERS["cantilever_beam_id"]["name"],
    OUTPUT_LAYERS["edge_beam"]["name"],
    OUTPUT_LAYERS["edge_beam_id"]["name"],
]


def build_beam_sets_through_edge(geometry, floor_prefix=None, doc_name=None):
    layout = build_floor_layout(geometry, floor_prefix=floor_prefix, doc_name=doc_name)
    return {
        "main_beams": layout["main_beams"],
        "validation_beams": layout["validation_beams"],
        "cantilever_beams": layout["cantilever_beams"],
        "edge_beams": layout["edge_beams"],
    }


def beam_id_label(beam):
    if beam.get("beam_type") == "cantilever_beam":
        return cantilever_beam_number_label(beam)
    if beam.get("beam_type") == "edge_beam":
        return edge_beam_number_label(beam)
    return beam_number_label(beam)


def draw_beam_group(model, beams):
    beam_count = 0
    size_count = 0
    id_count = 0
    for beam in beams:
        line_key, size_key, id_key = beam_output_keys(beam)
        draw_beam(model, beam, OUTPUT_LAYERS[line_key]["name"], OUTPUT_LAYERS[line_key]["width"])
        beam_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS[size_key]["name"], 250.0, offset_y=0.0)
            size_count += 1
        beam_id = beam_id_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS[id_key]["name"], 220.0, offset_y=-260.0)
            id_count += 1
    return beam_count, size_count, id_count


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    for cfg in OUTPUT_LAYERS.values():
        ensure_layer(doc, cfg["name"], cfg["color"])
    removed = clear_layers(doc, PRIMARY_EDGE_LAYERS)
    geometry = extract_layout_geometry(doc)
    floor_prefix = resolve_floor_prefix(doc_name=getattr(doc, "Name", ""))
    beam_sets = build_beam_sets_through_edge(geometry, floor_prefix=floor_prefix, doc_name=getattr(doc, "Name", ""))

    model = doc.ModelSpace
    main_count, main_size_count, main_id_count = draw_beam_group(
        model, beam_sets["main_beams"] + beam_sets["validation_beams"]
    )
    cantilever_count, cantilever_size_count, cantilever_id_count = draw_beam_group(model, beam_sets["cantilever_beams"])
    edge_count, edge_size_count, edge_id_count = draw_beam_group(model, beam_sets["edge_beams"])

    try:
        doc.Regen(1)
    except Exception:
        pass

    print("doc", doc.Name)
    print("removed", removed)
    print("main_and_validation_beams", main_count)
    print("main_and_validation_sizes", main_size_count)
    print("main_and_validation_ids", main_id_count)
    print("cantilever_beams", cantilever_count)
    print("cantilever_sizes", cantilever_size_count)
    print("cantilever_ids", cantilever_id_count)
    print("edge_beams", edge_count)
    print("edge_sizes", edge_size_count)
    print("edge_ids", edge_id_count)


if __name__ == "__main__":
    main()
