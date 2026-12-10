# -*- coding: utf-8 -*-
import os
import sys
from collections import Counter


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from pyautocad import Autocad

from tools.draw_axes_and_columns import TARGET_DWG_NAME, iter_block_entities, resolve_target_document, LOOK_LINE_LAYERS
from cad_axes_columns import detect_regions_from_polylines


def point_in_polygon(point, polygon):
    x, y = float(point[0]), float(point[1])
    inside = False
    count = len(polygon)
    for idx in range(count):
        x1, y1 = polygon[idx]
        x2, y2 = polygon[(idx + 1) % count]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1):
            inside = not inside
    return inside


TARGET_POINTS = {
    "MBV-002": [95151.315, 4138653.669],
    "MBV-003": [102728.713, 4140770.445],
    "MBV-004": [110306.111, 4142887.221],
}


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    raw_lines = []
    raw_polylines = []
    base_transform = {"tx": 0.0, "ty": 0.0, "rotation": 0.0, "sx": 1.0, "sy": 1.0}
    iter_block_entities(doc, doc.ModelSpace, base_transform, raw_lines, raw_polylines)
    look_polys = [poly for poly in raw_polylines if poly.get("layer") in LOOK_LINE_LAYERS]
    print("look_poly_count", len(look_polys))
    print("look_poly_layers", Counter(poly.get("layer") for poly in look_polys))
    regions = detect_regions_from_polylines(look_polys)
    print("look_regions", len(regions))
    for name, point in TARGET_POINTS.items():
        hits = [idx + 1 for idx, region in enumerate(regions) if point_in_polygon(point, region["polygon"])]
        print(name, "hits", hits)


if __name__ == "__main__":
    main()
