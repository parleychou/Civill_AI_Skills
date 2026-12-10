# -*- coding: utf-8 -*-
"""Offline DXF geometry extractor and *_auto layer writer (ezdxf backend) for shear-wall plans."""

from __future__ import annotations

import logging
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import ezdxf

from geometry_utils import (
    clean_polygon_vertices,
    line_length,
    polygon_area,
    polygon_centroid,
    polyline_to_segments,
    round_point,
)
from project_config import normalize_layer_config, strip_layer_prefix
from slab_topology import build_slabs_from_supports

logging.getLogger("ezdxf").setLevel(logging.ERROR)

AUTO_LAYER_SPECS = {
    "project_boundary_auto": 3,
    "grid_axis_auto": 5,
    "grid_axis_id_auto": 5,
    "shear_wall_outline_auto": 1,
    "shear_wall_centerline_auto": 1,
    "shear_wall_id_auto": 2,
    "column_outline_auto": 1,
    "column_mark_auto": 1,
    "column_id_auto": 2,
    "link_beam_line_auto": 6,
    "link_beam_id_auto": 6,
    "main_beam_line_auto": 1,
    "main_beam_id_auto": 4,
    "main_beam_validation_auto": 6,
    "main_beam_validation_id_auto": 6,
    "cantilever_beam_line_auto": 3,
    "cantilever_beam_id_auto": 3,
    "edge_beam_line_auto": 4,
    "edge_beam_id_auto": 4,
    "secondary_beam_line_auto": 30,
    "secondary_beam_id_auto": 30,
    "beam_name_auto": 2,
    "infill_wall_centerline_auto": 8,
    "infill_wall_id_auto": 8,
    "slab_outline_auto": 141,
    "slab_id_auto": 141,
    "slab_thickness_auto": 2,
}


def _in_bbox(pt, bbox: list[float] | None) -> bool:
    if not bbox or len(bbox) != 4:
        return True
    x, y = float(pt[0]), float(pt[1])
    return float(bbox[0]) <= x <= float(bbox[2]) and float(bbox[1]) <= y <= float(bbox[3])


def _seg_in_bbox(s, e, bbox: list[float] | None) -> bool:
    if not bbox or len(bbox) != 4:
        return True
    m = ((float(s[0]) + float(e[0])) * 0.5, (float(s[1]) + float(e[1])) * 0.5)
    return _in_bbox(s, bbox) or _in_bbox(e, bbox) or _in_bbox(m, bbox)


def _poly_in_bbox(pts, bbox: list[float] | None) -> bool:
    if not bbox or len(bbox) != 4:
        return True
    return any(_in_bbox(p, bbox) for p in pts)


def _layer_in_set(layer_name: str, target_set: set[str]) -> bool:
    if not target_set:
        return False
    if layer_name in target_set:
        return True
    norm = strip_layer_prefix(layer_name)
    if norm in target_set:
        return True
    low = norm.lower()
    return any(t.lower() == low for t in target_set)


def _iter_virtual_entities(entity, inherited_layer: str = "", depth: int = 0, max_depth: int = 8):
    if depth > max_depth:
        return
    dxftype = entity.dxftype()
    raw = str(getattr(entity.dxf, "layer", "") or "")
    eff = inherited_layer if raw == "0" and inherited_layer else raw
    if dxftype == "INSERT":
        nxt = eff if eff != "0" else inherited_layer
        try:
            for sub in entity.virtual_entities():
                yield from _iter_virtual_entities(sub, inherited_layer=nxt, depth=depth + 1, max_depth=max_depth)
        except Exception:
            return
        return
    yield entity, strip_layer_prefix(eff)


def _normalize_axes(raw_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    axes = []
    seen = set()
    for line in raw_lines:
        s, e = round_point(line["start"]), round_point(line["end"])
        if line_length(s, e) < 200.0:
            continue
        key = tuple(sorted((tuple(s), tuple(e))))
        if key in seen:
            continue
        seen.add(key)
        axes.append({"id": f"AX-{len(axes) + 1:03d}", "layer": line.get("layer", ""), "start": s, "end": e})
    return axes


def _cluster_lines_into_regions(lines: list[dict[str, Any]], gap_tol: float = 700.0, min_area: float = 500000.0) -> list[dict[str, Any]]:
    """Cluster nearby stair-tread lines (e.g. 0-AE-STAR-LT) into axis-aligned stairwell footprint polygons."""
    if not lines:
        return []
    boxes = []
    for l in lines:
        s, e = l["start"], l["end"]
        boxes.append([min(s[0], e[0]), min(s[1], e[1]), max(s[0], e[0]), max(s[1], e[1])])

    n = len(boxes)
    visited = [False] * n
    regions = []
    for i in range(n):
        if visited[i]:
            continue
        stack = [i]
        visited[i] = True
        comp = []
        while stack:
            cur = stack.pop()
            comp.append(cur)
            b = boxes[cur]
            for j in range(n):
                if visited[j]:
                    continue
                bj = boxes[j]
                if not (b[2] + gap_tol < bj[0] or b[0] - gap_tol > bj[2] or b[3] + gap_tol < bj[1] or b[1] - gap_tol > bj[3]):
                    visited[j] = True
                    stack.append(j)
        if len(comp) < 4:
            continue
        x0 = round(min(boxes[k][0] for k in comp), 1)
        y0 = round(min(boxes[k][1] for k in comp), 1)
        x1 = round(max(boxes[k][2] for k in comp), 1)
        y1 = round(max(boxes[k][3] for k in comp), 1)
        if (x1 - x0) * (y1 - y0) < min_area:
            continue
        poly = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
        regions.append({"polygon": poly, "center": polygon_centroid(poly), "source": "clustered_stair_treads"})
    return regions


def _detect_regions(polylines, lines, min_area: float = 180000.0, cluster_fallback_gap: float | None = None) -> list[dict[str, Any]]:
    regions = []
    seen = set()

    def add_poly(pts, source):
        cleaned = clean_polygon_vertices(pts, tol=2.0)
        if len(cleaned) < 3:
            return
        area = polygon_area(cleaned)
        if area < min_area:
            return
        c = polygon_centroid(cleaned)
        key = (round(c[0] / 50.0), round(c[1] / 50.0), round(area / 10000.0))
        if key in seen:
            return
        seen.add(key)
        regions.append({"polygon": cleaned, "center": c, "area": round(area, 1), "source": source})

    for poly in polylines or []:
        if poly.get("closed"):
            add_poly(poly.get("points") or [], "closed_polyline")

    if lines:
        for face in build_slabs_from_supports(lines):
            add_poly(face["polygon"], "closed_line_loop")

    if not regions and cluster_fallback_gap is not None and lines:
        for reg in _cluster_lines_into_regions(lines, gap_tol=cluster_fallback_gap, min_area=max(min_area, 500000.0)):
            add_poly(reg["polygon"], reg["source"])
    return regions


def inspect_dxf_layers(dxf_path: str | Path, region_bbox: list[float] | None = None, max_depth: int = 8) -> dict[str, Any]:
    path = Path(dxf_path).expanduser().resolve()
    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    layer_stats: dict[str, Counter] = defaultdict(Counter)
    floor_titles: list[dict[str, Any]] = []
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")

    for root in msp:
        for ent, norm_layer in _iter_virtual_entities(root, max_depth=max_depth):
            dxftype = ent.dxftype()
            pt = None
            if dxftype == "LINE":
                s, e = ent.dxf.start, ent.dxf.end
                if not _seg_in_bbox((s.x, s.y), (e.x, e.y), region_bbox):
                    continue
                pt = (s.x, s.y)
            elif dxftype == "LWPOLYLINE":
                pts = [(p[0], p[1]) for p in ent.get_points("xy")]
                if not pts or not _poly_in_bbox(pts, region_bbox):
                    continue
                pt = pts[0]
            elif dxftype in {"TEXT", "MTEXT"}:
                try:
                    ins = ent.dxf.insert
                    pt = (float(ins.x), float(ins.y))
                except Exception:
                    pt = None
                if pt and not _in_bbox(pt, region_bbox):
                    continue
                txt = " ".join(str(ent.dxf.text if dxftype == "TEXT" else ent.plain_text()).split())
                if txt and len(txt) <= 60 and any(k in txt for k in ("平面图", "标准层", "首层", "二层", "三层", "一层", "屋面", "顶层", "夹层")):
                    floor_titles.append({"text": txt, "layer": norm_layer, "point": [round(pt[0], 1), round(pt[1], 1)] if pt else None})
            if pt:
                min_x, min_y = min(min_x, pt[0]), min(min_y, pt[1])
                max_x, max_y = max(max_x, pt[0]), max(max_y, pt[1])
            layer_stats[norm_layer][dxftype] += 1

    sorted_layers = [
        {"layer": lname, "total": sum(cnt.values()), "types": dict(cnt.most_common())}
        for lname, cnt in sorted(layer_stats.items(), key=lambda kv: -sum(kv[1].values()))
    ]
    extents = [round(min_x, 1), round(min_y, 1), round(max_x, 1), round(max_y, 1)] if min_x < float("inf") else None
    return {
        "doc_name": path.name,
        "doc_full_path": str(path),
        "declared_layer_count": len(doc.layers),
        "active_layer_count": len(sorted_layers),
        "extents": extents,
        "floor_titles": floor_titles[:60],
        "layers": sorted_layers,
    }


def extract_shear_geometry_from_dxf(
    dxf_path: str | Path,
    layer_config: dict[str, Any] | None = None,
    is_roof: bool | None = None,
    region_bbox: list[float] | None = None,
    shear_params: dict[str, Any] | None = None,
    max_depth: int = 8,
) -> dict[str, Any]:
    """Extract axes (LINE + LWPOLYLINE), shear walls, columns, infill walls, openings, stairs, and look lines from DXF."""
    path = Path(dxf_path).expanduser().resolve()
    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    cfg = normalize_layer_config(layer_config)
    params = shear_params or {}
    min_open_area = float(params.get("opening_min_area_mm2", 180000.0))
    stair_gap = float(params.get("stair_cluster_gap_mm", 700.0))

    low = path.name.lower()
    roof = bool(is_roof) if is_roof is not None else ("屋面" in low or low.startswith(("rf", "r1f", "roof")))

    axis_set = set(cfg["axis"])
    sw_set = set(cfg["shear_wall"])
    col_set = set(cfg["column"])
    look_set = set(cfg["look_lines"]) | (set(cfg["roof_look_lines"]) if roof else set())
    open_set = set(cfg["opening"])
    stair_set = set(cfg["stair"])
    infill_set = set(cfg["infill_wall"])
    dw_set = set(cfg["door_window"])
    room_set = set(cfg["room_text"])

    axis_lines: list[dict[str, Any]] = []
    sw_lines: list[dict[str, Any]] = []
    sw_polys: list[dict[str, Any]] = []
    col_polys: list[dict[str, Any]] = []
    look_lines: list[dict[str, Any]] = []
    open_lines: list[dict[str, Any]] = []
    open_polys: list[dict[str, Any]] = []
    xcross_segs: list[dict[str, Any]] = []
    xcross_layer_set = open_set | {"AE-EQPM", "0-AE-EQPM", "AE-ELEV", "0-AE-ELEV"}
    stair_lines: list[dict[str, Any]] = []
    stair_polys: list[dict[str, Any]] = []
    infill_lines: list[dict[str, Any]] = []
    infill_polys: list[dict[str, Any]] = []
    dw_segs: list[dict[str, Any]] = []
    room_texts: list[dict[str, Any]] = []

    for root in msp:
        for ent, norm_layer in _iter_virtual_entities(root, max_depth=max_depth):
            dxftype = ent.dxftype()
            if dxftype == "LINE":
                s, e = ent.dxf.start, ent.dxf.end
                p1, p2 = round_point((s.x, s.y)), round_point((e.x, e.y))
                if not _seg_in_bbox(p1, p2, region_bbox):
                    continue
                rec = {"layer": norm_layer, "start": p1, "end": p2}
                if _layer_in_set(norm_layer, axis_set):
                    axis_lines.append(rec)
                if _layer_in_set(norm_layer, sw_set):
                    sw_lines.append(rec)
                if _layer_in_set(norm_layer, look_set):
                    look_lines.append(rec)
                if _layer_in_set(norm_layer, open_set):
                    open_lines.append(rec)
                if _layer_in_set(norm_layer, xcross_layer_set):
                    xcross_segs.append(rec)
                if _layer_in_set(norm_layer, stair_set):
                    stair_lines.append(rec)
                if _layer_in_set(norm_layer, infill_set):
                    infill_lines.append(rec)
                if _layer_in_set(norm_layer, dw_set):
                    dw_segs.append(rec)

            elif dxftype in ("LWPOLYLINE", "POLYLINE"):
                if dxftype == "LWPOLYLINE":
                    pts = [round_point((p[0], p[1])) for p in ent.get_points("xy")]
                    closed = bool(ent.closed)
                else:
                    pts = [round_point((v.dxf.location.x, v.dxf.location.y)) for v in ent.vertices]
                    closed = bool(ent.is_closed)
                if len(pts) < 2 or not _poly_in_bbox(pts, region_bbox):
                    continue
                # Treat polyline as closed if first == last point with >= 4 vertices
                if not closed and len(pts) >= 4 and line_length(pts[0], pts[-1]) <= 2.0:
                    closed = True
                prec = {"layer": norm_layer, "closed": closed, "points": pts}
                if _layer_in_set(norm_layer, axis_set):
                    axis_lines.extend(polyline_to_segments(prec))
                if _layer_in_set(norm_layer, sw_set):
                    sw_polys.append(prec)
                if _layer_in_set(norm_layer, col_set):
                    col_polys.append(prec)
                if _layer_in_set(norm_layer, look_set):
                    look_lines.extend(polyline_to_segments(prec))
                if _layer_in_set(norm_layer, open_set):
                    open_polys.append(prec)
                if _layer_in_set(norm_layer, xcross_layer_set) and not closed and len(pts) == 2:
                    xcross_segs.append({"layer": norm_layer, "start": pts[0], "end": pts[1]})
                if _layer_in_set(norm_layer, stair_set):
                    stair_polys.append(prec)
                    stair_lines.extend(polyline_to_segments(prec))
                if _layer_in_set(norm_layer, infill_set):
                    infill_polys.append(prec)
                if _layer_in_set(norm_layer, dw_set):
                    dw_segs.extend(polyline_to_segments(prec))

            elif dxftype == "ARC" and _layer_in_set(norm_layer, dw_set):
                try:
                    cx, cy = float(ent.dxf.center.x), float(ent.dxf.center.y)
                    r = float(ent.dxf.radius)
                    sa = math.radians(float(ent.dxf.start_angle))
                    ea = math.radians(float(ent.dxf.end_angle))
                    if ea <= sa:
                        ea += math.pi * 2.0
                    pts = [round_point((cx + r * math.cos(sa + (ea - sa) * i / 6.0), cy + r * math.sin(sa + (ea - sa) * i / 6.0))) for i in range(7)]
                    for a, b in zip(pts, pts[1:]):
                        if _seg_in_bbox(a, b, region_bbox):
                            dw_segs.append({"layer": norm_layer, "start": a, "end": b})
                except Exception:
                    continue

            elif dxftype in ("TEXT", "MTEXT") and _layer_in_set(norm_layer, room_set):
                try:
                    ins = ent.dxf.insert
                    pt = round_point((ins.x, ins.y))
                    if not _in_bbox(pt, region_bbox):
                        continue
                    txt = " ".join(str(ent.dxf.text if dxftype == "TEXT" else ent.plain_text()).split())
                    if txt:
                        room_texts.append({"text": txt, "point": pt, "layer": norm_layer})
                except Exception:
                    continue

    # Explicit columns from column layer polylines
    explicit_cols = []
    for cp in col_polys:
        pts = clean_polygon_vertices(cp["points"], tol=1.0)
        if len(pts) == 4 and cp.get("closed"):
            e0 = line_length(pts[0], pts[1])
            e1 = line_length(pts[1], pts[2])
            if e0 >= 150.0 and e1 >= 150.0:
                c = [round(sum(p[0] for p in pts) / 4.0, 3), round(sum(p[1] for p in pts) / 4.0, 3)]
                explicit_cols.append({"outline": pts, "center": c, "actual_center": c, "width": round(max(e0, e1), 1), "height": round(min(e0, e1), 1)})

    axes = _normalize_axes(axis_lines)
    opening_regions = _detect_regions(open_polys, open_lines, min_area=min_open_area)

    # Detect X-crossed floor openings / elevator shafts (2 diagonal segments sharing midpoint, >= 500x500 mm)
    diag_segs = []
    for seg in xcross_segs:
        dx = abs(seg["end"][0] - seg["start"][0])
        dy = abs(seg["end"][1] - seg["start"][1])
        if dx >= 400.0 and dy >= 400.0:
            mx = 0.5 * (seg["start"][0] + seg["end"][0])
            my = 0.5 * (seg["start"][1] + seg["end"][1])
            slope_sign = 1 if ((seg["end"][0] - seg["start"][0]) * (seg["end"][1] - seg["start"][1])) >= 0 else -1
            diag_segs.append({"s": seg["start"], "e": seg["end"], "mid": [mx, my], "sign": slope_sign, "dx": dx, "dy": dy})
    used_diag = set()
    for i in range(len(diag_segs)):
        if i in used_diag:
            continue
        a = diag_segs[i]
        for j in range(i + 1, len(diag_segs)):
            if j in used_diag:
                continue
            b = diag_segs[j]
            if a["sign"] == b["sign"]:
                continue
            if line_length(a["mid"], b["mid"]) <= 40.0 and abs(a["dx"] - b["dx"]) <= 80.0 and abs(a["dy"] - b["dy"]) <= 80.0:
                xs = [a["s"][0], a["e"][0], b["s"][0], b["e"][0]]
                ys = [a["s"][1], a["e"][1], b["s"][1], b["e"][1]]
                x0, x1 = round(min(xs), 1), round(max(xs), 1)
                y0, y1 = round(min(ys), 1), round(max(ys), 1)
                area = (x1 - x0) * (y1 - y0)
                if area >= max(min_open_area, 400000.0):
                    poly = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
                    if not any(line_length(r["center"], [0.5 * (x0 + x1), 0.5 * (y0 + y1)]) <= 200.0 for r in opening_regions):
                        opening_regions.append(
                            {
                                "polygon": poly,
                                "center": round_point([0.5 * (x0 + x1), 0.5 * (y0 + y1)]),
                                "area": round(area, 1),
                                "source": "xcross_opening",
                            }
                        )
                used_diag.add(i)
                used_diag.add(j)
                break

    stair_regions = _detect_regions(stair_polys, stair_lines, min_area=400000.0, cluster_fallback_gap=stair_gap)
    if roof:
        opening_regions = opening_regions + stair_regions

    return {
        "doc_name": path.name,
        "axes": axes,
        "shear_wall_polylines": sw_polys,
        "shear_wall_lines": sw_lines,
        "columns": explicit_cols,
        "look_lines": look_lines,
        "opening_regions": opening_regions,
        "stair_regions": stair_regions,
        "infill_wall_polylines": infill_polys,
        "infill_wall_lines": infill_lines,
        "door_window_segments": dw_segs,
        "room_texts": room_texts,
    }


def write_shear_layout_to_dxf(
    source_dxf: str | Path | None,
    output_dxf: str | Path,
    layout: dict[str, Any],
) -> dict[str, int]:
    """Overlay all generated *_auto shear-wall structural layout layers onto source_dxf (or blank DXF) and save."""
    doc = ezdxf.readfile(str(source_dxf)) if source_dxf and Path(source_dxf).exists() else ezdxf.new("R2018")
    msp = doc.modelspace()

    for ent in list(msp):
        try:
            if str(ent.dxf.layer).lower().endswith("_auto"):
                msp.delete_entity(ent)
        except Exception:
            continue

    for lname, color in AUTO_LAYER_SPECS.items():
        if lname not in doc.layers:
            doc.layers.add(lname, color=color)
        else:
            doc.layers.get(lname).dxf.color = color

    counts: Counter = Counter()

    boundary = layout.get("boundary_polygon") or []
    if len(boundary) >= 3:
        msp.add_lwpolyline([(p[0], p[1]) for p in boundary], close=True, dxfattribs={"layer": "project_boundary_auto"})
        counts["boundary"] += 1

    for ax in layout.get("axes", []):
        s, e = ax["start"], ax["end"]
        msp.add_line((s[0], s[1]), (e[0], e[1]), dxfattribs={"layer": "grid_axis_auto"})
        msp.add_text(str(ax["id"]), dxfattribs={"layer": "grid_axis_id_auto", "height": 220.0, "insert": ((s[0] + e[0]) * 0.5, (s[1] + e[1]) * 0.5)})
        counts["axes"] += 1

    for outl in layout.get("shear_wall_outlines", []):
        pts = outl.get("points") or []
        if len(pts) >= 3:
            msp.add_lwpolyline([(p[0], p[1]) for p in pts], close=True, dxfattribs={"layer": "shear_wall_outline_auto"})

    for sw in layout.get("shear_walls", []):
        s, e = sw["start"], sw["end"]
        pl = msp.add_lwpolyline([(s[0], s[1]), (e[0], e[1])], close=False, dxfattribs={"layer": "shear_wall_centerline_auto"})
        pl.dxf.const_width = float(sw.get("thickness") or 200.0)
        mx, my = (s[0] + e[0]) * 0.5, (s[1] + e[1]) * 0.5
        msp.add_text(f"{sw['id']}({sw['section']['label']})", dxfattribs={"layer": "shear_wall_id_auto", "height": 180.0, "insert": (mx, my)})
        counts["shear_walls"] += 1

    for col in layout.get("columns", []):
        pts = col.get("outline") or []
        if len(pts) >= 3:
            msp.add_lwpolyline([(p[0], p[1]) for p in pts], close=True, dxfattribs={"layer": "column_outline_auto"})
        c = col["center"]
        msp.add_circle((c[0], c[1]), radius=100.0, dxfattribs={"layer": "column_mark_auto"})
        msp.add_text(str(col["id"]), dxfattribs={"layer": "column_id_auto", "height": 200.0, "insert": (c[0] + 150.0, c[1] + 150.0)})
        counts["columns"] += 1

    beam_groups = (
        ("link_beams", "link_beam_line_auto", "link_beam_id_auto", "beam_name_auto", 120.0),
        ("main_beams", "main_beam_line_auto", "main_beam_id_auto", "beam_name_auto", 100.0),
        ("validation_beams", "main_beam_validation_auto", "main_beam_validation_id_auto", "beam_name_auto", 100.0),
        ("cantilever_beams", "cantilever_beam_line_auto", "cantilever_beam_id_auto", "beam_name_auto", 90.0),
        ("edge_beams", "edge_beam_line_auto", "edge_beam_id_auto", "beam_name_auto", 80.0),
        ("secondary_beams", "secondary_beam_line_auto", "secondary_beam_id_auto", "beam_name_auto", 70.0),
    )
    for key, lyr, id_lyr, sz_lyr, cw in beam_groups:
        for b in layout.get(key, []):
            s, e = b["start"], b["end"]
            pl = msp.add_lwpolyline([(s[0], s[1]), (e[0], e[1])], close=False, dxfattribs={"layer": lyr})
            pl.dxf.const_width = cw
            mx, my = (s[0] + e[0]) * 0.5, (s[1] + e[1]) * 0.5
            ang = math.degrees(math.atan2(e[1] - s[1], e[0] - s[0]))
            if ang > 90.0:
                ang -= 180.0
            elif ang <= -90.0:
                ang += 180.0
            lbl = (b.get("section") or {}).get("label") or ""
            if lbl:
                msp.add_text(lbl, dxfattribs={"layer": sz_lyr, "height": 200.0, "rotation": ang, "insert": (mx, my)})
            if b.get("id"):
                msp.add_text(str(b["id"]), dxfattribs={"layer": id_lyr, "height": 170.0, "rotation": ang, "insert": (mx, my - 200.0)})
            counts[key] += 1

    for w in layout.get("infill_wall_centerlines", []):
        s, e = w["start"], w["end"]
        pl = msp.add_lwpolyline([(s[0], s[1]), (e[0], e[1])], close=False, dxfattribs={"layer": "infill_wall_centerline_auto"})
        pl.dxf.const_width = 50.0
        counts["infill_walls"] += 1

    for sl in layout.get("slabs", []):
        pts = sl.get("polygon") or []
        if len(pts) >= 3:
            msp.add_lwpolyline([(p[0], p[1]) for p in pts], close=True, dxfattribs={"layer": "slab_outline_auto"})
        c = sl.get("interior_point") or sl["center"]
        tag = f"{sl['id']}(HOLE)" if sl.get("room_is_hole") else (f"{sl['id']}(STAIR)" if sl.get("is_stair") else sl["id"])
        msp.add_text(tag, dxfattribs={"layer": "slab_id_auto", "height": 180.0, "insert": (c[0], c[1])})
        if not sl.get("room_is_hole"):
            msp.add_text(f"h={sl['thickness']}", dxfattribs={"layer": "slab_thickness_auto", "height": 160.0, "insert": (c[0], c[1] - 220.0)})
        counts["slabs"] += 1

    out_path = Path(output_dxf).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_path))
    return dict(counts)
