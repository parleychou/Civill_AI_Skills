# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from main_beam_layout import beam_number_label
from tools.draw_axes_and_columns import TARGET_DWG_NAME, ensure_layer, extract_layout_geometry, resolve_target_document
from tools.draw_main_beams import build_primary_main_beam_sets, clear_layers, draw_beam, draw_text


OUTPUT_LAYERS = {
    "main_beam": {"name": "main_beam_line_auto", "color": 1, "width": 50.0},
    "beam_size": {"name": "beam_name_auto", "color": 2},
    "beam_id": {"name": "main_beam_id_auto", "color": 4},
    "validation_beam": {"name": "main_beam_validation_auto", "color": 6, "width": 50.0},
    "validation_size": {"name": "beam_validation_name_auto", "color": 6},
    "validation_id": {"name": "main_beam_validation_id_auto", "color": 6},
}


def draw_beam_set(model, beams, line_key, size_key, id_key):
    beam_count = 0
    size_count = 0
    id_count = 0
    for beam in beams:
        draw_beam(model, beam, OUTPUT_LAYERS[line_key]["name"], OUTPUT_LAYERS[line_key]["width"])
        beam_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS[size_key]["name"], 250.0, offset_y=0.0)
            size_count += 1
        label = beam_number_label(beam)
        if label:
            draw_text(model, beam, label, OUTPUT_LAYERS[id_key]["name"], 220.0, offset_y=-260.0)
            id_count += 1
    return beam_count, size_count, id_count


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    for cfg in OUTPUT_LAYERS.values():
        ensure_layer(doc, cfg["name"], cfg["color"])
    removed = clear_layers(doc, [cfg["name"] for cfg in OUTPUT_LAYERS.values()])
    geometry = extract_layout_geometry(doc)
    beams, validation_beams = build_primary_main_beam_sets(geometry)

    model = doc.ModelSpace
    beam_count, size_count, id_count = draw_beam_set(model, beams, "main_beam", "beam_size", "beam_id")
    validation_count, validation_size_count, validation_id_count = draw_beam_set(
        model,
        validation_beams,
        "validation_beam",
        "validation_size",
        "validation_id",
    )
    try:
        doc.Regen(1)
    except Exception:
        pass
    print("doc", doc.Name)
    print("removed", removed)
    print("main_beams", beam_count)
    print("main_beam_sizes", size_count)
    print("main_beam_ids", id_count)
    print("validation_beams", validation_count)
    print("validation_sizes", validation_size_count)
    print("validation_ids", validation_id_count)


if __name__ == "__main__":
    main()
