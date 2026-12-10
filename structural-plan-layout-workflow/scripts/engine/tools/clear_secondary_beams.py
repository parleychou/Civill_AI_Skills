import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from secondary_beam_layout import beam_number_label as secondary_beam_number_label, build_secondary_beams
from tools.draw_main_beams import OUTPUT_LAYERS, clear_layers
from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_layout_geometry, resolve_target_document
from cad_axes_columns import build_axis_boundary_polygon
from cantilever_layout import build_cantilever_beams
from edge_beam_layout import build_edge_beams
from main_beam_layout import attach_hosting_axes, build_axis_validation_repair_beams, build_main_beams_from_axes
from wall_centerline import build_wall_centerlines, extract_wall_geometries


def midpoint(line):
    start, end = line
    return [(float(start[0]) + float(end[0])) / 2.0, (float(start[1]) + float(end[1])) / 2.0]


def distance(point_a, point_b):
    dx = float(point_a[0]) - float(point_b[0])
    dy = float(point_a[1]) - float(point_b[1])
    return (dx * dx + dy * dy) ** 0.5


def compute_secondary_beams(doc):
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
    boundary_polygon = build_axis_boundary_polygon(axes, offset=2000.0)
    cantilever_beams = build_cantilever_beams(
        attached_columns,
        main_beams + validation_beams,
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        opening_regions=geometry["opening_regions"],
    )
    edge_beams = build_edge_beams(
        geometry["look_lines"],
        boundary_polygon=boundary_polygon,
        main_beams=main_beams + validation_beams,
        cantilever_beams=cantilever_beams,
        existing_edge_beams=[],
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
    )
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    return build_secondary_beams(
        slabs=None,
        wall_centerlines=wall_centerlines,
        existing_beams=main_beams + validation_beams + cantilever_beams + edge_beams,
        stair_regions=geometry.get("stair_regions", []),
        opening_regions=geometry.get("opening_regions", []),
    )


def remove_secondary_size_texts(doc, secondary_beams, tol=300.0):
    model = doc.ModelSpace
    entities = []
    for idx in range(model.Count):
        try:
            entities.append(model.Item(idx))
        except Exception:
            continue
    target_layer = OUTPUT_LAYERS["beam_size"]["name"]
    secondary_midpoints = [midpoint(beam["centerline"]) for beam in secondary_beams]
    secondary_labels = {beam.get("section", {}).get("label", "") for beam in secondary_beams if beam.get("section", {}).get("label", "")}
    removed = 0
    for entity in entities:
        try:
            if getattr(entity, "Layer", "") != target_layer:
                continue
            if getattr(entity, "ObjectName", "") != "AcDbText":
                continue
            text = getattr(entity, "TextString", "")
            if text not in secondary_labels:
                continue
            point = list(entity.InsertionPoint)
            if min(distance(point, center) for center in secondary_midpoints) > tol:
                continue
            entity.Delete()
            removed += 1
        except Exception:
            continue
    return removed


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    secondary_beams = compute_secondary_beams(doc)
    removed_lines_and_ids = clear_layers(
        doc,
        [
            OUTPUT_LAYERS["secondary_beam"]["name"],
            OUTPUT_LAYERS["secondary_beam_id"]["name"],
        ],
    )
    removed_size_texts = remove_secondary_size_texts(doc, secondary_beams)
    try:
        doc.Regen(1)
    except Exception:
        pass
    print("doc", doc.Name)
    print("secondary_beams_computed", len(secondary_beams))
    print("removed_lines_and_ids", removed_lines_and_ids)
    print("removed_size_texts", removed_size_texts)


if __name__ == "__main__":
    main()
