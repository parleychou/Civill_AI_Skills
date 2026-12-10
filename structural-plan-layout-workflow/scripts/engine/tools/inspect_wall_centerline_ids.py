# -*- coding: utf-8 -*-
import math
import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_layout_geometry, resolve_target_document
from wall_centerline import _axis_interval, _line_payload, build_wall_centerlines, extract_wall_geometries


TARGET_IDS = [166, 167, 168]
NEIGHBOR_LIMIT = 12


def _midpoint(line):
    return [
        (float(line["start"][0]) + float(line["end"][0])) / 2.0,
        (float(line["start"][1]) + float(line["end"][1])) / 2.0,
    ]


def _distance(point_a, point_b):
    return math.hypot(float(point_a[0]) - float(point_b[0]), float(point_a[1]) - float(point_b[1]))


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    geometry = extract_layout_geometry(doc)
    walls, openings = extract_wall_geometries(geometry)
    centerlines = build_wall_centerlines(walls, openings)

    print("doc", doc.Name)
    print("centerlines", len(centerlines))
    for target_id in TARGET_IDS:
        if target_id < 1 or target_id > len(centerlines):
            print("missing", target_id)
            continue
        target = centerlines[target_id - 1]
        target_payload = _line_payload(target)
        target_mid = _midpoint(target)
        print("target", target_id, target)
        print("target_payload", target_id, target_payload, "axis_interval", _axis_interval(target_payload))
        neighbors = []
        for idx, line in enumerate(centerlines, start=1):
            if idx == target_id:
                continue
            payload = _line_payload(line)
            if payload is None:
                continue
            gap = max(
                _axis_interval(payload)[0] - _axis_interval(target_payload)[1],
                _axis_interval(target_payload)[0] - _axis_interval(payload)[1],
                0.0,
            )
            neighbors.append(
                {
                    "id": idx,
                    "distance": round(_distance(target_mid, _midpoint(line)), 3),
                    "offset_delta": round(abs(float(payload["line_offset"]) - float(target_payload["line_offset"])), 6),
                    "axis_gap": round(gap, 6),
                    "thickness_delta": round(abs(float(line["thickness"]) - float(target["thickness"])), 3),
                    "line": line,
                }
            )
        neighbors.sort(key=lambda item: item["distance"])
        for item in neighbors[:NEIGHBOR_LIMIT]:
            print("neighbor", target_id, item)

        print("track_members", target_id)
        for idx, line in enumerate(centerlines, start=1):
            if idx == target_id:
                continue
            payload = _line_payload(line)
            if payload is None:
                continue
            offset_delta = abs(float(payload["line_offset"]) - float(target_payload["line_offset"]))
            if offset_delta > 12.0:
                continue
            print(
                "track",
                target_id,
                {
                    "id": idx,
                    "offset_delta": round(offset_delta, 6),
                    "axis_interval": tuple(round(value, 3) for value in _axis_interval(payload)),
                    "thickness": line["thickness"],
                    "line": line,
                },
            )


if __name__ == "__main__":
    main()
