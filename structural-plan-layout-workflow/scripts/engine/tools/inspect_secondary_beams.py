# -*- coding: utf-8 -*-
import os
import sys
from collections import Counter

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from cad_axes_columns import detect_regions_from_lines
from cad_axes_columns import build_axis_boundary_polygon
from cantilever_layout import build_cantilever_beams
from edge_beam_layout import build_edge_beams
from main_beam_layout import attach_hosting_axes, build_axis_validation_repair_beams, build_main_beams_from_axes
from secondary_beam_layout import build_secondary_beams
from slab_topology import build_slabs_from_beams
from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_layout_geometry, resolve_target_document
from wall_centerline import build_wall_centerlines, extract_wall_geometries


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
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
    boundary = build_axis_boundary_polygon(axes, offset=2000.0)
    cantilever_beams = build_cantilever_beams(
        attached_columns,
        main_beams + validation_beams,
        geometry["look_lines"],
        boundary_polygon=boundary,
        opening_regions=geometry["opening_regions"],
    )
    edge_beams = build_edge_beams(
        geometry["look_lines"],
        boundary_polygon=boundary,
        main_beams=main_beams + validation_beams,
        cantilever_beams=cantilever_beams,
        existing_edge_beams=[],
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
    )
    all_beams = main_beams + validation_beams + cantilever_beams + edge_beams
    slabs = build_slabs_from_beams(all_beams)
    beam_regions = detect_regions_from_lines(
        [{"layer": "beam", "start": beam["start"], "end": beam["end"]} for beam in all_beams],
        target_layers={"beam"},
    )
    walls, openings = extract_wall_geometries(geometry)
    centerlines = build_wall_centerlines(walls, openings)
    secondary_beams = build_secondary_beams(
        None,
        centerlines,
        all_beams,
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
    )

    print("doc", doc.Name)
    print("slabs", len(slabs))
    print("walls", len(walls))
    print("centerlines", len(centerlines))
    print("secondary_beams", len(secondary_beams))
    print("beam_regions", len(beam_regions))
    angle_counts = Counter()
    for beam in all_beams:
        start = beam["start"]
        end = beam["end"]
        dx = float(end[0]) - float(start[0])
        dy = float(end[1]) - float(start[1])
        angle = round((__import__("math").degrees(__import__("math").atan2(dy, dx)) % 180.0), 1)
        angle_counts[angle] += 1
    print("beam_angles", angle_counts.most_common(10))
    for idx, slab in enumerate(slabs[:10], start=1):
        print("slab", idx, slab["center"], slab["short_span_direction"], slab["polygon"])
    for idx, centerline in enumerate(centerlines[:20], start=1):
        print("centerline", idx, centerline)
    for idx, beam in enumerate(secondary_beams[:20], start=1):
        print("secondary", idx, beam)


if __name__ == "__main__":
    main()
