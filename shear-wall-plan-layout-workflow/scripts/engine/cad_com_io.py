# -*- coding: utf-8 -*-
"""AutoCAD COM geometry extractor and *_auto layer drawer for shear-wall plans."""

from __future__ import annotations

import math
import time
from collections import Counter
from typing import Any

from dxf_cad_io import AUTO_LAYER_SPECS, _detect_regions, _in_bbox, _layer_in_set, _normalize_axes, _poly_in_bbox, _seg_in_bbox
from geometry_utils import clean_polygon_vertices, line_length, polyline_to_segments, round_point
from project_config import normalize_layer_config, strip_layer_prefix


def retry_com(fn, label: str = "COM op", tries: int = 8, delay: float = 0.25):
    for attempt in range(tries):
        try:
            return fn()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(delay * (attempt + 1))


def ensure_layer(doc, layer_name: str, color: int):
    for layer in doc.Layers:
        try:
            if layer.Name == layer_name:
                layer.color = color
                for attr, val in (("LayerOn", True), ("Freeze", False), ("Lock", False)):
                    try:
                        setattr(layer, attr, val)
                    except Exception:
                        pass
                return layer
        except Exception:
            continue
    layer = doc.Layers.Add(layer_name)
    try:
        layer.color = color
    except Exception:
        pass
    return layer


def clear_auto_layers(doc, layer_names: list[str] | None = None) -> int:
    targets = set(layer_names or AUTO_LAYER_SPECS.keys())
    ms = doc.ModelSpace
    to_del = []
    for idx in range(ms.Count):
        try:
            ent = ms.Item(idx)
            if getattr(ent, "Layer", "") in targets:
                to_del.append(ent)
        except Exception:
            continue
    removed = 0
    for ent in to_del:
        try:
            ent.Delete()
            removed += 1
        except Exception:
            continue
    return removed


def _compose_tf(base, ins, rot, sx, sy):
    return {
        "tx": base["tx"] + ins[0],
        "ty": base["ty"] + ins[1],
        "rotation": base["rotation"] + rot,
        "sx": base["sx"] * sx,
        "sy": base["sy"] * sy,
    }


def _tf_pt(pt, tf):
    x = float(pt[0]) * tf["sx"]
    y = float(pt[1]) * tf["sy"]
    a = tf["rotation"]
    return round_point((x * math.cos(a) - y * math.sin(a) + tf["tx"], x * math.sin(a) + y * math.cos(a) + tf["ty"]))


def extract_shear_geometry_from_com(
    doc,
    layer_config: dict[str, Any] | None = None,
    is_roof: bool | None = None,
    region_bbox: list[float] | None = None,
    shear_params: dict[str, Any] | None = None,
    max_depth: int = 8,
) -> dict[str, Any]:
    try:
        from comtypes.client import GetBestInterface
    except Exception:
        GetBestInterface = None

    cfg = normalize_layer_config(layer_config)
    params = shear_params or {}
    min_open_area = float(params.get("opening_min_area_mm2", 180000.0))
    stair_gap = float(params.get("stair_cluster_gap_mm", 700.0))
    doc_name = str(getattr(doc, "Name", "") or "")
    low = doc_name.lower()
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

    axis_lines, sw_lines, sw_polys, col_polys = [], [], [], []
    look_lines, open_lines, open_polys = [], [], []
    stair_lines, stair_polys, infill_lines, infill_polys = [], [], [], []
    dw_segs, room_texts = [], []

    blocks_cache: dict[str, Any] = {}
    id_tf = {"tx": 0.0, "ty": 0.0, "rotation": 0.0, "sx": 1.0, "sy": 1.0}

    def get_blk(name):
        if name not in blocks_cache:
            try:
                blocks_cache[name] = doc.Blocks.Item(name)
            except Exception:
                blocks_cache[name] = None
        return blocks_cache[name]

    def walk(container, tf, inh="", depth=0):
        if depth > max_depth:
            return
        cnt = getattr(container, "Count", 0)
        for i in range(cnt):
            try:
                ent = container.Item(i)
                if GetBestInterface is not None:
                    try:
                        ent = GetBestInterface(ent)
                    except Exception:
                        pass
                raw_lyr = str(getattr(ent, "Layer", "") or "")
                eff = strip_layer_prefix(inh if raw_lyr == "0" and inh else raw_lyr)
                oname = str(getattr(ent, "ObjectName", "") or "")
            except Exception:
                continue

            if oname == "AcDbBlockReference":
                bname = str(getattr(ent, "EffectiveName", "") or getattr(ent, "Name", ""))
                blk = get_blk(bname)
                if blk is None:
                    continue
                try:
                    ins = ent.InsertionPoint
                    ntf = _compose_tf(tf, (float(ins[0]), float(ins[1])), float(getattr(ent, "Rotation", 0.0) or 0.0), float(getattr(ent, "XScaleFactor", 1.0) or 1.0), float(getattr(ent, "YScaleFactor", 1.0) or 1.0))
                except Exception:
                    ntf = tf
                walk(blk, ntf, eff if eff != "0" else inh, depth + 1)
                continue

            if oname == "AcDbLine":
                try:
                    p1, p2 = _tf_pt(ent.StartPoint, tf), _tf_pt(ent.EndPoint, tf)
                except Exception:
                    continue
                if not _seg_in_bbox(p1, p2, region_bbox):
                    continue
                rec = {"layer": eff, "start": p1, "end": p2}
                if _layer_in_set(eff, axis_set): axis_lines.append(rec)
                if _layer_in_set(eff, sw_set): sw_lines.append(rec)
                if _layer_in_set(eff, look_set): look_lines.append(rec)
                if _layer_in_set(eff, open_set): open_lines.append(rec)
                if _layer_in_set(eff, stair_set): stair_lines.append(rec)
                if _layer_in_set(eff, infill_set): infill_lines.append(rec)
                if _layer_in_set(eff, dw_set): dw_segs.append(rec)

            elif oname in ("AcDbPolyline", "AcDb2dPolyline"):
                try:
                    coords = list(ent.Coordinates)
                    step = 2 if oname == "AcDbPolyline" else 3
                    pts = [_tf_pt((coords[k], coords[k + 1]), tf) for k in range(0, len(coords) - step + 1, step)]
                    closed = bool(getattr(ent, "Closed", False))
                except Exception:
                    continue
                if len(pts) < 2 or not _poly_in_bbox(pts, region_bbox):
                    continue
                if not closed and len(pts) >= 4 and line_length(pts[0], pts[-1]) <= 2.0:
                    closed = True
                prec = {"layer": eff, "closed": closed, "points": pts}
                if _layer_in_set(eff, axis_set): axis_lines.extend(polyline_to_segments(prec))
                if _layer_in_set(eff, sw_set): sw_polys.append(prec)
                if _layer_in_set(eff, col_set): col_polys.append(prec)
                if _layer_in_set(eff, look_set): look_lines.extend(polyline_to_segments(prec))
                if _layer_in_set(eff, open_set): open_polys.append(prec)
                if _layer_in_set(eff, stair_set):
                    stair_polys.append(prec)
                    stair_lines.extend(polyline_to_segments(prec))
                if _layer_in_set(eff, infill_set): infill_polys.append(prec)
                if _layer_in_set(eff, dw_set): dw_segs.extend(polyline_to_segments(prec))

            elif oname == "AcDbArc" and _layer_in_set(eff, dw_set):
                try:
                    c = ent.Center
                    r = float(ent.Radius)
                    sa, ea = float(ent.StartAngle), float(ent.EndAngle)
                    if ea <= sa: ea += math.pi * 2.0
                    pts = [_tf_pt((c[0] + r * math.cos(sa + (ea - sa) * k / 6.0), c[1] + r * math.sin(sa + (ea - sa) * k / 6.0)), tf) for k in range(7)]
                    for a, b in zip(pts, pts[1:]):
                        if _seg_in_bbox(a, b, region_bbox):
                            dw_segs.append({"layer": eff, "start": a, "end": b})
                except Exception:
                    continue

            elif oname in ("AcDbText", "AcDbMText") and _layer_in_set(eff, room_set):
                try:
                    pt = _tf_pt(ent.InsertionPoint, tf)
                    if _in_bbox(pt, region_bbox):
                        txt = str(getattr(ent, "TextString", "") or "").strip()
                        if txt:
                            room_texts.append({"text": txt, "point": pt, "layer": eff})
                except Exception:
                    continue

    retry_com(lambda: walk(doc.ModelSpace, id_tf), f"extract COM geometry from {doc_name}")

    explicit_cols = []
    for cp in col_polys:
        pts = clean_polygon_vertices(cp["points"], tol=1.0)
        if len(pts) == 4 and cp.get("closed"):
            e0, e1 = line_length(pts[0], pts[1]), line_length(pts[1], pts[2])
            if e0 >= 150.0 and e1 >= 150.0:
                c = [round(sum(p[0] for p in pts) / 4.0, 3), round(sum(p[1] for p in pts) / 4.0, 3)]
                explicit_cols.append({"outline": pts, "center": c, "actual_center": c, "width": round(max(e0, e1), 1), "height": round(min(e0, e1), 1)})

    axes = _normalize_axes(axis_lines)
    opening_regions = _detect_regions(open_polys, open_lines, min_area=min_open_area)
    stair_regions = _detect_regions(stair_polys, stair_lines, min_area=400000.0, cluster_fallback_gap=stair_gap)
    if roof:
        opening_regions = opening_regions + stair_regions

    return {
        "doc_name": doc_name,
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


def draw_shear_layout_to_com(doc, layout: dict[str, Any], stages: set[str] | None = None) -> dict[str, int]:
    """Draw generated shear-wall layout onto AutoCAD *_auto layers."""
    from pyautocad import APoint, aDouble

    active_stages = stages or {"shear-walls", "primary-beams", "infill-walls", "sub-beams", "slabs"}
    for lname, color in AUTO_LAYER_SPECS.items():
        ensure_layer(doc, lname, color)

    ms = doc.ModelSpace
    counts: Counter = Counter()

    def add_pl(pts, layer_name, closed=False, width=None):
        flat = []
        for p in pts:
            flat.extend([float(p[0]), float(p[1])])
        pl = ms.AddLightWeightPolyline(aDouble(*flat))
        pl.Layer = layer_name
        pl.Closed = bool(closed)
        if width is not None:
            try:
                pl.ConstantWidth = float(width)
            except Exception:
                pass
        return pl

    if "shear-walls" in active_stages:
        bpoly = layout.get("boundary_polygon") or []
        if len(bpoly) >= 3:
            add_pl(bpoly, "project_boundary_auto", closed=True)
            counts["boundary"] += 1
        for ax in layout.get("axes", []):
            s, e = ax["start"], ax["end"]
            ln = ms.AddLine(APoint(s[0], s[1], 0.0), APoint(e[0], e[1], 0.0))
            ln.Layer = "grid_axis_auto"
            counts["axes"] += 1
        for sw in layout.get("shear_walls", []):
            s, e = sw["start"], sw["end"]
            add_pl([s, e], "shear_wall_centerline_auto", closed=False, width=float(sw.get("thickness") or 200.0))
            t = ms.AddText(f"{sw['id']}({sw['section']['label']})", APoint((s[0] + e[0]) * 0.5, (s[1] + e[1]) * 0.5, 0.0), 180.0)
            t.Layer = "shear_wall_id_auto"
            counts["shear_walls"] += 1
        for col in layout.get("columns", []):
            if len(col.get("outline") or []) >= 3:
                add_pl(col["outline"], "column_outline_auto", closed=True)
            c = col["center"]
            cir = ms.AddCircle(APoint(c[0], c[1], 0.0), 100.0)
            cir.Layer = "column_mark_auto"
            t = ms.AddText(str(col["id"]), APoint(c[0] + 150.0, c[1] + 150.0, 0.0), 200.0)
            t.Layer = "column_id_auto"
            counts["columns"] += 1

    groups = []
    if "primary-beams" in active_stages:
        groups.extend(
            [
                ("link_beams", "link_beam_line_auto", "link_beam_id_auto", 120.0),
                ("main_beams", "main_beam_line_auto", "main_beam_id_auto", 100.0),
                ("validation_beams", "main_beam_validation_auto", "main_beam_validation_id_auto", 100.0),
                ("cantilever_beams", "cantilever_beam_line_auto", "cantilever_beam_id_auto", 90.0),
                ("edge_beams", "edge_beam_line_auto", "edge_beam_id_auto", 80.0),
            ]
        )
    if "sub-beams" in active_stages:
        groups.append(("secondary_beams", "secondary_beam_line_auto", "secondary_beam_id_auto", 70.0))

    for key, lyr, id_lyr, cw in groups:
        for b in layout.get(key, []):
            s, e = b["start"], b["end"]
            add_pl([s, e], lyr, closed=False, width=cw)
            mx, my = (s[0] + e[0]) * 0.5, (s[1] + e[1]) * 0.5
            lbl = (b.get("section") or {}).get("label") or ""
            if lbl:
                t1 = ms.AddText(lbl, APoint(mx, my, 0.0), 200.0)
                t1.Layer = "beam_name_auto"
            if b.get("id"):
                t2 = ms.AddText(str(b["id"]), APoint(mx, my - 200.0, 0.0), 170.0)
                t2.Layer = id_lyr
            counts[key] += 1

    if "infill-walls" in active_stages:
        for w in layout.get("infill_wall_centerlines", []):
            add_pl([w["start"], w["end"]], "infill_wall_centerline_auto", closed=False, width=50.0)
            counts["infill_walls"] += 1

    if "slabs" in active_stages:
        for sl in layout.get("slabs", []):
            if len(sl.get("polygon") or []) >= 3:
                add_pl(sl["polygon"], "slab_outline_auto", closed=True, width=25.0)
            c = sl.get("interior_point") or sl["center"]
            tag = f"{sl['id']}(HOLE)" if sl.get("room_is_hole") else (f"{sl['id']}(STAIR)" if sl.get("is_stair") else sl["id"])
            t1 = ms.AddText(tag, APoint(c[0], c[1], 0.0), 180.0)
            t1.Layer = "slab_id_auto"
            if not sl.get("room_is_hole"):
                t2 = ms.AddText(f"h={sl['thickness']}", APoint(c[0], c[1] - 220.0, 0.0), 160.0)
                t2.Layer = "slab_thickness_auto"
            counts["slabs"] += 1

    return dict(counts)
