from __future__ import annotations

import io
import json
import math
import statistics
import sys
from collections import Counter

from pyautocad import APoint, Autocad
from shapely.geometry import LineString, Point, Polygon

from pingfa_config import (
    activate_main_doc,
    clear_layer,
    com_retry,
    ensure_layer,
    entity_polyline_points,
    entity_text_point,
    entity_text_string,
    find_open_document,
    layer_matches,
    load_config,
    out_path,
)
from pingfa_parser import (
    normalize_cad_text,
    parse_slab_rebar_area_per_m,
    parse_slab_xy_rebar,
)

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

PASS_POINT_LAYER = "slab_rebar_check_point_pass_auto"
PASS_LINK_LAYER = "slab_rebar_check_link_pass_auto"
PASS_TEXT_LAYER = "slab_rebar_check_text_pass_auto"
FAIL_POINT_LAYER = "slab_rebar_check_point_fail_auto"
FAIL_LINK_LAYER = "slab_rebar_check_link_fail_auto"
FAIL_TEXT_LAYER = "slab_rebar_check_text_fail_auto"
LAYER_COLORS = {
    PASS_POINT_LAYER: 3,
    PASS_LINK_LAYER: 3,
    PASS_TEXT_LAYER: 3,
    FAIL_POINT_LAYER: 30,
    FAIL_LINK_LAYER: 30,
    FAIL_TEXT_LAYER: 30,
}

TEXT_HEIGHT = 24.0
TEXT_OFFSET = 180.0
SIZE_TOL = 250.0
POINT_MATCH_TOL = 1200.0
SLAB_TEXT_INSIDE_PAD = 200.0
EDGE_NEAR_TOL = 1400.0
BEAM_EDGE_TOL = 220.0
BEAM_EDGE_OVERLAP_TOL = 600.0


def point_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def normalize_vec(dx: float, dy: float) -> tuple[float, float]:
    l = math.hypot(dx, dy)
    return (1.0, 0.0) if l <= 1e-9 else (dx / l, dy / l)


def weighted_side_axis(segments: list[dict]) -> tuple[float, float] | None:
    if not segments:
        return None
    sx = sy = 0.0
    ref = None
    for seg in segments:
        a, b = tuple(seg["start"]), tuple(seg["end"])
        l = point_distance(a, b)
        if l <= 1e-9:
            continue
        ux, uy = (b[0] - a[0]) / l, (b[1] - a[1]) / l
        if ref is None:
            ref = (ux, uy)
        elif ux * ref[0] + uy * ref[1] < 0:
            ux, uy = -ux, -uy
        sx += ux * l
        sy += uy * l
    return None if (abs(sx) <= 1e-9 and abs(sy) <= 1e-9) else normalize_vec(sx, sy)


def side_coord_normal(segments: list[dict], normal: tuple[float, float]) -> float | None:
    vals, wts = [], []
    for seg in segments:
        a, b = tuple(seg["start"]), tuple(seg["end"])
        l = point_distance(a, b)
        if l <= 1e-9:
            continue
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        vals.append(mid[0] * normal[0] + mid[1] * normal[1])
        wts.append(l)
    return sum(v * w for v, w in zip(vals, wts)) / sum(wts) if vals else None


def effective_span_between_sides(sa: list[dict], sb: list[dict], wa: float, wb: float) -> float | None:
    if not sa or not sb:
        return None
    ax_a, ax_b = weighted_side_axis(sa), weighted_side_axis(sb)
    if ax_a is None or ax_b is None or abs(ax_a[0] * ax_b[0] + ax_a[1] * ax_b[1]) < math.cos(math.radians(20.0)):
        return None
    axis = normalize_vec(ax_a[0] + ax_b[0], ax_a[1] + ax_b[1])
    normal = (-axis[1], axis[0])
    ca, cb = side_coord_normal(sa, normal), side_coord_normal(sb, normal)
    if ca is None or cb is None:
        return None
    return max(0.0, abs(ca - cb) - wa / 2.0 - wb / 2.0)


def total_support_area(top_through_area: float | None, support_text: str | None) -> float | None:
    """16G101-1 §5.3.2 (page_049.png): Total top support area = top through rebar + support non-through rebar."""
    sup = parse_slab_rebar_area_per_m(support_text)
    if top_through_area is None and sup is None:
        return None
    return round((top_through_area or 0.0) + (sup or 0.0), 3)


def compute_slab_edge_totals(
    bottom_rebar: str | None,
    top_rebar: str | None,
    support_rebars: dict,
    *,
    fallback_to_bottom_when_top_absent: bool = False,
) -> tuple[dict[str, float | None], dict[str, float | None]]:
    """Compute bottom X/Y areas and top-support edge totals (cm²/m).

    Axis convention:
    - Left & Right edges are vertical beams -> bars perpendicular to them span in the **X** direction!
    - Top & Bottom edges are horizontal beams -> bars perpendicular to them span in the **Y** direction!
    """
    bottom_xy = parse_slab_xy_rebar(bottom_rebar)
    top_xy = parse_slab_xy_rebar(top_rebar)
    edge_total: dict[str, float | None] = {}
    for side in ("left", "right", "top", "bottom"):
        axis_key = "x" if side in ("left", "right") else "y"
        base_top = top_xy.get(axis_key)
        if base_top is None and fallback_to_bottom_when_top_absent:
            base_top = bottom_xy.get(axis_key)
        sup_list = support_rebars.get(side) or []
        sup_spec = sup_list[0].get("top_support_rebar") if sup_list else None
        edge_total[side] = total_support_area(base_top, sup_spec)
    return bottom_xy, edge_total


def compare_ge(actual: float | None, required: float | None, abs_tol: float, rel_tol: float) -> bool | None:
    if actual is None or required is None:
        return None
    return float(actual) + max(abs_tol, float(required) * rel_tol) >= float(required)


def size_compatible(sa, sb) -> bool:
    if not sa or not sb:
        return True
    aa, ab = sorted((float(sa[0]), float(sa[1])))
    ba, bb = sorted((float(sb[0]), float(sb[1])))
    return abs(aa - ba) <= SIZE_TOL and abs(ab - bb) <= SIZE_TOL


def estimate_translation(calc_cols: list[dict], dwg_cols: list[dict]) -> tuple[float, float, list[dict]]:
    counter = Counter()
    for c in calc_cols:
        for d in dwg_cols:
            if size_compatible(c.get("size"), d.get("size")):
                dx = d["center"][0] - c["center"][0]
                dy = d["center"][1] - c["center"][1]
                counter[(round(dx / 50.0) * 50.0, round(dy / 50.0) * 50.0)] += 1
    ranked = [it[0] for it in counter.most_common(60)]
    if not ranked:
        raise RuntimeError("无法从柱中心生成板计算书对位候选")
    best_res = None
    for coarse in ranked:
        pairs = []
        for c in calc_cols:
            sh = (c["center"][0] + coarse[0], c["center"][1] + coarse[1])
            best = min(((point_distance(sh, d["center"]), d) for d in dwg_cols if size_compatible(c.get("size"), d.get("size"))), default=(1e18, None), key=lambda x: x[0])
            if best[1] and best[0] <= POINT_MATCH_TOL:
                pairs.append({"dx": best[1]["center"][0] - c["center"][0], "dy": best[1]["center"][1] - c["center"][1]})
        if not pairs:
            continue
        tx, ty = statistics.median(p["dx"] for p in pairs), statistics.median(p["dy"] for p in pairs)
        refined, used = [], set()
        for c in calc_cols:
            sh = (c["center"][0] + tx, c["center"][1] + ty)
            best = min(((point_distance(sh, d["center"]), d) for d in dwg_cols if d["id"] not in used and size_compatible(c.get("size"), d.get("size"))), default=(1e18, None), key=lambda x: x[0])
            if best[1] and best[0] <= 500.0:
                used.add(best[1]["id"])
                refined.append({"calc": c["center"], "dwg": best[1]["center"], "distance": round(best[0], 3), "dwg_id": best[1]["id"]})
        sc = (len(refined), -(sum(x["distance"] for x in refined) / max(1, len(refined))))
        if best_res is None or sc > best_res["score"]:
            best_res = {"translation": (float(tx), float(ty)), "pairs": refined, "score": sc}
    if best_res is None:
        raise RuntimeError("无法完成板计算书柱中心对位")
    return best_res["translation"][0], best_res["translation"][1], best_res["pairs"]


def compare_slab(dwg_slab: dict, calc_req: dict, tols: dict | None = None) -> dict:
    tols = tols or {}
    area_abs = float(tols.get("slab_area_abs_tol", 5.0))
    area_rel = float(tols.get("slab_area_rel_tol", 0.03))
    len_abs = float(tols.get("slab_length_abs_tol", 100.0))
    len_rel = float(tols.get("slab_length_rel_tol", 0.05))

    min_len = round(float(dwg_slab["short_span_mm"]) / 4.0, 3) if dwg_slab.get("short_span_mm") else None
    required = {
        "bottom_x": calc_req.get("bottom_x"),
        "bottom_y": calc_req.get("bottom_y"),
        "left": calc_req.get("top_left"),
        "right": calc_req.get("top_right"),
        "top": calc_req.get("top_top"),
        "bottom": calc_req.get("top_bottom"),
        "min_length": {
            side: (min_len if calc_req.get(key) not in (None, 0.0) and dwg_slab.get("edge_has_support", {}).get(side) else None)
            for side, key in (("left", "top_left"), ("right", "top_right"), ("top", "top_top"), ("bottom", "top_bottom"))
        },
    }
    actual = {
        "bottom_x": dwg_slab["bottom_xy"]["x"],
        "bottom_y": dwg_slab["bottom_xy"]["y"],
        "left": dwg_slab["edge_total"]["left"],
        "right": dwg_slab["edge_total"]["right"],
        "top": dwg_slab["edge_total"]["top"],
        "bottom": dwg_slab["edge_total"]["bottom"],
        "length": {s: dwg_slab["edge_length"].get(s) for s in ("left", "right", "top", "bottom")},
    }
    checks = {k: compare_ge(actual[k], required[k], area_abs, area_rel) for k in ("bottom_x", "bottom_y", "left", "right", "top", "bottom")}
    checks["length"] = {s: compare_ge(actual["length"].get(s), required["min_length"].get(s), len_abs, len_rel) for s in ("left", "right", "top", "bottom")}
    return {"required": required, "actual": actual, "checks": checks}


def mismatch_reasons(summary: dict) -> list[str]:
    reasons = []
    for k, title in (("bottom_x", "底筋X"), ("bottom_y", "底筋Y"), ("left", "左边支座"), ("right", "右边支座"), ("top", "上边支座"), ("bottom", "下边支座")):
        if summary["checks"].get(k) is False:
            reasons.append(f"{title} {summary['actual'][k]:.2f}<{summary['required'][k]:.2f}")
    for s, title in (("left", "左边长度"), ("right", "右边长度"), ("top", "上边长度"), ("bottom", "下边长度")):
        if summary["checks"]["length"].get(s) is False:
            reasons.append(f"{title} {float(summary['actual']['length'][s] or 0):.0f}<{float(summary['required']['min_length'][s] or 0):.0f}")
    return reasons


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    calc_name = str(cfg.get("slab_calc_dwg") or "").strip()
    if not calc_name:
        raise RuntimeError("slab_calc_dwg is not configured in pingfa_config.json")

    acad = Autocad(create_if_not_exists=False)
    calc_doc = find_open_document(acad.app, calc_name)
    if calc_doc is None:
        raise RuntimeError(f"楼板配筋计算书 DWG 未打开: {calc_name}")
    dwg_doc = activate_main_doc(acad, cfg)

    col_layers = cfg["layers"].get("calc_column", ["砼柱"])
    bot_layers = cfg["layers"].get("calc_slab_bottom_text", ["12"])
    top_layers = cfg["layers"].get("calc_slab_top_text", ["13"])
    beam_layers = cfg["layers"].get("calc_beam_line", ["砼梁"])
    fallback_bot = bool(cfg.get("options", {}).get("slab_support_adds_bottom_when_top_absent", False))

    dwg_cols = [
        {"id": c["id"], "center": ((c["bbox"][0] + c["bbox"][2]) / 2.0, (c["bbox"][1] + c["bbox"][3]) / 2.0), "size": tuple(c.get("size") or [])}
        for c in json.loads(out_path(cfg, "column_index_for_beams.json").read_text(encoding="utf-8")).get("columns", [])
        if len(c.get("bbox") or []) == 4
    ]

    def _extract_calc():
        cols, texts, beams = [], [], []
        for obj in calc_doc.ModelSpace:
            try:
                layer = getattr(obj, "Layer", "")
                name = getattr(obj, "ObjectName", "")
                if layer_matches(layer, col_layers, ["AUTO"]) and name in {"AcDbPolyline", "AcDb2dPolyline"}:
                    pts = entity_polyline_points(obj)
                    if len(pts) >= 4:
                        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                        cols.append({"center": ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0), "size": (max(xs) - min(xs), max(ys) - min(ys))})
                elif layer_matches(layer, beam_layers, ["AUTO"]) and name == "AcDbLine":
                    beams.append(((float(obj.StartPoint[0]), float(obj.StartPoint[1])), (float(obj.EndPoint[0]), float(obj.EndPoint[1]))))
                elif layer_matches(layer, bot_layers) or layer_matches(layer, top_layers):
                    raw = entity_text_string(obj).strip()
                    pt = entity_text_point(obj)
                    if raw and pt:
                        deg = float(math.degrees(float(getattr(obj, "Rotation", 0.0) or 0.0)) % 180.0)
                        texts.append({"kind": "bottom" if layer_matches(layer, bot_layers) else "top", "text": normalize_cad_text(raw), "point": pt, "rotation_deg": deg})
            except Exception:
                continue
        return cols, texts, beams

    calc_cols, calc_texts_raw, calc_beams_raw = com_retry(_extract_calc)
    tx, ty, col_pairs = estimate_translation(calc_cols, dwg_cols)
    out_path(cfg, "slab_calc_to_dwg_alignment_result.json").write_text(
        json.dumps({"calc_document": calc_doc.Name, "dwg_document": dwg_doc.Name, "translation": [tx, ty], "matched_columns": len(col_pairs), "column_pairs": col_pairs}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    calc_texts = [{**it, "point": (it["point"][0] + tx, it["point"][1] + ty)} for it in calc_texts_raw]

    slab_data = json.loads(out_path(cfg, "slab_recognition_result.json").read_text(encoding="utf-8"))
    align_path = out_path(cfg, "slab_alignment_check_result.json")
    no_by_dwg = {it["dwg_id"]: it for it in json.loads(align_path.read_text(encoding="utf-8")).get("dwg_summaries", [])} if align_path.exists() else {}
    beam_marks = json.loads(out_path(cfg, "beam_segment_mark_result.json").read_text(encoding="utf-8")).get("segment_marks", [])
    beam_cl = json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8")).get("centerlines", [])
    bw_map = {it["segment_id"]: float(it["section"][0]) for it in beam_marks if it.get("section")}
    bg_map = {s["id"]: {"start": tuple(s["start"]), "end": tuple(s["end"])} for s in beam_cl}

    dwg_slabs = []
    for item in slab_data.get("slabs", []):
        poly = Polygon(item["polygon"])
        if not poly.is_valid:
            poly = poly.buffer(0)
        minx, miny, maxx, maxy = poly.bounds
        edge_bw = {"left": 0.0, "right": 0.0, "top": 0.0, "bottom": 0.0}
        side_segs = {"left": [], "right": [], "top": [], "bottom": []}
        for e in item.get("edges") or []:
            s, sid = e.get("side"), e.get("beam_segment_id")
            if s in edge_bw and sid in bw_map:
                edge_bw[s] = max(edge_bw[s], bw_map[sid])
            if s in side_segs and sid in bg_map:
                side_segs[s].append(bg_map[sid])
        eff_x = effective_span_between_sides(side_segs["left"], side_segs["right"], edge_bw["left"], edge_bw["right"]) or max(0.0, (maxx - minx) - edge_bw["left"] / 2.0 - edge_bw["right"] / 2.0)
        eff_y = effective_span_between_sides(side_segs["top"], side_segs["bottom"], edge_bw["top"], edge_bw["bottom"]) or max(0.0, (maxy - miny) - edge_bw["top"] / 2.0 - edge_bw["bottom"] / 2.0)
        sup_rebars = item.get("support_rebars") or {}
        bottom_xy, edge_total = compute_slab_edge_totals(item.get("bottom_rebar"), item.get("top_rebar"), sup_rebars, fallback_to_bottom_when_top_absent=fallback_bot)
        dwg_slabs.append(
            {
                "id": item["id"],
                "slab_id": item["slab_id"],
                "slab_mark": item.get("slab_mark"),
                "ydb_nos": no_by_dwg.get(item["id"], {}).get("ydb_nos", []),
                "polygon": poly,
                "rep": tuple(item["representative_point"]),
                "short_span_mm": round(min(eff_x, eff_y), 2),
                "bottom_xy": bottom_xy,
                "edge_total": edge_total,
                "edge_length": {s: ((sup_rebars.get(s) or [{}])[0].get("extension_length_mm") if sup_rebars.get(s) else None) for s in ("left", "right", "top", "bottom")},
                "edge_has_support": {s: bool((sup_rebars.get(s) or [{}])[0].get("top_support_rebar")) if sup_rebars.get(s) else False for s in ("left", "right", "top", "bottom")},
            }
        )

    tols = cfg.get("tolerances", {})
    matches = []
    for slab in dwg_slabs:
        poly = slab["polygon"]
        coords = list(poly.exterior.coords)
        c = poly.centroid
        edges = []
        for a, b in zip(coords, coords[1:]):
            line = LineString([a, b])
            if line.length < 100.0:
                continue
            side = ("bottom" if (a[1] + b[1]) / 2.0 <= c.y else "top") if abs(a[0] - b[0]) >= abs(a[1] - b[1]) else ("left" if (a[0] + b[0]) / 2.0 <= c.x else "right")
            edges.append((side, line))
        bot_d = {"x": [], "y": []}
        top_d = {"left": [], "right": [], "top": [], "bottom": []}
        anchors = []
        for it in calc_texts:
            pt = Point(it["point"])
            if not (poly.buffer(SLAB_TEXT_INSIDE_PAD).contains(pt) or poly.buffer(SLAB_TEXT_INSIDE_PAD).touches(pt)):
                continue
            try:
                area = round(float(it["text"]) / 100.0, 3)
            except Exception:
                continue
            anchors.append(it["point"])
            if it["kind"] == "bottom":
                axis = "y" if abs((it["rotation_deg"] % 180.0) - 90.0) <= 20.0 else "x"
                bot_d[axis].append(area)
            elif edges:
                nearest_side = min(edges, key=lambda e: e[1].distance(pt))[0]
                top_d[nearest_side].append(area)
        calc_req = {
            "bottom_x": max(bot_d["x"]) if bot_d["x"] else None,
            "bottom_y": max(bot_d["y"]) if bot_d["y"] else None,
            "top_left": max(top_d["left"]) if top_d["left"] else None,
            "top_right": max(top_d["right"]) if top_d["right"] else None,
            "top_top": max(top_d["top"]) if top_d["top"] else None,
            "top_bottom": max(top_d["bottom"]) if top_d["bottom"] else None,
        }
        summary = compare_slab(slab, calc_req, tols=tols)
        reasons = mismatch_reasons(summary)
        anchor = (sum(p[0] for p in anchors) / len(anchors), sum(p[1] for p in anchors) / len(anchors)) if anchors else slab["rep"]
        matches.append(
            {
                "dwg_id": slab["id"],
                "dwg_slab_id": slab["slab_id"],
                "dwg_slab_mark": slab.get("slab_mark"),
                "ydb_nos": slab["ydb_nos"],
                "comparison": summary,
                "mismatch_reasons": reasons,
                "calc_anchor": [round(anchor[0], 3), round(anchor[1], 3)],
            }
        )

    for lname in (PASS_POINT_LAYER, PASS_LINK_LAYER, PASS_TEXT_LAYER, FAIL_POINT_LAYER, FAIL_LINK_LAYER, FAIL_TEXT_LAYER):
        ensure_layer(dwg_doc, lname, LAYER_COLORS[lname])
        clear_layer(dwg_doc, lname)

    for item in matches:
        is_fail = bool(item["mismatch_reasons"])
        pl = FAIL_POINT_LAYER if is_fail else PASS_POINT_LAYER
        ll = FAIL_LINK_LAYER if is_fail else PASS_LINK_LAYER
        tl = FAIL_TEXT_LAYER if is_fail else PASS_TEXT_LAYER
        x, y = item["calc_anchor"]
        tx2, ty2 = x + TEXT_OFFSET, y - TEXT_OFFSET
        dwg_doc.ModelSpace.AddCircle(APoint(x, y, 0), 40).Layer = pl
        dwg_doc.ModelSpace.AddLine(APoint(x, y, 0), APoint(tx2, ty2, 0)).Layer = ll
        req, act = item["comparison"]["required"], item["comparison"]["actual"]
        lines = [
            f"{'未通过' if is_fail else '通过'} {item['dwg_slab_id']}",
            f"算底 X/Y: {req['bottom_x']}/{req['bottom_y']} | 图底: {act['bottom_x']}/{act['bottom_y']}",
            f"算支 L/R/T/B: {req['left']}/{req['right']}/{req['top']}/{req['bottom']}",
            f"图支 L/R/T/B: {act['left']}/{act['right']}/{act['top']}/{act['bottom']}",
            "问题: " + "；".join(item["mismatch_reasons"]) if is_fail else "结果: OK",
        ]
        mt = dwg_doc.ModelSpace.AddMText(APoint(tx2, ty2, 0), 2600, "\\P".join(lines))
        mt.Layer = tl
        try:
            mt.Height = TEXT_HEIGHT
        except Exception:
            pass

    out_json = out_path(cfg, "slab_rebar_check_result.json")
    payload = {
        "calc_document": calc_doc.Name,
        "dwg_document": dwg_doc.Name,
        "translation": [tx, ty],
        "matched_column_count": len(col_pairs),
        "calc_text_count": len(calc_texts),
        "matched_dwg_slab_count": len(matches),
        "mismatch_count": sum(1 for m in matches if m["mismatch_reasons"]),
        "matches": matches,
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("matched_column_count", "matched_dwg_slab_count", "mismatch_count")}, ensure_ascii=False, indent=2))
    print("json:", out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
