# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from cad_axes_columns import build_axis_boundary_polygon, convex_hull
from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_axes_and_columns, resolve_target_document


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    axes, _ = extract_axes_and_columns(doc)
    pts = [tuple(axis["start"]) for axis in axes] + [tuple(axis["end"]) for axis in axes]
    hull = convex_hull(pts)
    boundary = build_axis_boundary_polygon(axes, 2000.0)
    print("hull_count", len(hull))
    for idx, point in enumerate(hull, start=1):
        print("hull", idx, point)
    print("boundary_count", len(boundary))
    for idx, point in enumerate(boundary, start=1):
        print("boundary", idx, point)


if __name__ == "__main__":
    main()
