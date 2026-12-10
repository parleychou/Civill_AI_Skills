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


def main():
    slab_index = int(sys.argv[1]) if len(sys.argv) > 1 else 4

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
    current_beams = list(beams + validation_beams + cantilever_beams + edge_beams)
    slabs = build_slabs_from_beams(current_beams)
    slab = slabs[slab_index - 1]
    walls, openings = extract_wall_geometries(geometry)
    centerlines = build_wall_centerlines(walls, openings)
    generated = []
    seen = {secondary._beam_key(beam) for beam in current_beams if "start" in beam and "end" in beam}

    def recurse(current_slab, depth=0):
        indent = "  " * depth
        print(indent + "slab", [round(v, 3) for v in current_slab["center"]], "short", [round(v, 6) for v in current_slab["short_span_direction"]])
        beam = secondary._pick_next_wall_beam(
            [current_slab],
            centerlines,
            seen,
            existing_beams=current_beams,
            stair_regions=geometry.get("stair_regions", []),
            opening_regions=geometry.get("opening_regions", []),
        )
        if beam is None:
            print(indent + "no wall candidate")
            return
        print(indent + "beam", [round(v, 3) for v in beam["start"]], [round(v, 3) for v in beam["end"]], "wall_thickness", beam.get("wall_thickness"))
        generated.append(beam)
        seen.add(secondary._beam_key(beam))
        current_beams.append(beam)
        updated_slabs = build_slabs_from_beams(current_beams)
        child_slabs = [
            candidate
            for candidate in updated_slabs
            if secondary._beam_on_slab_boundary(candidate, beam) and not secondary._same_polygon(candidate, current_slab)
        ]
        child_slabs.sort(key=lambda item: (round(float(item["center"][0]), 3), round(float(item["center"][1]), 3)))
        for child in child_slabs:
            recurse(child, depth + 1)

    print("root slab", slab_index, [round(v, 3) for v in slab["center"]], slab["polygon"])
    recurse(slab)
    print("generated", len(generated))


if __name__ == "__main__":
    main()
