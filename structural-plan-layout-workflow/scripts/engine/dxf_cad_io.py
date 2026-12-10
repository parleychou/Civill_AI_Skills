# -*- coding: utf-8 -*-
"""Offline DXF geometry extractor and *_auto layer writer (ezdxf backend).

Provides feature parity with tools/draw_axes_and_columns.py + tools/draw_main_beams.py
when AutoCAD COM is unavailable (isolated CLI desktop, headless server, CI) or when
working directly with exported .dxf floor plans (including multi-floor combined sheets
via optional region_bbox=[xmin, ymin, xmax, ymax]).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import ezdxf

from cad_axes_columns import (
    build_axis_boundary_polygon,
    detect_column_rectangles,
    detect_columns_from_polylines,
    detect_regions_from_lines,
    detect_regions_from_polylines,
    normalize_axis_segments,
    polyline_to_segments,
)
from project_config import normalize_layer_config, strip_layer_prefix


AUTO_LAYER_SPECS = {
    "project_boundary_auto": 3,
    "grid_axis_auto": 5,
    "grid_axis_id_auto": 5,
    "column_outline_auto": 1,
    "column_mark_auto": 1,
    "column_id_auto": 2,
    "main_beam_line_auto": 1,
    "main_beam_id_auto": 2,
    "main_beam_validation_auto": 6,
    "main_beam_validation_id_auto": 6,
    "cantilever_beam_line_auto": 3,
    "cantilever_beam_id_auto": 3,
    "edge_beam_line_auto": 4,
    "edge_beam_id_auto": 4,
    "secondary_beam_line_auto": 30,
    "secondary_beam_id_auto": 30,
    "beam_name_auto": 2,
    "beam_validation_name_auto": 6,
    "wall_centerline_auto": 6,
    "wall_id_auto": 6,
    "slab_outline_auto": 141,
    "slab_id_auto": 141,
    "slab_thickness_auto": 2,
}


def _in_bbox(pt: tuple[float, float] | list[float], bbox: list[float] | None) -> bool:
    if not bbox or len(bbox) != 4:
        return True
    x, y = float(pt[0]), float(pt[1])
    return float(bbox[0]) <= x <= float(bbox[2]) and float(bbox[1]) <= y <= float(bbox[3])


def _seg_in_bbox(start, end, bbox: list[float] | None) -> bool:
    if not bbox or len(bbox) != 4:
        return True
    mid = ((float(start[0]) + float(end[0])) * 0.5, (float(start[1]) + float(end[1])) * 0.5)
    return _in_bbox(start, bbox) or _in_bbox(end, bbox) or _in_bbox(mid, bbox)


def _poly_in_bbox(points, bbox: list[float] | None) -> bool:
    if not bbox or len(bbox) != 4:
        return True
    return any(_in_bbox(p, bbox) for p in points)


def _effective_layer(raw_layer: str, inherited_layer: str) -> str:
    layer = str(raw_layer or "")
    if layer == "0" and inherited_layer:
        return inherited_layer
    return layer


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


def _resolve_layer_sets_dxf(layer_config: dict[str, Any] | None, doc_name: str = "", is_roof: bool | None = None) -> dict[str, Any]:
    cfg = normalize_layer_config(layer_config)
    low_name = str(doc_name or "").strip().lower()
    roof = bool(is_roof) if is_roof is not None else (low_name.startswith("7f") or low_name in {"rf", "r1f", "roof"} or "屋面" in low_name)
    axis_layers = set(cfg["axis"])
    column_layers = set(cfg["column"])
    opening_layers = set(cfg["opening"])
    base_look = set(cfg["look_lines"]) | opening_layers
    roof_look = set(cfg["roof_look_lines"])
    active_look = (base_look | roof_look) if roof else base_look
    # Openings must come only from the configured opening layers; look-line layers hold the
    # slab/floor outline and would otherwise swallow the whole plan as one giant hole.
    active_opening = opening_layers
    stair_layers = set(cfg["stair"])
    wall_layers = set(cfg["wall"])
    door_window_layers = set(cfg["door_window"])
    return {
        "is_roof": roof,
        "axis": axis_layers,
        "column": column_layers,
        "active_look": active_look,
        "active_opening": active_opening,
        "opening": opening_layers,
        "stair": stair_layers,
        "wall": wall_layers,
        "door_window": door_window_layers,
    }


def _iter_virtual_entities(entity, inherited_layer: str = "", depth: int = 0, max_depth: int = 8):
    """Yield (entity, effective_layer) recursively expanding INSERT blocks with exact WCS transforms."""
    if depth > max_depth:
        return
    dxftype = entity.dxftype()
    eff_layer = _effective_layer(getattr(entity.dxf, "layer", ""), inherited_layer)
    if dxftype == "INSERT":
        next_inherited = eff_layer if eff_layer != "0" else inherited_layer
        try:
            for sub in entity.virtual_entities():
                yield from _iter_virtual_entities(sub, inherited_layer=next_inherited, depth=depth + 1, max_depth=max_depth)
        except Exception:
            return
        return
    yield entity, eff_layer


def inspect_dxf_layers(dxf_path: str | Path, region_bbox: list[float] | None = None, max_depth: int = 8) -> dict[str, Any]:
    """Inspect all layers, entity types, and floor title hints inside a DXF file."""
    path = Path(dxf_path).expanduser().resolve()
    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()

    layer_stats: dict[str, Counter] = defaultdict(Counter)
    floor_titles: list[dict[str, Any]] = []
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")

    for root in msp:
        for ent, eff_layer in _iter_virtual_entities(root, max_depth=max_depth):
            dxftype = ent.dxftype()
            norm_layer = strip_layer_prefix(eff_layer)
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
                txt = str(ent.dxf.text if dxftype == "TEXT" else ent.plain_text()).strip()
                if txt and any(k in txt for k in ("层平面", "屋面平面", "屋顶平面", "标准层", "F平面", "地下室")):
                    floor_titles.append({"text": txt[:80], "layer": norm_layer, "point": [round(pt[0], 1), round(pt[1], 1)] if pt else None})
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
        "floor_titles": floor_titles[:40],
        "layers": sorted_layers,
    }


def extract_layout_geometry_from_dxf(
    dxf_path: str | Path,
    layer_config: dict[str, Any] | None = None,
    is_roof: bool | None = None,
    region_bbox: list[float] | None = None,
    max_depth: int = 8,
) -> dict[str, Any]:
    """Extract the exact geometry payload expected by floor_layout_pipeline.build_floor_layout()."""
    from tools.draw_axes_and_columns import filter_columns_to_axis_boundary

    path = Path(dxf_path).expanduser().resolve()
    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    layer_sets = _resolve_layer_sets_dxf(layer_config, doc_name=path.name, is_roof=is_roof)
    active_look = layer_sets["active_look"]
    active_opening = layer_sets["active_opening"]

    raw_lines: list[dict[str, Any]] = []
    raw_polylines: list[dict[str, Any]] = []

    line_targets = (
        layer_sets["axis"]
        | layer_sets["column"]
        | layer_sets["stair"]
        | layer_sets["door_window"]
        | active_look
        | layer_sets["wall"]
    )
    poly_targets = (
        layer_sets["axis"]
        | layer_sets["column"]
        | layer_sets["opening"]
        | layer_sets["stair"]
        | layer_sets["door_window"]
        | active_look
        | layer_sets["wall"]
    )

    for root in msp:
        for ent, eff_layer in _iter_virtual_entities(root, max_depth=max_depth):
            norm_layer = strip_layer_prefix(eff_layer)
            dxftype = ent.dxftype()
            if dxftype == "LINE" and _layer_in_set(norm_layer, line_targets):
                s, e = ent.dxf.start, ent.dxf.end
                p1 = [round(float(s.x), 3), round(float(s.y), 3)]
                p2 = [round(float(e.x), 3), round(float(e.y), 3)]
                if _seg_in_bbox(p1, p2, region_bbox):
                    raw_lines.append({"layer": norm_layer, "start": p1, "end": p2})
            elif dxftype == "LWPOLYLINE" and _layer_in_set(norm_layer, poly_targets):
                pts = [[round(float(p[0]), 3), round(float(p[1]), 3)] for p in ent.get_points("xy")]
                if len(pts) >= 2 and _poly_in_bbox(pts, region_bbox):
                    raw_polylines.append({"layer": norm_layer, "closed": bool(ent.closed), "points": pts})
            elif dxftype == "POLYLINE" and _layer_in_set(norm_layer, poly_targets):
                pts = [[round(float(v.dxf.location.x), 3), round(float(v.dxf.location.y), 3)] for v in ent.vertices]
                if len(pts) >= 2 and _poly_in_bbox(pts, region_bbox):
                    raw_polylines.append({"layer": norm_layer, "closed": bool(ent.is_closed), "points": pts})
            elif dxftype == "ARC" and _layer_in_set(norm_layer, layer_sets["door_window"]):
                try:
                    cx, cy = float(ent.dxf.center.x), float(ent.dxf.center.y)
                    r = float(ent.dxf.radius)
                    sa = math.radians(float(ent.dxf.start_angle))
                    ea = math.radians(float(ent.dxf.end_angle))
                    if ea <= sa:
                        ea += math.pi * 2.0
                    pts = [
                        [round(cx + r * math.cos(sa + (ea - sa) * i / 8.0), 3), round(cy + r * math.sin(sa + (ea - sa) * i / 8.0), 3)]
                        for i in range(9)
                    ]
                    for a, b in zip(pts, pts[1:]):
                        if _seg_in_bbox(a, b, region_bbox):
                            raw_lines.append({"layer": norm_layer, "start": a, "end": b})
                except Exception:
                    continue

    axis_lines = [l for l in raw_lines if _layer_in_set(l["layer"], layer_sets["axis"])]
    axis_polylines = [p for p in raw_polylines if _layer_in_set(p["layer"], layer_sets["axis"])]
    for poly in axis_polylines:
        axis_lines.extend(polyline_to_segments(poly))
    column_lines = [l for l in raw_lines if _layer_in_set(l["layer"], layer_sets["column"])]
    column_polylines = [p for p in raw_polylines if _layer_in_set(p["layer"], layer_sets["column"])]
    look_lines = [l for l in raw_lines if _layer_in_set(l["layer"], active_look)]
    blocking_polylines = [p for p in raw_polylines if _layer_in_set(p["layer"], active_look)]
    stair_lines = [l for l in raw_lines if _layer_in_set(l["layer"], layer_sets["stair"])]
    stair_polylines = [p for p in raw_polylines if _layer_in_set(p["layer"], layer_sets["stair"])]
    wall_lines = [l for l in raw_lines if _layer_in_set(l["layer"], layer_sets["wall"])]
    wall_polylines = [p for p in raw_polylines if _layer_in_set(p["layer"], layer_sets["wall"])]
    for poly in wall_polylines:
        wall_lines.extend(polyline_to_segments(poly))
    door_window_lines = [l for l in raw_lines if _layer_in_set(l["layer"], layer_sets["door_window"])]
    door_window_polylines = [p for p in raw_polylines if _layer_in_set(p["layer"], layer_sets["door_window"])]
    for poly in blocking_polylines:
        look_lines.extend(polyline_to_segments(poly))

    axes = normalize_axis_segments(axis_lines)
    columns = detect_column_rectangles(column_lines)
    poly_columns = detect_columns_from_polylines(column_polylines)
    seen = set()
    merged_columns = []
    for col in columns + poly_columns:
        key = (round(col["center"][0], 1), round(col["center"][1], 1))
        if key in seen:
            continue
        seen.add(key)
        col["id"] = f"C{len(merged_columns) + 1:03d}"
        merged_columns.append(col)
    merged_columns = filter_columns_to_axis_boundary(merged_columns, axes)

    opening_polylines = [p for p in raw_polylines if _layer_in_set(p["layer"], active_opening)]
    opening_regions = detect_regions_from_polylines(opening_polylines)
    opening_regions.extend(detect_regions_from_lines(raw_lines, target_layers=active_opening))
    stair_regions = detect_regions_from_polylines(stair_polylines)
    stair_regions.extend(detect_regions_from_lines(stair_lines, target_layers=layer_sets["stair"]))
    if layer_sets["is_roof"]:
        opening_regions.extend(stair_regions)

    return {
        "axes": axes,
        "columns": merged_columns,
        "look_lines": look_lines,
        "opening_regions": opening_regions,
        "stair_regions": stair_regions,
        "wall_lines": wall_lines,
        "wall_polylines": wall_polylines,
        "door_window_lines": door_window_lines,
        "door_window_polylines": door_window_polylines,
        "doc_name": path.name,
    }


def write_layout_to_dxf(
    source_dxf: str | Path | None,
    output_dxf: str | Path,
    layout: dict[str, Any],
    opening_regions: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    """Overlay all generated *_auto structural layout layers onto source_dxf (or a blank DXF) and save."""
    from tools.export_plan_to_ydb import annotate_slabs

    doc = ezdxf.readfile(str(source_dxf)) if source_dxf and Path(source_dxf).exists() else ezdxf.new("R2018")
    msp = doc.modelspace()

    # Clear existing *_auto entities so repeated runs are idempotent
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

    # Boundary
    boundary = layout.get("boundary_polygon") or build_axis_boundary_polygon(layout.get("axes", []), offset=2000.0)
    if boundary and len(boundary) >= 3:
        msp.add_lwpolyline([(float(p[0]), float(p[1])) for p in boundary], close=True, dxfattribs={"layer": "project_boundary_auto"})
        counts["boundary"] += 1

    # Axes
    for ax in layout.get("axes", []):
        s, e = ax["start"], ax["end"]
        msp.add_line((float(s[0]), float(s[1])), (float(e[0]), float(e[1])), dxfattribs={"layer": "grid_axis_auto"})
        mx, my = (float(s[0]) + float(e[0])) * 0.5, (float(s[1]) + float(e[1])) * 0.5
        msp.add_text(str(ax["id"]), dxfattribs={"layer": "grid_axis_id_auto", "height": 250.0, "insert": (mx, my)})
        counts["axes"] += 1

    # Columns
    for col in layout.get("columns", []):
        outline = col.get("outline") or []
        if len(outline) >= 3:
            msp.add_lwpolyline([(float(p[0]), float(p[1])) for p in outline], close=True, dxfattribs={"layer": "column_outline_auto"})
        c = col.get("actual_center") or col["center"]
        msp.add_circle((float(c[0]), float(c[1])), radius=120.0, dxfattribs={"layer": "column_mark_auto"})
        msp.add_text(str(col["id"]), dxfattribs={"layer": "column_id_auto", "height": 220.0, "insert": (float(c[0]) + 180.0, float(c[1]) + 180.0)})
        counts["columns"] += 1

    # Beams by group
    beam_groups = (
        ("main_beams", "main_beam_line_auto", "main_beam_id_auto", "beam_name_auto", 120.0),
        ("validation_beams", "main_beam_validation_auto", "main_beam_validation_id_auto", "beam_validation_name_auto", 120.0),
        ("cantilever_beams", "cantilever_beam_line_auto", "cantilever_beam_id_auto", "beam_name_auto", 100.0),
        ("edge_beams", "edge_beam_line_auto", "edge_beam_id_auto", "beam_name_auto", 80.0),
        ("secondary_beams", "secondary_beam_line_auto", "secondary_beam_id_auto", "beam_name_auto", 80.0),
    )
    for key, line_layer, id_layer, size_layer, const_w in beam_groups:
        for b in layout.get(key, []):
            s, e = b["start"], b["end"]
            pl = msp.add_lwpolyline([(float(s[0]), float(s[1])), (float(e[0]), float(e[1]))], close=False, dxfattribs={"layer": line_layer})
            pl.dxf.const_width = const_w
            mx, my = (float(s[0]) + float(e[0])) * 0.5, (float(s[1]) + float(e[1])) * 0.5
            ang = math.degrees(math.atan2(float(e[1]) - float(s[1]), float(e[0]) - float(s[0])))
            if ang > 90.0:
                ang -= 180.0
            elif ang <= -90.0:
                ang += 180.0
            sec_lbl = (b.get("section") or {}).get("label") or ""
            if sec_lbl:
                msp.add_text(sec_lbl, dxfattribs={"layer": size_layer, "height": 240.0, "rotation": ang, "insert": (mx, my)})
            if b.get("id"):
                msp.add_text(str(b["id"]), dxfattribs={"layer": id_layer, "height": 200.0, "rotation": ang, "insert": (mx, my - 240.0)})
            counts[key] += 1

    # Walls
    for idx, w in enumerate(layout.get("wall_centerlines", []), start=1):
        s, e = w["start"], w["end"]
        pl = msp.add_lwpolyline([(float(s[0]), float(s[1])), (float(e[0]), float(e[1]))], close=False, dxfattribs={"layer": "wall_centerline_auto"})
        pl.dxf.const_width = 120.0
        mx, my = (float(s[0]) + float(e[0])) * 0.5, (float(s[1]) + float(e[1])) * 0.5
        msp.add_text(f"WALL-{idx:03d}", dxfattribs={"layer": "wall_id_auto", "height": 260.0, "insert": (mx, my)})
        counts["walls"] += 1

    # Slabs
    annotated = annotate_slabs(layout.get("slabs", []), opening_regions or [])
    for slab in annotated:
        poly = slab.get("polygon") or []
        if len(poly) >= 3:
            pl = msp.add_lwpolyline([(float(p[0]), float(p[1])) for p in poly], close=True, dxfattribs={"layer": "slab_outline_auto"})
            pl.dxf.const_width = 30.0
            c = slab["center"]
            msp.add_text(str(slab["id"]), dxfattribs={"layer": "slab_id_auto", "height": 220.0, "insert": (float(c[0]), float(c[1]))})
            msp.add_text(f"h={slab['thickness']}", dxfattribs={"layer": "slab_thickness_auto", "height": 200.0, "insert": (float(c[0]), float(c[1]) - 260.0)})
            counts["slabs"] += 1

    out_path = Path(output_dxf).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_path))
    return dict(counts)
