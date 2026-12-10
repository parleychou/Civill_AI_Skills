import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from floor_naming import resolve_floor_prefix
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
    floor_prefix = resolve_floor_prefix(doc_name=getattr(doc, "Name", ""))

    axes = geometry["axes"]
    columns = geometry["columns"]
    boundary_polygon = build_axis_boundary_polygon(axes, offset=2000.0)

    main_beams = build_main_beams_from_axes(columns, axes, floor_prefix=floor_prefix)
    validation_beams = build_axis_validation_repair_beams(
        columns,
        axes,
        main_beams,
        look_lines=geometry["look_lines"],
        opening_regions=geometry["opening_regions"],
        floor_prefix=floor_prefix,
    )
    attached_columns = attach_hosting_axes(columns, axes)
    cantilever_beams = build_cantilever_beams(
        attached_columns,
        main_beams + validation_beams,
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        opening_regions=geometry["opening_regions"],
        floor_prefix=floor_prefix,
    )
    edge_beams = build_edge_beams(
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        main_beams=main_beams + validation_beams,
        cantilever_beams=cantilever_beams,
        existing_edge_beams=[],
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
        floor_prefix=floor_prefix,
    )
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    secondary_beams = build_secondary_beams(
        slabs=None,
        wall_centerlines=wall_centerlines,
        existing_beams=main_beams + validation_beams + cantilever_beams + edge_beams,
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
        floor_prefix=floor_prefix,
    )
    slabs = build_slabs_from_beams(main_beams + validation_beams + cantilever_beams + edge_beams)

    print("doc", doc.Name)
    print("step1_axes", len(axes))
    print("step1_boundary_points", len(boundary_polygon))
    print("step2_columns", len(columns))
    print("step2_main_beams", len(main_beams))
    print("step2_validation_beams", len(validation_beams))
    print("step3_cantilever_beams", len(cantilever_beams))
    print("step4_edge_beams", len(edge_beams))
    print("step5_walls", len(walls))
    print("step5_wall_centerlines", len(wall_centerlines))
    print("step6_slabs", len(slabs))
    print("step6_secondary_beams", len(secondary_beams))


if __name__ == "__main__":
    main()
