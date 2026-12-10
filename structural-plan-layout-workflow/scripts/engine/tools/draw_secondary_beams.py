import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from floor_layout_pipeline import build_floor_layout
from floor_naming import resolve_floor_prefix
from secondary_beam_layout import beam_number_label as secondary_beam_number_label, build_secondary_beams
from tools.draw_axes_and_columns import TARGET_DWG_NAME, ensure_layer, extract_layout_geometry, resolve_target_document
from tools.clear_secondary_beams import remove_secondary_size_texts
from tools.draw_main_beams import OUTPUT_LAYERS, clear_layers, draw_beam, draw_text


def build_secondary_beam_set(geometry, floor_prefix=None, doc_name=None):
    layout = build_floor_layout(geometry, floor_prefix=floor_prefix, doc_name=doc_name)
    return layout["secondary_beams"]


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    ensure_layer(doc, OUTPUT_LAYERS["secondary_beam"]["name"], OUTPUT_LAYERS["secondary_beam"]["color"])
    ensure_layer(doc, OUTPUT_LAYERS["secondary_beam_id"]["name"], OUTPUT_LAYERS["secondary_beam_id"]["color"])
    ensure_layer(doc, OUTPUT_LAYERS["beam_size"]["name"], OUTPUT_LAYERS["beam_size"]["color"])

    geometry = extract_layout_geometry(doc)
    floor_prefix = resolve_floor_prefix(doc_name=getattr(doc, "Name", ""))
    secondary_beams = build_secondary_beam_set(
        geometry,
        floor_prefix=floor_prefix,
        doc_name=getattr(doc, "Name", ""),
    )

    removed = clear_layers(
        doc,
        [
            OUTPUT_LAYERS["secondary_beam"]["name"],
            OUTPUT_LAYERS["secondary_beam_id"]["name"],
        ],
    )
    removed_size_texts = remove_secondary_size_texts(doc, secondary_beams)

    model = doc.ModelSpace
    line_count = 0
    size_count = 0
    id_count = 0
    for beam in secondary_beams:
        draw_beam(model, beam, OUTPUT_LAYERS["secondary_beam"]["name"], OUTPUT_LAYERS["secondary_beam"]["width"])
        line_count += 1
        section_label = beam.get("section", {}).get("label", "")
        if section_label:
            draw_text(model, beam, section_label, OUTPUT_LAYERS["beam_size"]["name"], 250.0, offset_y=0.0)
            size_count += 1
        beam_id = secondary_beam_number_label(beam)
        if beam_id:
            draw_text(model, beam, beam_id, OUTPUT_LAYERS["secondary_beam_id"]["name"], 220.0, offset_y=-260.0)
            id_count += 1
    try:
        doc.Regen(1)
    except Exception:
        pass
    print("doc", doc.Name)
    print("removed", removed)
    print("removed_size_texts", removed_size_texts)
    print("secondary_beams", line_count)
    print("secondary_sizes", size_count)
    print("secondary_ids", id_count)


if __name__ == "__main__":
    main()
