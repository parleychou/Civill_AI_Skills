# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import APoint, Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from cantilever_layout import beam_number_label as cantilever_beam_number_label
from floor_layout_pipeline import build_floor_layout
from floor_naming import resolve_floor_prefix
from main_beam_layout import beam_number_label
from tools.draw_axes_and_columns import TARGET_DWG_NAME, ensure_layer, extract_layout_geometry, resolve_target_document
from tools.draw_main_beams import clear_layers, draw_beam, draw_text


OUTPUT_LAYERS = {
    "main_beam": {"name": "main_beam_line_auto", "color": 1, "width": 50.0},
    "cantilever_beam": {"name": "cantilever_beam_line_auto", "color": 6, "width": 50.0},
    "beam_size": {"name": "beam_name_auto", "color": 2},
    "beam_id": {"name": "main_beam_id_auto", "color": 4},
    "cantilever_beam_id": {"name": "cantilever_beam_id_auto", "color": 6},
    "edge_beam": {"name": "edge_beam_line_auto", "color": 3, "width": 50.0},
    "edge_beam_id": {"name": "edge_beam_id_auto", "color": 3},
}


def build_beam_sets_without_edge(geometry, floor_prefix=None, doc_name=None):
    layout = build_floor_layout(geometry, floor_prefix=floor_prefix, doc_name=doc_name)
    return {
        "main_beams": layout["main_beams"],
        "validation_beams": layout["validation_beams"],
        "cantilever_beams": layout["cantilever_beams"],
    }


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    for cfg in OUTPUT_LAYERS.values():
        ensure_layer(doc, cfg["name"], cfg["color"])
    removed = clear_layers(doc, [cfg["name"] for cfg in OUTPUT_LAYERS.values()])
    geometry = extract_layout_geometry(doc)
    beam_sets = build_beam_sets_without_edge(
        geometry,
        floor_prefix=resolve_floor_prefix(doc_name=getattr(doc, "Name", "")),
        doc_name=getattr(doc, "Name", ""),
    )
    beams = beam_sets["main_beams"]
    validation_beams = beam_sets["validation_beams"]
    cantilever_beams = beam_sets["cantilever_beams"]
    model = doc.ModelSpace
    for beam in beams + validation_beams:
        draw_beam(model, beam, OUTPUT_LAYERS["main_beam"]["name"], OUTPUT_LAYERS["main_beam"]["width"])
        label = beam.get("section", {}).get("label", "")
        if label:
            draw_text(model, beam, label, OUTPUT_LAYERS["beam_size"]["name"], 250.0, offset_y=0.0)
        beam_id = beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS["beam_id"]["name"], 220.0, offset_y=-260.0)
    for beam in cantilever_beams:
        draw_beam(model, beam, OUTPUT_LAYERS["cantilever_beam"]["name"], OUTPUT_LAYERS["cantilever_beam"]["width"])
        label = beam.get("section", {}).get("label", "")
        if label:
            draw_text(model, beam, label, OUTPUT_LAYERS["beam_size"]["name"], 250.0, offset_y=0.0)
        beam_id = cantilever_beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS["cantilever_beam_id"]["name"], 220.0, offset_y=-260.0)
    try:
        doc.Regen(1)
    except Exception:
        pass
    print("doc", doc.Name)
    print("removed", removed)
    print("main_beams", len(beams))
    print("validation_beams", len(validation_beams))
    print("cantilever_beams", len(cantilever_beams))
    print("edge_beams", 0)


if __name__ == "__main__":
    main()
