# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_layout_geometry, resolve_target_document
from wall_centerline import analyze_wall_geometries, build_wall_centerlines, extract_wall_geometries
def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    geometry = extract_layout_geometry(doc)
    analysis = analyze_wall_geometries(geometry)
    walls, openings = extract_wall_geometries(geometry)
    centerlines = build_wall_centerlines(walls, openings)

    print("doc", doc.Name)
    print("wall_lines", len(geometry.get("wall_lines", [])))
    print("wall_polylines", len(geometry.get("wall_polylines", [])))
    print("door_window_lines", len(geometry.get("door_window_lines", [])))
    print("door_window_polylines", len(geometry.get("door_window_polylines", [])))
    print("merged_wall_lines", len(analysis.get("merged_lines", [])))
    print("walls", len(walls))
    print("openings", len(openings))
    print("centerlines", len(centerlines))
    unmatched = analysis.get("unmatched_lines", [])
    print("unmatched_wall_lines", len(unmatched))
    reason_counts = {}
    for item in unmatched:
        reason = item.get("reason", "unknown")
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
    for reason in sorted(reason_counts):
        print("unmatched_reason", reason, reason_counts[reason])
    for idx, line in enumerate(geometry.get("wall_lines", [])[:10], start=1):
        print("wall_line", idx, line)
    for idx, wall in enumerate(walls[:10], start=1):
        print("wall", idx, wall)
    for idx, centerline in enumerate(centerlines[:10], start=1):
        print("centerline", idx, centerline)
    for idx, unmatched_item in enumerate(unmatched[:20], start=1):
        print("unmatched", idx, unmatched_item)


if __name__ == "__main__":
    main()
