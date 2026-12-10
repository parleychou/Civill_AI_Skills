from __future__ import annotations

import io
import json
import math
import re
import sys

from pyautocad import ACAD, APoint, Autocad, aDouble
from shapely.geometry import LineString, Point
from shapely.ops import polygonize, unary_union

from pingfa_config import (
    activate_main_doc,
    affine_apply,
    clear_layer,
    ensure_layer,
    entity_polyline_points,
    entity_text_point,
    entity_text_string,
    iter_space_entities,
    layer_matches,
    load_config,
    out_path,
)
from pingfa_parser import (
    SLAB_PREFIXES,
    normalize_cad_text,
    parse_slab_support_bar_text,
)

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

RUN_LAYER = "beam_run_auto"
SLAB_OUTLINE_LAYER = "slab_outline_auto"
SLAB_ID_LAYER = "slab_id_auto"
SLAB_POINT_LAYER = "slab_point_auto"
SLAB_ANNOTATION_LAYER = "slab_annotation_auto"

TEXT_HEIGHT = 220.0
ANNOTATION_HEIGHT = 26.0
MIN_AREA = 1_000_000.0
MAX_AREA = 500_000_000.0
SLAB_TEXT_BBOX_PAD = 10_000.0
SLAB_TABLE_Y_TOL = 120.0
SLAB_POLY_TOL = 5.0
SLAB_RBAR_TEXT_DIST = 900.0
SLAB_EDGE_MIN_OVERLAP = 600.0

LAYER_COLORS = {
    SLAB_OUTLINE_LAYER: 2,
    SLAB_ID_LAYER: 2,
    SLAB_POINT_LAYER: 4,
    SLAB_ANNOTATION_LAYER: 6,
}

SLAB_MARK_RE = re.compile(r"(?<![A-Za-z])(LB|WB|XB)\s*(\d+[A-Za-z]?)", re.IGNORECASE)
THICKNESS_RE = re.compile(r"h\s*=\s*(\d{2,3})(?:\s*/\s*(\d{2,3}))?", re.IGNORECASE)


def extract_beam_run_lines(doc) -> list[dict]:
    lines: list[dict] = []
    for obj in doc.ModelSpace:
        try:
            if getattr(obj, "Layer", "") != RUN_LAYER:
                continue
            name = getattr(obj, "ObjectName", "")
            pts = None
            if name in {"AcDbPolyline", "AcDb2dPolyline"}:
                pts = entity_polyline_points(obj)
            elif name == "AcDbLine":
                sx, sy, _ = obj.StartPoint
                ex, ey, _ = obj.EndPoint
                pts = [(float(sx), float(sy)), (float(ex), float(ey))]
            if pts and len(pts) >= 2:
                lines.append({"points": pts, "object_name": name})
        except Exception:
            continue
    return lines


def beam_lines_bbox(beam_lines: list[dict]) -> tuple[float, float, float, float] | None:
    xs = [float(x) for it in beam_lines for x, _ in it["points"]]
    ys = [float(y) for it in beam_lines for _, y in it["points"]]
    return (min(xs), min(ys), max(xs), max(ys)) if xs and ys else None


def point_in_bbox(pt: tuple[float, float], bbox: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return (bbox[0] - pad) <= pt[0] <= (bbox[2] + pad) and (bbox[1] - pad) <= pt[1] <= (bbox[3] + pad)


def canonical_text(value: str) -> str:
    return value.replace(" ", "").upper()


def is_numeric_length(text: str) -> bool:
    cleaned = text.strip()
    return cleaned.isdigit() and 300 <= int(cleaned) <= 3500


def is_table_thickness(text: str) -> bool:
    cleaned = text.strip()
    return cleaned.isdigit() and 70 <= int(cleaned) <= 500


def is_rebar_spec(text: str) -> bool:
    cleaned = normalize_cad_text(text)
    return "@" in cleaned and "Φ" in cleaned


def extract_all_slab_texts(doc, cfg: dict) -> list[dict]:
    inc = cfg["layers"].get("slab_text", ["S-SLAB-TEXT", "SLAB-TEXT", "板标注"])
    allowed_blocks = cfg.get("blocks", {}).get("slab") or None
    max_depth = int(cfg.get("options", {}).get("max_block_depth", 6))

    dedup: dict[tuple[str, int, int], dict] = {}
    for obj, layer, tf, _stack in iter_space_entities(doc, allowed_blocks=allowed_blocks, max_depth=max_depth):
        name = getattr(obj, "ObjectName", "")
        if name not in {"AcDbText", "AcDbMText", "AcDbAttribute", "AcDbAttributeDefinition"}:
            continue
        if not layer_matches(layer, inc, ["AUTO"]):
            continue
        raw = entity_text_string(obj).strip()
        if not raw:
            continue
        pt = entity_text_point(obj)
        if pt is None:
            continue
        wx, wy = affine_apply(tf, pt)
        norm = normalize_cad_text(raw).replace("獗芞", "见图")
        cleaned = " ".join(norm.splitlines()).strip()
        key = (cleaned, round(wx / 5.0), round(wy / 5.0))
        if key not in dedup:
            dedup[key] = {
                "layer": layer,
                "raw": raw,
                "cleaned": cleaned,
                "normalized": norm,
                "point": (wx, wy),
                "object_name": name,
            }
    values = list(dedup.values())
    values.sort(key=lambda x: (x["point"][1], x["point"][0], x["normalized"]))
    return values


def extract_slab_rbars(doc, cfg: dict, beam_bbox: tuple[float, float, float, float] | None) -> list[dict]:
    inc = cfg["layers"].get("slab_rbar", ["S-SLAB-RBAR", "S-SLAB-REBAR", "板配筋"])
    allowed_blocks = cfg.get("blocks", {}).get("slab") or None
    max_depth = int(cfg.get("options", {}).get("max_block_depth", 6))

    result: list[dict] = []
    idx = 0
    for obj, layer, tf, _stack in iter_space_entities(doc, allowed_blocks=allowed_blocks, max_depth=max_depth):
        name = getattr(obj, "ObjectName", "")
        if name not in {"AcDbLine", "AcDbPolyline", "AcDb2dPolyline"}:
            continue
        if not layer_matches(layer, inc, ["AUTO"]):
            continue
        if name == "AcDbLine":
            try:
                pts = [
                    affine_apply(tf, (float(obj.StartPoint[0]), float(obj.StartPoint[1]))),
                    affine_apply(tf, (float(obj.EndPoint[0]), float(obj.EndPoint[1]))),
                ]
            except Exception:
                continue
        else:
            try:
                pts = [affine_apply(tf, p) for p in entity_polyline_points(obj)]
            except Exception:
                continue
        if len(pts) < 2:
            continue
        if beam_bbox is not None and not any(point_in_bbox(pt, beam_bbox, 1500.0) for pt in pts):
            continue
        line = LineString([pts[0], pts[-1]])
        if line.length < 200.0 or any(Point(p).distance(line) > 80.0 for p in pts):
            continue
        idx += 1
        result.append(
            {
                "id": f"SR{idx:03d}",
                "layer": layer,
                "points": [pts[0], pts[-1]],
                "line": line,
                "midpoint": [round(line.centroid.x, 2), round(line.centroid.y, 2)],
            }
        )
    return result


def parse_slab_inline_concentrated(text: str) -> dict:
    """Parse 16G101-1 in-plan concentrated slab mark (page_045-046, 050), e.g.:
    'LB5 h=150\\nB: XΦ10@135; YΦ10@110' or 'LB1 h=120 B&T: X&YΦ8@150'."""
    out: dict[str, str | None] = {"label": None, "thickness_mm": None, "bottom_rebar": None, "top_rebar": None}
    m = SLAB_MARK_RE.search(text)
    if m:
        out["label"] = f"{m.group(1).upper()}{m.group(2)}"
    tm = THICKNESS_RE.search(text)
    if tm:
        out["thickness_mm"] = tm.group(1)
    for line in text.splitlines():
        u = line.strip().upper()
        if u.startswith("B&T:"):
            spec = line.strip()[4:].strip()
            out["bottom_rebar"] = spec
            out["top_rebar"] = spec
        elif u.startswith("B:"):
            out["bottom_rebar"] = line.strip()[2:].strip()
        elif u.startswith("T:"):
            out["top_rebar"] = line.strip()[2:].strip()
    return out


def extract_default_slab_mark(table_items: list[dict]) -> str | None:
    for item in table_items:
        text = item["cleaned"]
        if any(k in text for k in ("未注明楼板均为", "未注明板均为", "未注板均为")):
            m = SLAB_MARK_RE.search(text)
            if m:
                return f"{m.group(1).upper()}{m.group(2)}"
    return None


def parse_slab_table_and_inline_specs(
    all_items: list[dict],
    beam_bbox: tuple[float, float, float, float] | None,
) -> tuple[dict[str, dict], str | None]:
    outside = list(all_items) if beam_bbox is None else [it for it in all_items if not point_in_bbox(it["point"], beam_bbox, SLAB_TEXT_BBOX_PAD)]
    by_label: dict[str, dict] = {}

    # 1. Check inline 16G101-1 concentrated marks inside plan (e.g. LB5 h=150 B:XΦ10@135 YΦ10@110)
    for item in all_items:
        parsed = parse_slab_inline_concentrated(item["normalized"])
        if parsed["label"] and (parsed["thickness_mm"] or parsed["bottom_rebar"] or parsed["top_rebar"]):
            lbl = parsed["label"]
            prev = by_label.get(lbl, {"label": lbl})
            for k in ("thickness_mm", "bottom_rebar", "top_rebar"):
                if parsed[k] and not prev.get(k):
                    prev[k] = parsed[k]
            by_label[lbl] = prev

    # 2. Check tabular slab schedule outside plan bbox
    rows: list[dict] = []
    label_items = [it for it in outside if SLAB_MARK_RE.match(it["cleaned"])]
    for label_item in label_items:
        lx, ly = label_item["point"]
        same_row = [
            it for it in outside
            if abs(it["point"][1] - ly) <= SLAB_TABLE_Y_TOL and abs(it["point"][0] - lx) <= 12000.0
        ]
        thickness = None
        top_rebar = None
        bottom_rebar = None
        for it in same_row:
            text = it["cleaned"]
            u = text.upper()
            if thickness is None and is_table_thickness(text):
                thickness = text
            elif u.startswith("B&T:"):
                val = text[4:].strip()
                bottom_rebar = val
                top_rebar = val
            elif u.startswith("T:"):
                top_rebar = text[2:].strip()
            elif u.startswith("B:"):
                bottom_rebar = text[2:].strip()
        if thickness or top_rebar or bottom_rebar:
            m = SLAB_MARK_RE.match(label_item["cleaned"])
            lbl = f"{m.group(1).upper()}{m.group(2)}" if m else label_item["cleaned"].upper()
            rows.append(
                {
                    "label": lbl,
                    "point": label_item["point"],
                    "thickness_mm": thickness,
                    "top_rebar": top_rebar,
                    "bottom_rebar": bottom_rebar,
                }
            )
    rows.sort(key=lambda x: (x["point"][1], x["point"][0]))
    for idx, row in enumerate(rows):
        if not row.get("thickness_mm"):
            for j in list(range(idx - 1, -1, -1)) + list(range(idx + 1, len(rows))):
                if rows[j].get("thickness_mm"):
                    row["thickness_mm"] = rows[j]["thickness_mm"]
                    break
        lbl = row["label"]
        prev = by_label.get(lbl)
        if prev is None:
            by_label[lbl] = row
        else:
            for k in ("thickness_mm", "top_rebar", "bottom_rebar"):
                if row.get(k) and not prev.get(k):
                    prev[k] = row[k]

    return by_label, extract_default_slab_mark(all_items)


def load_beam_segment_runs(cfg: dict) -> list[dict]:
    # Prefer new formal beam_run_rebuild_result.json, fall back to legacy beam_run_match_result.json
    rebuild_path = out_path(cfg, "beam_run_rebuild_result.json")
    if rebuild_path.exists():
        data = json.loads(rebuild_path.read_text(encoding="utf-8"))
        out = []
        for it in data.get("items", []):
            out.append(
                {
                    "segment_id": it["segment_id"],
                    "label": it.get("assigned_mark") or it.get("label") or it["segment_id"],
                    "draw_start": it.get("draw_start") or it["start"],
                    "draw_end": it.get("draw_end") or it["end"],
                }
            )
        return out
    legacy_path = out_path(cfg, "beam_run_match_result.json")
    if legacy_path.exists():
        return list(json.loads(legacy_path.read_text(encoding="utf-8")).get("segment_runs") or [])
    return []


def interval_overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(max(a0, a1), max(b0, b1)) - max(min(a0, a1), min(b0, b1)))


def edge_overlap_length(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], d: tuple[float, float]) -> float:
    if abs(a[0] - b[0]) >= abs(a[1] - b[1]):
        return interval_overlap(a[0], b[0], c[0], d[0])
    return interval_overlap(a[1], b[1], c[1], d[1])


def build_closed_regions(beam_lines: list[dict]):
    shapely_lines = []
    for item in beam_lines:
        pts = item["points"]
        for a, b in zip(pts, pts[1:]):
            if math.hypot(b[0] - a[0], b[1] - a[1]) >= 1.0:
                shapely_lines.append(LineString([a, b]))
    if not shapely_lines:
        return []
    merged = unary_union(shapely_lines)
    polys = [p for p in polygonize(merged) if MIN_AREA <= float(p.area) <= MAX_AREA]
    polys.sort(key=lambda p: (-p.area, p.centroid.y, p.centroid.x))
    return polys


def unique_polygon_points(poly) -> list[tuple[float, float]]:
    pts = [(float(x), float(y)) for x, y in poly.exterior.coords[:-1]]
    result: list[tuple[float, float]] = []
    for pt in pts:
        if not result or math.hypot(pt[0] - result[-1][0], pt[1] - result[-1][1]) > 1.0:
            result.append(pt)
    if len(result) > 1 and math.hypot(result[0][0] - result[-1][0], result[0][1] - result[-1][1]) <= 1.0:
        result.pop()
    return result


def choose_slab_label(poly, slab_mark_texts: list[dict]) -> dict | None:
    inside = []
    centroid = poly.representative_point()
    for item in slab_mark_texts:
        pt = Point(item["point"])
        if poly.contains(pt) or poly.touches(pt):
            inside.append((centroid.distance(pt), item))
    if not inside:
        return None
    inside.sort(key=lambda x: (x[0], canonical_text(x[1]["cleaned"])))
    return inside[0][1]


def build_support_bar_catalog(slab_texts_all: list[dict]) -> dict[str, dict]:
    """Catalog numbered slab support bars (e.g. ①Φ8@150, ⑦Φ12@100) so reused marks like ⑦(2) inherit spec."""
    catalog: dict[str, dict] = {}
    for item in slab_texts_all:
        parsed = parse_slab_support_bar_text(item["cleaned"])
        if parsed["bar_no"] and parsed["spec"]:
            catalog[parsed["bar_no"]] = parsed
    return catalog


def support_text_candidates_near_line(
    slab_texts_all: list[dict],
    line: LineString,
    bar_catalog: dict[str, dict],
) -> tuple[str | None, int | None]:
    spec_cands: list[tuple[float, str]] = []
    len_cands: list[tuple[float, int]] = []
    for item in slab_texts_all:
        pt = Point(item["point"])
        dist = line.distance(pt)
        if dist > SLAB_RBAR_TEXT_DIST:
            continue
        parsed = parse_slab_support_bar_text(item["cleaned"])
        if parsed["spec"]:
            spec_cands.append((dist, parsed["spec"]))
        elif parsed["is_reused_ref"] and parsed["bar_no"] in bar_catalog:
            spec_cands.append((dist, bar_catalog[parsed["bar_no"]]["spec"]))
        elif is_numeric_length(item["cleaned"]):
            len_cands.append((dist, int(item["cleaned"])))
    spec = min(spec_cands, default=(None, None))[1]
    length = min(len_cands, default=(None, None))[1]
    return spec, length


def assign_supports_to_slabs(
    slabs: list[dict],
    segment_runs: list[dict],
    slab_rbars: list[dict],
    slab_texts_all: list[dict],
) -> None:
    bar_catalog = build_support_bar_catalog(slab_texts_all)
    for slab in slabs:
        poly = slab["_poly"]
        pts = unique_polygon_points(poly)
        centroid = poly.centroid
        support = {"left": [], "right": [], "top": [], "bottom": []}
        edges = []
        for i in range(len(pts)):
            a, b = pts[i], pts[(i + 1) % len(pts)]
            edge_line = LineString([a, b])
            if edge_line.length < 100.0:
                continue
            if abs(a[0] - b[0]) >= abs(a[1] - b[1]):
                side = "bottom" if ((a[1] + b[1]) / 2.0) <= centroid.y else "top"
            else:
                side = "left" if ((a[0] + b[0]) / 2.0) <= centroid.x else "right"
            touching = []
            for seg in segment_runs:
                bline = LineString([tuple(seg["draw_start"]), tuple(seg["draw_end"])])
                if edge_line.distance(bline) > SLAB_POLY_TOL:
                    continue
                ov = edge_overlap_length(a, b, tuple(seg["draw_start"]), tuple(seg["draw_end"]))
                if ov >= 300.0:
                    touching.append((ov, seg))
            touching.sort(key=lambda x: (-x[0], x[1]["label"]))
            beam = touching[0][1] if touching else None

            cands = []
            for rbar in slab_rbars:
                line = rbar["line"]
                if not poly.buffer(20.0).intersects(line) or not edge_line.buffer(80.0).intersects(line):
                    continue
                inside_len = line.intersection(poly.buffer(5.0)).length
                if inside_len < SLAB_EDGE_MIN_OVERLAP:
                    continue
                mid_dist = math.hypot(line.centroid.x - edge_line.centroid.x, line.centroid.y - edge_line.centroid.y)
                cands.append((mid_dist, -inside_len, rbar))
            cands.sort(key=lambda x: (x[0], x[1]))
            chosen = cands[0][2] if cands else None
            spec, length = (support_text_candidates_near_line(slab_texts_all, chosen["line"], bar_catalog) if chosen else (None, None))
            edge = {
                "side": side,
                "edge_start": [round(a[0], 2), round(a[1], 2)],
                "edge_end": [round(b[0], 2), round(b[1], 2)],
                "beam_segment_id": beam["segment_id"] if beam else None,
                "beam_label": beam["label"] if beam else None,
                "support_rbar_line_id": chosen["id"] if chosen else None,
                "top_support_rebar": spec,
                "extension_length_mm": length,
                "total_support_rebar": f"{slab.get('top_rebar') or '0'} + {spec}" if spec else None,
            }
            edges.append(edge)
            if spec:
                support[side] = [
                    {
                        "beam_segment_id": edge["beam_segment_id"],
                        "beam_label": edge["beam_label"],
                        "top_support_rebar": spec,
                        "extension_length_mm": length,
                        "total_support_rebar": edge["total_support_rebar"],
                    }
                ]
        slab["edges"] = edges
        slab["support_rebars"] = support


def draw_polygon(model, pts: list[tuple[float, float]], layer: str) -> None:
    coords: list[float] = []
    for x, y in pts:
        coords.extend([x, y, 0.0])
    poly = model.AddPolyline(aDouble(*coords))
    poly.Closed = True
    poly.Layer = layer


def draw_point_marker(model, x: float, y: float, layer: str, size: float = 120.0) -> None:
    l1 = model.AddLine(APoint(x - size, y, 0), APoint(x + size, y, 0))
    l1.Layer = layer
    l2 = model.AddLine(APoint(x, y - size, 0), APoint(x, y + size, 0))
    l2.Layer = layer


def add_centered_text(model, text: str, x: float, y: float, layer: str) -> None:
    obj = model.AddText(text, APoint(x, y, 0), TEXT_HEIGHT)
    obj.Layer = layer
    obj.Alignment = ACAD.acAlignmentMiddleCenter
    obj.TextAlignmentPoint = APoint(x, y, 0)


def build_slab_annotation(slab: dict) -> str:
    lines = [f"{slab['slab_id']} {slab.get('slab_mark') or 'LB?'}"]
    if slab.get("thickness_mm"):
        lines.append(f"板厚: {slab['thickness_mm']}")
    lines.append(f"底筋: {slab.get('bottom_rebar') or '待确认'}")
    lines.append(f"上部贯通筋: {slab.get('top_rebar') or '无/见图'}")
    for side_cn, key in (("左支座", "left"), ("右支座", "right"), ("上支座", "top"), ("下支座", "bottom")):
        items = slab.get("support_rebars", {}).get(key) or []
        if not items:
            lines.append(f"{side_cn}: 无")
        else:
            parts = [f"{it['top_support_rebar']}, L={it['extension_length_mm']}" if it.get("extension_length_mm") else it["top_support_rebar"] for it in items[:2]]
            lines.append(f"{side_cn}: {'; '.join(parts)}")
    return "\\P".join(lines)


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    result_json = out_path(cfg, "slab_recognition_result.json")

    for layer in (SLAB_OUTLINE_LAYER, SLAB_ID_LAYER, SLAB_POINT_LAYER, SLAB_ANNOTATION_LAYER):
        ensure_layer(doc, layer, LAYER_COLORS[layer])
        clear_layer(doc, layer)

    beam_lines = extract_beam_run_lines(doc)
    beam_bbox = beam_lines_bbox(beam_lines)
    all_texts = extract_all_slab_texts(doc, cfg)
    mark_texts_all = [it for it in all_texts if SLAB_MARK_RE.search(it["cleaned"])]
    mark_texts = mark_texts_all if beam_bbox is None else [it for it in mark_texts_all if point_in_bbox(it["point"], beam_bbox, SLAB_TEXT_BBOX_PAD)]

    regions = build_closed_regions(beam_lines)
    slab_table_by_label, default_mark = parse_slab_table_and_inline_specs(all_texts, beam_bbox)
    segment_runs = load_beam_segment_runs(cfg)
    slab_rbars = extract_slab_rbars(doc, cfg, beam_bbox)

    opts = cfg.get("options", {})
    slabs = []
    for idx, poly in enumerate(regions, start=1):
        rep = poly.representative_point()
        label_item = choose_slab_label(poly, mark_texts)
        slab_id = f"SLAB-{idx:03d}"
        if label_item:
            m = SLAB_MARK_RE.search(label_item["cleaned"])
            slab_mark = f"{m.group(1).upper()}{m.group(2)}" if m else label_item["cleaned"].upper()
        else:
            slab_mark = default_mark or "LB1"
        table_row = slab_table_by_label.get(slab_mark, {})
        pts = [(float(x), float(y)) for x, y in poly.exterior.coords[:-1]]
        draw_polygon(doc.ModelSpace, pts, SLAB_OUTLINE_LAYER)
        draw_point_marker(doc.ModelSpace, rep.x, rep.y, SLAB_POINT_LAYER)
        add_centered_text(doc.ModelSpace, slab_id, rep.x, rep.y, SLAB_ID_LAYER)
        slabs.append(
            {
                "id": f"S{idx:03d}",
                "slab_id": slab_id,
                "label": slab_id,
                "slab_mark": slab_mark,
                "area": round(float(poly.area), 2),
                "representative_point": [round(rep.x, 2), round(rep.y, 2)],
                "polygon": [[round(x, 2), round(y, 2)] for x, y in pts],
                "label_text": label_item,
                "thickness_mm": table_row.get("thickness_mm") or opts.get("default_slab_thickness_mm"),
                "top_rebar": table_row.get("top_rebar") or opts.get("default_slab_top_rebar"),
                "bottom_rebar": table_row.get("bottom_rebar") or opts.get("default_slab_bottom_rebar"),
                "_poly": poly,
            }
        )

    assign_supports_to_slabs(slabs, segment_runs, slab_rbars, all_texts)
    for slab in slabs:
        txt = doc.ModelSpace.AddMText(
            APoint(slab["representative_point"][0] + 260.0, slab["representative_point"][1] - 260.0, 0),
            4500.0,
            build_slab_annotation(slab),
        )
        txt.Layer = SLAB_ANNOTATION_LAYER
        try:
            txt.Height = ANNOTATION_HEIGHT
        except Exception:
            pass

    payload = {
        "document": doc.Name,
        "beam_run_layer": RUN_LAYER,
        "slab_text_layer_keys": cfg["layers"].get("slab_text", []),
        "beam_line_count": len(beam_lines),
        "slab_text_count": len(mark_texts),
        "slab_text_count_raw": len(mark_texts_all),
        "beam_bbox": [round(v, 2) for v in beam_bbox] if beam_bbox else None,
        "slab_table_by_label": slab_table_by_label,
        "default_slab_mark": default_mark,
        "slab_rbar_count": len(slab_rbars),
        "slab_count": len(slabs),
        "slabs": [{k: v for k, v in s.items() if not k.startswith("_")} for s in slabs],
    }
    result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("document:", doc.Name)
    print("beam_line_count:", len(beam_lines))
    print("slab_count:", len(slabs))
    print("json:", result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
