import os
import sys
from collections import Counter

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from floor_layout_pipeline import build_floor_layout
from tools.draw_axes_and_columns import TARGET_DWG_NAME, extract_layout_geometry, resolve_target_document
from wall_centerline import build_wall_centerlines, extract_wall_geometries


def distance_point_to_line(point, start, end):
    x0, y0 = float(point[0]), float(point[1])
    x1, y1 = float(start[0]), float(start[1])
    x2, y2 = float(end[0]), float(end[1])
    dx = x2 - x1
    dy = y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0.0:
        return ((x0 - x1) ** 2 + (y0 - y1) ** 2) ** 0.5
    area = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1)
    return area / (length_sq ** 0.5)


def point_on_segment(point, start, end, tol=5.0):
    x0, y0 = float(point[0]), float(point[1])
    x1, y1 = float(start[0]), float(start[1])
    x2, y2 = float(end[0]), float(end[1])
    if min(x1, x2) - tol <= x0 <= max(x1, x2) + tol and min(y1, y2) - tol <= y0 <= max(y1, y2) + tol:
        return distance_point_to_line(point, start, end) <= tol
    return False


def point_on_polygon_boundary(point, polygon, tol=5.0):
    for idx in range(len(polygon)):
        if point_on_segment(point, polygon[idx], polygon[(idx + 1) % len(polygon)], tol=tol):
            return True
    return False


def segment_intersects_polygon(segment, polygon):
    """True only when segment penetrates the strict interior of polygon (allows surrounding perimeter beams)."""
    start, end = segment
    if len(polygon) < 3:
        return False
    mid = ((float(start[0]) + float(end[0])) * 0.5, (float(start[1]) + float(end[1])) * 0.5)
    if (
        point_on_polygon_boundary(start, polygon)
        and point_on_polygon_boundary(end, polygon)
        and point_on_polygon_boundary(mid, polygon)
    ):
        return False
    for step in range(1, 9):
        t = step / 9.0
        pt = (
            float(start[0]) + (float(end[0]) - float(start[0])) * t,
            float(start[1]) + (float(end[1]) - float(start[1])) * t,
        )
        if point_in_polygon(pt, polygon) and not point_on_polygon_boundary(pt, polygon):
            return True
    return False


def segments_intersect(a1, a2, b1, b2):
    def orient(p, q, r):
        return (float(q[0]) - float(p[0])) * (float(r[1]) - float(p[1])) - (float(q[1]) - float(p[1])) * (float(r[0]) - float(p[0]))

    o1 = orient(a1, a2, b1)
    o2 = orient(a1, a2, b2)
    o3 = orient(b1, b2, a1)
    o4 = orient(b1, b2, a2)
    if abs(o1) <= 1e-6 and point_on_segment(b1, a1, a2):
        return True
    if abs(o2) <= 1e-6 and point_on_segment(b2, a1, a2):
        return True
    if abs(o3) <= 1e-6 and point_on_segment(a1, b1, b2):
        return True
    if abs(o4) <= 1e-6 and point_on_segment(a2, b1, b2):
        return True
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)


def point_in_polygon(point, polygon):
    x = float(point[0])
    y = float(point[1])
    inside = False
    for idx in range(len(polygon)):
        x1, y1 = float(polygon[idx][0]), float(polygon[idx][1])
        x2, y2 = float(polygon[(idx + 1) % len(polygon)][0]), float(polygon[(idx + 1) % len(polygon)][1])
        intersects = ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1)
        if intersects:
            inside = not inside
    return inside


def wall_aligned(beam, walls, tol=5.0):
    for wall in walls:
        if distance_point_to_line(beam["start"], wall["start"], wall["end"]) > tol:
            continue
        if distance_point_to_line(beam["end"], wall["start"], wall["end"]) > tol:
            continue
        return True
    return False


def compute_secondary_beams(geometry, doc_name=""):
    layout = build_floor_layout(geometry, doc_name=doc_name)
    return layout["secondary_beams"]


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    geometry = extract_layout_geometry(doc)
    walls, openings = extract_wall_geometries(geometry)
    wall_centerlines = build_wall_centerlines(walls, openings)
    secondary_beams = compute_secondary_beams(geometry, doc_name=getattr(doc, "Name", ""))

    source_counter = Counter(beam.get("generation_source", "unknown") for beam in secondary_beams)
    misaligned = [beam["id"] for beam in secondary_beams if beam.get("generation_source") == "wall_centerline" and not wall_aligned(beam, wall_centerlines)]
    stair_hits = [
        beam["id"]
        for beam in secondary_beams
        if any(segment_intersects_polygon((beam["start"], beam["end"]), region["polygon"]) for region in geometry.get("stair_regions", []))
    ]
    opening_hits = [
        beam["id"]
        for beam in secondary_beams
        if any(segment_intersects_polygon((beam["start"], beam["end"]), region["polygon"]) for region in geometry.get("opening_regions", []))
    ]

    print("doc", doc.Name)
    print("secondary_beams", len(secondary_beams))
    print("generation_sources", dict(source_counter))
    print("wall_aligned_failures", len(misaligned))
    if misaligned:
        print("wall_aligned_ids", misaligned[:20])
    print("stair_intersections", len(stair_hits))
    if stair_hits:
        print("stair_intersection_ids", stair_hits[:20])
    print("opening_intersections", len(opening_hits))
    if opening_hits:
        print("opening_intersection_ids", opening_hits[:20])


if __name__ == "__main__":
    main()
