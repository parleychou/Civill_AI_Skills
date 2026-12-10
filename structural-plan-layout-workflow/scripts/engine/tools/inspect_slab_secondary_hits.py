# -*- coding: utf-8 -*-
import os
import sys


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


import secondary_beam_layout as secondary
from cad_axes_columns import build_axis_boundary_polygon
from cantilever_layout import build_cantilever_beams
from edge_beam_layout import build_edge_beams
from main_beam_layout import attach_hosting_axes, build_axis_validation_repair_beams, build_main_beams_from_axes
from pyautocad import Autocad
from slab_topology import build_slabs_from_beams
from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_layout_geometry, resolve_target_document
from wall_centerline import build_wall_centerlines, extract_wall_geometries


def _midpoint(beam):
    return [
        (float(beam["start"][0]) + float(beam["end"][0])) / 2.0,
        (float(beam["start"][1]) + float(beam["end"][1])) / 2.0,
    ]


def main():
    slab_index = int(sys.argv[1]) if len(sys.argv) > 1 else 17

    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    geometry = extract_layout_geometry(doc)
    axes = geometry["axes"]
    columns = geometry["columns"]
    beams = build_main_beams_from_axes(columns, axes)
    validation_beams = build_axis_validation_repair_beams(
        columns,
        axes,
        beams,
        look_lines=geometry["look_lines"],
        opening_regions=geometry["opening_regions"],
    )
    attached_columns = attach_hosting_axes(columns, axes)
    boundary_polygon = build_axis_boundary_polygon(axes, offset=2000.0)
    cantilever_beams = build_cantilever_beams(
        attached_columns,
        beams + validation_beams,
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        opening_regions=geometry["opening_regions"],
    )
    edge_beams = build_edge_beams(
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        main_beams=beams + validation_beams,
        cantilever_beams=cantilever_beams,
        existing_edge_beams=[],
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
    )
    slabs = build_slabs_from_beams(beams + validation_beams + cantilever_beams + edge_beams)
    slab = slabs[slab_index - 1]
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    secondary_beams = secondary.build_secondary_beams(
        None,
        wall_centerlines,
        beams + validation_beams + cantilever_beams + edge_beams,
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
    )

    print("slab", slab_index, slab["center"], slab["polygon"])
    hits = [beam for beam in secondary_beams if secondary._point_in_polygon(_midpoint(beam), slab["polygon"])]
    print("hits", len(hits))
    for beam in hits:
        print(beam["id"], beam["generation_source"], beam["start"], beam["end"], beam.get("wall_thickness"), beam.get("overlap_length"))


if __name__ == "__main__":
    main()
