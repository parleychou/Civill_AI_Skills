# -*- coding: utf-8 -*-
import os
import sys
import time

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from floor_alignment import compute_axis_alignment_translation
from floor_layout_pipeline import build_floor_layout
from tools.draw_axes_and_columns import extract_layout_geometry, resolve_target_document
from wall_centerline import build_wall_centerlines, extract_wall_geometries
from top_floor_beam_inheritance import _translate_beam_to_target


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


def point_in_polygon(point, polygon):
    x = float(point[0])
    y = float(point[1])
    inside = False
    for index, start in enumerate(polygon):
        end = polygon[(index + 1) % len(polygon)]
        x1 = float(start[0])
        y1 = float(start[1])
        x2 = float(end[0])
        y2 = float(end[1])
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1):
            inside = not inside
    return inside


def segment_inside_polygon(start, end, polygon):
    for ratio in (0.0, 0.25, 0.5, 0.75, 1.0):
        point = [
            float(start[0]) + (float(end[0]) - float(start[0])) * ratio,
            float(start[1]) + (float(end[1]) - float(start[1])) * ratio,
        ]
        if not point_in_polygon(point, polygon):
            return False
    return True


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc6 = retry_com(lambda: resolve_target_document(acad, "6F"), "resolve 6F")
    doc7 = retry_com(lambda: resolve_target_document(acad, "7F"), "resolve 7F")
    geometry6 = retry_com(lambda: extract_layout_geometry(doc6), "extract 6F")
    geometry7 = retry_com(lambda: extract_layout_geometry(doc7), "extract 7F")

    layout6 = build_floor_layout(geometry6, doc_name="6F.dwg")
    layout7 = build_floor_layout(geometry7, doc_name="7F.dwg", lower_layout=layout6, is_top_floor=True)

    walls6, openings6 = extract_wall_geometries(geometry6)
    wall_centerlines6 = build_wall_centerlines(walls6, openings6)
    transform = compute_axis_alignment_translation(layout7.get("axes", []), layout6.get("axes", []))
    mapped_sec6 = [_translate_beam_to_target(beam, transform) for beam in layout6.get("secondary_beams", [])]
    mapped_walls6 = [_translate_beam_to_target(wall, transform) for wall in wall_centerlines6]
    upper_slabs = layout7.get("roof_target_slabs", layout7.get("slabs", []))
    sec7 = layout7.get("secondary_beams", [])

    print("upper_target_slabs", len(upper_slabs))
    for index, upper_slab in enumerate(upper_slabs, start=1):
        upper_polygon = upper_slab.get("polygon") or []
        lower_wall_count = 0
        lower_sec_count = 0
        upper_sec_count = 0
        if upper_polygon:
            lower_wall_count = sum(
                1
                for wall in mapped_walls6
                if segment_inside_polygon(wall["start"], wall["end"], upper_polygon)
            )
            lower_sec_count = sum(
                1
                for beam in mapped_sec6
                if segment_inside_polygon(beam["start"], beam["end"], upper_polygon)
            )
            upper_sec_count = sum(
                1
                for beam in sec7
                if segment_inside_polygon(beam["start"], beam["end"], upper_polygon)
            )
        print(
            "slab",
            index,
            "center",
            upper_slab.get("center"),
            "lower_walls",
            lower_wall_count,
            "lower_secondary",
            lower_sec_count,
            "upper_secondary",
            upper_sec_count,
        )
        if lower_sec_count != upper_sec_count and upper_polygon:
            print(" slab_polygon", upper_polygon)
            for beam in mapped_sec6:
                if segment_inside_polygon(beam["start"], beam["end"], upper_polygon):
                    print("  lower_full", beam.get("id"), beam["start"], beam["end"])
            for beam in mapped_sec6:
                midpoint = [
                    (float(beam["start"][0]) + float(beam["end"][0])) / 2.0,
                    (float(beam["start"][1]) + float(beam["end"][1])) / 2.0,
                ]
                if point_in_polygon(midpoint, upper_polygon):
                    print("  lower_mid", beam.get("id"), beam["start"], beam["end"], "mid", midpoint)
            for beam in sec7:
                midpoint = [
                    (float(beam["start"][0]) + float(beam["end"][0])) / 2.0,
                    (float(beam["start"][1]) + float(beam["end"][1])) / 2.0,
                ]
                if point_in_polygon(midpoint, upper_polygon) or segment_inside_polygon(beam["start"], beam["end"], upper_polygon):
                    print("  upper", beam.get("id"), beam["start"], beam["end"], "src", beam.get("generation_source"))


if __name__ == "__main__":
    main()
