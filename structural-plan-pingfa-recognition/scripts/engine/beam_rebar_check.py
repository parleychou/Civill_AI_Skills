from __future__ import annotations

import io
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict

from pyautocad import APoint, Autocad

from pingfa_config import (
    activate_main_doc,
    clear_layer,
    com_retry,
    ensure_layer,
    entity_polyline_points,
    find_open_document,
    layer_matches,
    load_config,
    out_path,
)
from pingfa_parser import parse_beam_longitudinal_area, parse_beam_stirrup_value

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

BEAM_ANNOTATION_LAYER = "beam_annotation_auto"
PASS_POINT_LAYER = "beam_rebar_check_point_pass_auto"
PASS_LINK_LAYER = "beam_rebar_check_link_pass_auto"
PASS_TEXT_LAYER = "beam_rebar_check_text_pass_auto"
FAIL_POINT_LAYER = "beam_rebar_check_point_fail_auto"
FAIL_LINK_LAYER = "beam_rebar_check_link_fail_auto"
FAIL_TEXT_LAYER = "beam_rebar_check_text_fail_auto"
LAYER_COLORS = {
    PASS_POINT_LAYER: 3,
    PASS_LINK_LAYER: 3,
    PASS_TEXT_LAYER: 3,
    FAIL_POINT_LAYER: 30,
    FAIL_LINK_LAYER: 30,
    FAIL_TEXT_LAYER: 30,
}

ANGLE_TOL_DEG = 12.0
PERP_TOL = 350.0
OVERLAP_RATIO_TOL = 0.55
MATCH_DIST_TOL = 1500.0
TEXT_TO_BEAM_PERP_TOL = 1800.0
TEXT_SIZE = 24.0
TEXT_OFFSET = 180.0
SIZE_TOL = 250.0


def point_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def seg_length(seg: dict) -> float:
    return point_distance(seg["start"], seg["end"])


def midpoint(seg: dict) -> tuple[float, float]:
    return ((seg["start"][0] + seg["end"][0]) / 2.0, (seg["start"][1] + seg["end"][1]) / 2.0)


def centroid(points: list[tuple[float, float]]) -> tuple[float, float] | None:
    if not points:
        return None
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def unit_vector(seg: dict) -> tuple[float, float]:
    dx, dy = seg["end"][0] - seg["start"][0], seg["end"][1] - seg["start"][1]
    l = math.hypot(dx, dy)
    return (1.0, 0.0) if l <= 1e-9 else (dx / l, dy / l)


def angle_diff_deg(a: dict, b: dict) -> float:
    ua, ub = unit_vector(a), unit_vector(b)
    return math.degrees(math.acos(max(-1.0, min(1.0, abs(ua[0] * ub[0] + ua[1] * ub[1])))))


def point_line_distance(pt: tuple[float, float], origin: tuple[float, float], axis: tuple[float, float]) -> float:
    px, py = pt[0] - origin[0], pt[1] - origin[1]
    proj = px * axis[0] + py * axis[1]
    return math.hypot(pt[0] - (origin[0] + proj * axis[0]), pt[1] - (origin[1] + proj * axis[1]))


def projection_span(seg: dict, origin: tuple[float, float], axis: tuple[float, float]) -> tuple[float, float]:
    vals = [(pt[0] - origin[0]) * axis[0] + (pt[1] - origin[1]) * axis[1] for pt in (seg["start"], seg["end"])]
    return min(vals), max(vals)


def projection_t(point: tuple[float, float], seg: dict) -> float:
    dx, dy = seg["end"][0] - seg["start"][0], seg["end"][1] - seg["start"][1]
    l2 = dx * dx + dy * dy
    return 0.0 if l2 <= 1e-9 else ((point[0] - seg["start"][0]) * dx + (point[1] - seg["start"][1]) * dy) / l2


def point_seg_perp(point: tuple[float, float], seg: dict) -> float:
    return point_line_distance(point, seg["start"], unit_vector(seg))


def parse_triplet(text: str) -> list[float] | None:
    if not text:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*", text)
    return [float(m.group(1)), float(m.group(2)), float(m.group(3))] if m else None


def parse_calc_stirrup(text: str) -> dict | None:
    if not text:
        return None
    m = re.fullmatch(r"\s*G\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*", text, flags=re.I)
    return {"dense": float(m.group(1)), "normal": float(m.group(2))} if m else None


def parse_calc_group(lines: list[str]) -> dict:
    stirrup = top = bottom = ""
    extras = []
    for line in [l.strip() for l in lines if l.strip()]:
        if line.upper().startswith("G"):
            stirrup = line
        elif re.fullmatch(r"\d+(?:\.\d+)?-\d+(?:\.\d+)?-\d+(?:\.\d+)?", line):
            if not top:
                top = line
            elif not bottom:
                bottom = line
            else:
                extras.append(line)
        else:
            extras.append(line)
    return {"stirrup_text": stirrup, "top_text": top, "bottom_text": bottom, "extra_texts": extras}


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
            if not size_compatible(c.get("size"), d.get("size")):
                continue
            dx = d["center"][0] - c["center"][0]
            dy = d["center"][1] - c["center"][1]
            counter[(round(dx / 50.0) * 50.0, round(dy / 50.0) * 50.0)] += 1
    ranked = [it[0] for it in counter.most_common(60)]
    if not ranked:
        raise RuntimeError("无法从柱中心生成梁计算书对位候选")
    best_res = None
    for coarse in ranked:
        pairs = []
        for c in calc_cols:
            shifted = (c["center"][0] + coarse[0], c["center"][1] + coarse[1])
            best = min(
                ((point_distance(shifted, d["center"]), d) for d in dwg_cols if size_compatible(c.get("size"), d.get("size"))),
                default=(1e18, None),
                key=lambda x: x[0],
            )
            if best[1] and best[0] <= 1200.0:
                pairs.append({"dx": best[1]["center"][0] - c["center"][0], "dy": best[1]["center"][1] - c["center"][1]})
        if not pairs:
            continue
        tx = statistics.median(p["dx"] for p in pairs)
        ty = statistics.median(p["dy"] for p in pairs)
        refined = []
        used = set()
        for c in calc_cols:
            shifted = (c["center"][0] + tx, c["center"][1] + ty)
            best = min(
                ((point_distance(shifted, d["center"]), d) for d in dwg_cols if d["id"] not in used and size_compatible(c.get("size"), d.get("size"))),
                default=(1e18, None),
                key=lambda x: x[0],
            )
            if best[1] and best[0] <= 500.0:
                used.add(best[1]["id"])
                refined.append({"calc": c["center"], "dwg": best[1]["center"], "distance": round(best[0], 3), "dwg_id": best[1]["id"]})
        score = (len(refined), -(sum(x["distance"] for x in refined) / max(1, len(refined))))
        if best_res is None or score > best_res["score"]:
            best_res = {"translation": (float(tx), float(ty)), "pairs": refined, "score": score}
    if best_res is None:
        raise RuntimeError("无法完成梁计算书柱中心对位")
    return best_res["translation"][0], best_res["translation"][1], best_res["pairs"]


def summarize_rebar_check_from_aggregated(
    dwg_beam: dict,
    agg_req: dict,
    is_cross_span_segment: bool = False,
    tols: dict | None = None,
) -> dict:
    tols = tols or {}
    area_abs = float(tols.get("beam_area_abs_tol", 0.4))
    area_rel = float(tols.get("beam_area_rel_tol", 0.03))
    stir_abs = float(tols.get("beam_stirrup_abs_tol", 0.03))
    stir_rel = float(tols.get("beam_stirrup_rel_tol", 0.05))

    through_area = parse_beam_longitudinal_area(dwg_beam.get("through_top_rebar", ""))
    left_area = parse_beam_longitudinal_area(dwg_beam.get("left_top_rebar", "")) if dwg_beam.get("has_original_top") else through_area
    right_area = parse_beam_longitudinal_area(dwg_beam.get("right_top_rebar", "")) if dwg_beam.get("has_original_top") else through_area
    bottom_area = parse_beam_longitudinal_area(dwg_beam.get("bottom_rebar", ""))
    stirrup_val = parse_beam_stirrup_value(dwg_beam.get("stirrup", ""))

    calc_stirrup = agg_req.get("stirrup") or {}
    lr, mr, rr = agg_req.get("top_left"), agg_req.get("top_mid"), agg_req.get("top_right")
    lr_chk = max((v for v in (lr, mr) if v is not None), default=None) if is_cross_span_segment else lr
    rr_chk = max((v for v in (mr, rr) if v is not None), default=None) if is_cross_span_segment else rr

    return {
        "required": {
            "top_left": lr,
            "top_mid": mr,
            "top_right": rr,
            "top_left_check": lr_chk,
            "top_right_check": rr_chk,
            "bottom_max": agg_req.get("bottom_max"),
            "stirrup": {"dense": calc_stirrup.get("dense"), "normal": calc_stirrup.get("normal")},
            "is_cross_span_segment": is_cross_span_segment,
        },
        "actual": {
            "top_left": left_area,
            "top_mid": through_area,
            "top_right": right_area,
            "bottom": bottom_area,
            "stirrup": stirrup_val,
        },
        "checks": {
            "top_left_ok": compare_ge(left_area, lr_chk, area_abs, area_rel),
            "top_mid_ok": None if is_cross_span_segment else compare_ge(through_area, mr, area_abs, area_rel),
            "top_right_ok": compare_ge(right_area, rr_chk, area_abs, area_rel),
            "bottom_ok": compare_ge(bottom_area, agg_req.get("bottom_max"), area_abs, area_rel),
            "stirrup_dense_ok": compare_ge(stirrup_val["dense"], calc_stirrup.get("dense"), stir_abs, stir_rel) if stirrup_val and calc_stirrup.get("dense") is not None else None,
            "stirrup_normal_ok": compare_ge(stirrup_val["normal"], calc_stirrup.get("normal"), stir_abs, stir_rel) if stirrup_val and calc_stirrup.get("normal") is not None else None,
        },
    }


def mismatch_reasons(summary: dict) -> list[str]:
    reasons = []
    chk, req, act = summary["checks"], summary["required"], summary["actual"]
    if chk["top_left_ok"] is False:
        reasons.append(f"左顶 {act['top_left']:.2f}<{req['top_left_check']:.2f}")
    if chk["top_mid_ok"] is False:
        reasons.append(f"跨中顶 {act['top_mid']:.2f}<{req['top_mid']:.2f}")
    if chk["top_right_ok"] is False:
        reasons.append(f"右顶 {act['top_right']:.2f}<{req['top_right_check']:.2f}")
    if chk["bottom_ok"] is False:
        reasons.append(f"底筋 {act['bottom']:.2f}<{req['bottom_max']:.2f}")
    if chk["stirrup_dense_ok"] is False and act["stirrup"] and req["stirrup"]:
        reasons.append(f"箍筋加密 {act['stirrup']['dense']:.2f}<{req['stirrup']['dense']:.2f}")
    if chk["stirrup_normal_ok"] is False and act["stirrup"] and req["stirrup"]:
        reasons.append(f"箍筋非加密 {act['stirrup']['normal']:.2f}<{req['stirrup']['normal']:.2f}")
    return reasons


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    calc_name = str(cfg.get("beam_calc_dwg") or "").strip()
    if not calc_name:
        raise RuntimeError("beam_calc_dwg is not configured in pingfa_config.json")

    acad = Autocad(create_if_not_exists=False)
    calc_doc = find_open_document(acad.app, calc_name)
    if calc_doc is None:
        raise RuntimeError(f"梁配筋计算书 DWG 未打开: {calc_name}")
    dwg_doc = activate_main_doc(acad, cfg)

    col_layers = cfg["layers"].get("calc_column", ["砼柱"])
    beam_layers = cfg["layers"].get("calc_beam_line", ["砼梁", "SPRE_SPECBE_TF"])
    txt_layers = cfg["layers"].get("calc_beam_text", ["dsptext_beam"])

    dwg_cols_raw = json.loads(out_path(cfg, "column_index_for_beams.json").read_text(encoding="utf-8")).get("columns", [])
    dwg_columns = [
        {"id": c["id"], "center": ((c["bbox"][0] + c["bbox"][2]) / 2.0, (c["bbox"][1] + c["bbox"][3]) / 2.0), "size": tuple(c.get("size") or [])}
        for c in dwg_cols_raw if len(c.get("bbox") or []) == 4
    ]

    def _extract_calc():
        cols, beams_raw, groups = [], [], defaultdict(list)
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
                    s = (float(obj.StartPoint[0]), float(obj.StartPoint[1]))
                    e = (float(obj.EndPoint[0]), float(obj.EndPoint[1]))
                    if point_distance(s, e) >= 50.0:
                        beams_raw.append({"start": s, "end": e, "layer": layer})
                elif layer_matches(layer, txt_layers, ["AUTO"]) and name in {"AcDbText", "AcDbMText"}:
                    pt = (float(obj.InsertionPoint[0]), float(obj.InsertionPoint[1]))
                    k = (round(pt[0] / 5.0) * 5.0, round(pt[1] / 5.0) * 5.0)
                    groups[k].append(str(obj.TextString))
            except Exception:
                continue
        return cols, beams_raw, groups

    calc_cols, calc_beams_raw, raw_groups = com_retry(_extract_calc)
    tx, ty, col_pairs = estimate_translation(calc_cols, dwg_columns)

    out_path(cfg, "beam_calc_to_dwg_alignment_result.json").write_text(
        json.dumps({"calc_document": calc_doc.Name, "dwg_document": dwg_doc.Name, "translation": [tx, ty], "matched_columns": len(col_pairs), "column_pairs": col_pairs}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    centerlines = json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8")).get("centerlines", [])
    mark_map = {it["segment_id"]: it for it in json.loads(out_path(cfg, "beam_segment_mark_result.json").read_text(encoding="utf-8")).get("segment_marks", [])}
    dwg_beams = [
        {
            "id": seg["id"],
            "mark": mark_map.get(seg["id"], {}).get("assigned_mark", seg["id"]),
            "section": mark_map.get(seg["id"], {}).get("section") or [seg.get("width", 0.0), 0.0],
            "start": tuple(seg["start"]),
            "end": tuple(seg["end"]),
            "left_top_rebar": mark_map.get(seg["id"], {}).get("left_top_rebar", ""),
            "right_top_rebar": mark_map.get(seg["id"], {}).get("right_top_rebar", ""),
            "through_top_rebar": mark_map.get(seg["id"], {}).get("through_top_rebar", ""),
            "bottom_rebar": mark_map.get(seg["id"], {}).get("bottom_rebar", ""),
            "stirrup": mark_map.get(seg["id"], {}).get("stirrup", ""),
            "has_original_top": bool(mark_map.get(seg["id"], {}).get("has_original_top")),
        }
        for seg in centerlines
    ]

    text_groups = []
    for idx, (pt, texts) in enumerate(raw_groups.items(), start=1):
        lines = [p.strip() for t in texts for p in t.replace("\\P", "\n").splitlines() if p.strip()]
        if lines:
            text_groups.append({"id": f"T{idx:03d}", "translated_point": (pt[0] + tx, pt[1] + ty), "parsed": parse_calc_group(lines)})

    # Attach each calc text group to nearest DWG beam directly
    grouped = defaultdict(list)
    pt_map = {it["id"]: it["translated_point"] for it in text_groups}
    for tg in text_groups:
        pt = tg["translated_point"]
        best = None
        for b in dwg_beams:
            perp = point_seg_perp(pt, b)
            t = projection_t(pt, b)
            if perp <= TEXT_TO_BEAM_PERP_TOL and -0.35 <= t <= 1.35:
                sc = perp * 2.0 + max(0.0, abs(t - 0.5) - 0.7) * 1000.0 + point_distance(pt, midpoint(b)) * 0.02
                if best is None or sc < best[0]:
                    best = (sc, b)
        if best is not None:
            grouped[best[1]["id"]].append(tg)

    mark_counts = Counter(b["mark"] for b in dwg_beams)
    tols = cfg.get("tolerances", {})
    dwg_map = {b["id"]: b for b in dwg_beams}

    matches = []
    for bid, items in grouped.items():
        b = dwg_map[bid]
        tl, tm, tr, bot, sd, sn = [], [], [], [], [], []
        for it in items:
            p = it["parsed"]
            trip = parse_triplet(p.get("top_text", "")) or [None, None, None]
            for arr, v in ((tl, trip[0]), (tm, trip[1]), (tr, trip[2])):
                if v is not None:
                    arr.append(v)
            bt = parse_triplet(p.get("bottom_text", "")) or []
            if bt:
                bot.append(max(bt))
            st = parse_calc_stirrup(p.get("stirrup_text", ""))
            if st:
                sd.append(st["dense"])
                sn.append(st["normal"])
        agg = {
            "top_left": max(tl) if tl else None,
            "top_mid": max(tm) if tm else None,
            "top_right": max(tr) if tr else None,
            "bottom_max": max(bot) if bot else None,
            "stirrup": {"dense": max(sd) if sd else None, "normal": max(sn) if sn else None},
            "source_group_ids": [it["id"] for it in items],
        }
        is_cross = mark_counts.get(b["mark"], 0) > 1
        summary = summarize_rebar_check_from_aggregated(b, agg, is_cross_span_segment=is_cross, tols=tols)
        reasons = mismatch_reasons(summary)
        matches.append(
            {
                "dwg_beam_id": bid,
                "dwg_mark": b["mark"],
                "dwg_section": b["section"],
                "calc_text_group_ids": agg["source_group_ids"],
                "annotation_anchor": centroid([pt_map[gid] for gid in agg["source_group_ids"]]),
                "calc_requirements_aggregated": agg,
                "comparison": summary,
                "mismatch_reasons": reasons,
            }
        )

    for lname in (PASS_POINT_LAYER, PASS_LINK_LAYER, PASS_TEXT_LAYER, FAIL_POINT_LAYER, FAIL_LINK_LAYER, FAIL_TEXT_LAYER):
        ensure_layer(dwg_doc, lname, LAYER_COLORS[lname])
        clear_layer(dwg_doc, lname)

    for item in matches:
        b = dwg_map[item["dwg_beam_id"]]
        is_fail = bool(item["mismatch_reasons"])
        pl = FAIL_POINT_LAYER if is_fail else PASS_POINT_LAYER
        ll = FAIL_LINK_LAYER if is_fail else PASS_LINK_LAYER
        tl = FAIL_TEXT_LAYER if is_fail else PASS_TEXT_LAYER
        anchor = item.get("annotation_anchor") or midpoint(b)
        ax, ay = unit_vector(b)
        tpt = (anchor[0] - ay * TEXT_OFFSET, anchor[1] + ax * TEXT_OFFSET)
        dwg_doc.ModelSpace.AddCircle(APoint(anchor[0], anchor[1], 0), 40).Layer = pl
        dwg_doc.ModelSpace.AddLine(APoint(anchor[0], anchor[1], 0), APoint(tpt[0], tpt[1], 0)).Layer = ll
        req, act = item["comparison"]["required"], item["comparison"]["actual"]
        lines = [
            f"{'未通过' if is_fail else '通过'} {b['mark']}",
            f"算顶 L/M/R: {req['top_left']}/{req['top_mid']}/{req['top_right']}",
            f"图顶 L/M/R: {act['top_left']}/{act['top_mid']}/{act['top_right']}",
            f"算底 max: {req['bottom_max']} | 图底: {act['bottom']}",
            "问题: " + "；".join(item["mismatch_reasons"]) if is_fail else "结果: OK",
        ]
        mt = dwg_doc.ModelSpace.AddMText(APoint(tpt[0], tpt[1], 0), 2200, "\\P".join(lines))
        mt.Layer = tl
        try:
            mt.Height = TEXT_SIZE
        except Exception:
            pass

    out_json = out_path(cfg, "beam_rebar_check_result.json")
    payload = {
        "calc_document": calc_doc.Name,
        "dwg_document": dwg_doc.Name,
        "translation": [tx, ty],
        "matched_column_count": len(col_pairs),
        "calc_text_group_count": len(text_groups),
        "matched_dwg_beam_count": len(matches),
        "mismatch_count": sum(1 for m in matches if m["mismatch_reasons"]),
        "matches": matches,
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("matched_column_count", "matched_dwg_beam_count", "mismatch_count")}, ensure_ascii=False, indent=2))
    print("json:", out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
