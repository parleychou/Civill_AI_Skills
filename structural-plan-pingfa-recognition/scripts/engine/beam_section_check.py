from __future__ import annotations

import io
import json
import math
import sqlite3
import sys
from pathlib import Path

from pyautocad import APoint, Autocad

from build_ydb_to_dwg_column_alignment import resolve_stdflr_id
from pingfa_config import activate_main_doc, clear_layer, ensure_layer, load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

ANGLE_TOL_DEG = 18.0
PERP_TOL = 450.0
POINT_LAYER = "beam_section_check_point_auto"
LINK_LAYER = "beam_section_check_link_auto"
TEXT_LAYER = "beam_section_check_text_auto"
NO_LAYER = "beam_section_check_no_auto"
LAYER_COLORS = {POINT_LAYER: 1, LINK_LAYER: 6, TEXT_LAYER: 1, NO_LAYER: 3}


def load_alignment(cfg: dict) -> tuple[float, float]:
    data = json.loads(out_path(cfg, "ydb_to_dwg_alignment_result.json").read_text(encoding="utf-8"))
    tx, ty = data["translation"]
    return float(tx), float(ty)


def load_ydb_beams(cfg: dict) -> list[dict]:
    ydb_path = Path(str(cfg.get("ydb_path") or ""))
    conn = sqlite3.connect(str(ydb_path))
    cur = conn.cursor()
    stdflr_id, _ = resolve_stdflr_id(cur, cfg)
    cur.execute(
        """
        SELECT b.ID, b.No_, b.StdFlrID, b.SectID, b.GridID,
               j1.X AS X1, j1.Y AS Y1, j2.X AS X2, j2.Y AS Y2,
               s.Kind, s.b AS SectB, s.h AS SectH
        FROM tblBeamSeg b
        LEFT JOIN tblGrid g ON b.GridID = g.ID
        LEFT JOIN tblJoint j1 ON g.Jt1ID = j1.ID
        LEFT JOIN tblJoint j2 ON g.Jt2ID = j2.ID
        LEFT JOIN tblBeamSect s ON b.SectID = s.ID
        WHERE b.StdFlrID = ?
        ORDER BY b.No_
        """,
        (stdflr_id,),
    )
    cols = [d[0] for d in cur.description]
    beams = []
    for row in cur.fetchall():
        it = dict(zip(cols, row))
        beams.append(
            {
                "id": int(it["ID"]),
                "no": int(it["No_"]),
                "start": (float(it["X1"] or 0.0), float(it["Y1"] or 0.0)),
                "end": (float(it["X2"] or 0.0), float(it["Y2"] or 0.0)),
                "section": [float(it["SectB"] or 0.0), float(it["SectH"] or 0.0)],
                "kind": it["Kind"],
            }
        )
    conn.close()
    return beams


def load_dwg_beams(cfg: dict) -> list[dict]:
    centerlines = json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8")).get("centerlines", [])
    seg_marks = json.loads(out_path(cfg, "beam_segment_mark_result.json").read_text(encoding="utf-8")).get("segment_marks", [])
    mark_map = {it["segment_id"]: it for it in seg_marks}

    # Support either formal beam_span_rule_rebuild_result.json or legacy beam_run_match_result.json
    span_path = out_path(cfg, "beam_span_rule_rebuild_result.json")
    span_map = {}
    if span_path.exists():
        span_map = {it["segment_id"]: it for it in json.loads(span_path.read_text(encoding="utf-8")).get("segments", [])}

    beams = []
    for seg in centerlines:
        mark = mark_map.get(seg["id"], {})
        span = span_map.get(seg["id"], {})
        section = list(mark.get("section") or span.get("section") or [seg.get("width", 0.0), 0.0])
        assigned = mark.get("assigned_mark") or span.get("assigned_mark") or seg["id"]
        family = span.get("family_mark") or mark.get("run_id") or assigned.split("-")[0]
        beams.append(
            {
                "id": seg["id"],
                "mark": assigned,
                "run_id": mark.get("run_id") or family,
                "family_mark": family,
                "start": tuple(seg["start"]),
                "end": tuple(seg["end"]),
                "section": section,
                "section_known": bool(len(section) >= 2 and float(section[1] or 0.0) > 0.0),
                "width": float(seg.get("width", 0.0)),
            }
        )
    return beams


def seg_length(seg: dict) -> float:
    return math.hypot(seg["end"][0] - seg["start"][0], seg["end"][1] - seg["start"][1])


def unit_vector(seg: dict) -> tuple[float, float]:
    dx, dy = seg["end"][0] - seg["start"][0], seg["end"][1] - seg["start"][1]
    l = math.hypot(dx, dy)
    return (1.0, 0.0) if l < 1e-6 else (dx / l, dy / l)


def midpoint(seg: dict) -> tuple[float, float]:
    return ((seg["start"][0] + seg["end"][0]) / 2.0, (seg["start"][1] + seg["end"][1]) / 2.0)


def point_line_distance(point: tuple[float, float], origin: tuple[float, float], axis: tuple[float, float]) -> float:
    px, py = point[0] - origin[0], point[1] - origin[1]
    proj = px * axis[0] + py * axis[1]
    return math.hypot(point[0] - (origin[0] + proj * axis[0]), point[1] - (origin[1] + proj * axis[1]))


def projection_span(seg: dict, origin: tuple[float, float], axis: tuple[float, float]) -> tuple[float, float]:
    vals = [(pt[0] - origin[0]) * axis[0] + (pt[1] - origin[1]) * axis[1] for pt in (seg["start"], seg["end"])]
    return min(vals), max(vals)


def projection_value(point: tuple[float, float], origin: tuple[float, float], axis: tuple[float, float]) -> float:
    return (point[0] - origin[0]) * axis[0] + (point[1] - origin[1]) * axis[1]


def angle_diff_deg(seg_a: dict, seg_b: dict) -> float:
    ua, ub = unit_vector(seg_a), unit_vector(seg_b)
    return math.degrees(math.acos(max(-1.0, min(1.0, abs(ua[0] * ub[0] + ua[1] * ub[1])))))


def overlap_metrics(ydb_seg: dict, dwg_seg: dict, overlap_tol: float = 0.70, perp_tol: float = PERP_TOL) -> dict | None:
    ang = angle_diff_deg(ydb_seg, dwg_seg)
    if ang > ANGLE_TOL_DEG:
        return None
    axis = unit_vector(ydb_seg)
    perp = (point_line_distance(dwg_seg["start"], ydb_seg["start"], axis) + point_line_distance(dwg_seg["end"], ydb_seg["start"], axis)) / 2.0
    if perp > perp_tol:
        return None
    sy, sd = projection_span(ydb_seg, ydb_seg["start"], axis), projection_span(dwg_seg, ydb_seg["start"], axis)
    overlap = max(0.0, min(sy[1], sd[1]) - max(sy[0], sd[0]))
    ly, ld = seg_length(ydb_seg), seg_length(dwg_seg)
    if min(ly, ld) < 1e-6:
        return None
    ratio = overlap / ly
    if ratio < overlap_tol:
        return None
    return {
        "angle_diff_deg": round(ang, 3),
        "perp_distance": round(perp, 3),
        "overlap_length": round(overlap, 3),
        "overlap_ratio": round(ratio, 4),
    }


def section_equivalent(y_sec, d_sec, tol_mm: float = 20.0) -> bool:
    return abs(float(y_sec[0]) - float(d_sec[0])) <= tol_mm and abs(float(y_sec[1]) - float(d_sec[1])) <= tol_mm


def merged_run_geometry(members: list[dict]) -> dict:
    pts = [p for m in members for p in (m["start"], m["end"])]
    axis = unit_vector({"start": pts[0], "end": pts[-1]})
    vals = sorted((projection_value(pt, pts[0], axis), pt) for pt in pts)
    return {"start": vals[0][1], "end": vals[-1][1]}


def match_and_summarize(ydb_beams: list[dict], dwg_beams: list[dict], overlap_tol: float, sec_tol: float):
    run_groups: dict[str, list[dict]] = {}
    for it in dwg_beams:
        run_groups.setdefault(it.get("run_id") or it["id"], []).append(it)
    run_merged = {rid: merged_run_geometry(mems) for rid, mems in run_groups.items()}

    raw_matches = []
    matched_ydb_raw: set[int] = set()
    for yb in ydb_beams:
        best = None
        for db in dwg_beams:
            m = overlap_metrics(yb, db, overlap_tol=overlap_tol, perp_tol=PERP_TOL)
            if m:
                score = m["overlap_ratio"] * 10000.0 - m["perp_distance"] - m["angle_diff_deg"] * 10.0
                if best is None or score > best[0]:
                    best = (score, db, m)
        if best is None:
            for rid, merged in run_merged.items():
                m = overlap_metrics(yb, merged, overlap_tol=overlap_tol, perp_tol=600.0)
                if not m:
                    continue
                mems = run_groups[rid]
                db = min(mems, key=lambda it: abs(projection_value(midpoint(it), merged["start"], unit_vector(merged)) - projection_value(midpoint(yb), merged["start"], unit_vector(merged))))
                score = m["overlap_ratio"] * 10000.0 - m["perp_distance"] - m["angle_diff_deg"] * 10.0
                if best is None or score > best[0]:
                    best = (score, db, {**m, "run_fallback": True})
        if best is None:
            continue
        _, db, m = best
        y_sec = [round(float(yb["section"][0])), round(float(yb["section"][1]))]
        d_sec = [round(float(db["section"][0])), round(float(db["section"][1]))]
        raw_matches.append(
            {
                "ydb_id": yb["id"],
                "ydb_no": yb["no"],
                "dwg_id": db["id"],
                "dwg_mark": db["mark"],
                "ydb_section": y_sec,
                "dwg_section": d_sec,
                "section_ok": None if not db["section_known"] else section_equivalent(y_sec, d_sec, sec_tol),
                "section_known": db["section_known"],
                "metrics": m,
                "ydb_mid": [round(v, 3) for v in midpoint(yb)],
                "dwg_mid": [round(v, 3) for v in midpoint(db)],
            }
        )
        matched_ydb_raw.add(yb["id"])

    by_dwg: dict[str, list[dict]] = {}
    for it in raw_matches:
        by_dwg.setdefault(it["dwg_id"], []).append(it)
    dwg_by_id = {it["id"]: it for it in dwg_beams}

    summaries = []
    for dwg_id, items in by_dwg.items():
        sec_scores: dict[tuple[int, int], float] = {}
        no_scores: dict[int, float] = {}
        for it in items:
            sc = it["metrics"]["overlap_length"] - it["metrics"]["perp_distance"]
            k = tuple(it["ydb_section"])
            sec_scores[k] = sec_scores.get(k, 0.0) + sc
            no_scores[it["ydb_no"]] = no_scores.get(it["ydb_no"], 0.0) + sc
        dom_sec = max(sec_scores.items(), key=lambda kv: kv[1])[0]
        sample = items[0]
        summaries.append(
            {
                "dwg_id": dwg_id,
                "dwg_mark": sample["dwg_mark"],
                "family_mark": dwg_by_id[dwg_id].get("family_mark"),
                "dwg_section": sample["dwg_section"],
                "section_known": sample["section_known"],
                "dominant_ydb_section": list(dom_sec),
                "ydb_nos": [no for no, _ in sorted(no_scores.items(), key=lambda kv: (-kv[1], kv[0]))],
                "section_ok": None if not sample["section_known"] else section_equivalent(sample["dwg_section"], dom_sec, sec_tol),
                "dwg_mid": sample["dwg_mid"],
            }
        )
    unmatched_y = [b["id"] for b in ydb_beams if b["id"] not in matched_ydb_raw]
    unmatched_d = [b["id"] for b in dwg_beams if b["id"] not in by_dwg]
    return raw_matches, summaries, unmatched_y, unmatched_d


def draw_results(doc, matches: list[dict], summaries: list[dict], unmatched_ydb: list[dict]) -> None:
    for lname in (POINT_LAYER, LINK_LAYER, TEXT_LAYER, NO_LAYER):
        ensure_layer(doc, lname, LAYER_COLORS[lname])
        clear_layer(doc, lname)
    for item in summaries:
        x2, y2 = item["dwg_mid"]
        nt = doc.ModelSpace.AddText(f"No:{'/'.join(str(x) for x in item['ydb_nos'][:6])}", APoint(x2 + 60.0, y2 - 180.0, 0), 90.0)
        nt.Layer = NO_LAYER
        if item["section_ok"] is False:
            doc.ModelSpace.AddCircle(APoint(x2, y2, 0), 120.0).Layer = POINT_LAYER
            txt = doc.ModelSpace.AddText(
                f"{item['dwg_mark']} YDB {item['dominant_ydb_section'][0]}x{item['dominant_ydb_section'][1]} / DWG {item['dwg_section'][0]}x{item['dwg_section'][1]}",
                APoint(x2 + 120.0, y2 + 120.0, 0),
                120.0,
            )
            txt.Layer = TEXT_LAYER
    for item in unmatched_ydb:
        x, y = midpoint(item)
        doc.ModelSpace.AddCircle(APoint(x, y, 0), 100.0).Layer = POINT_LAYER
        txt = doc.ModelSpace.AddText(f"YDB梁未匹配 {item['no']} {round(item['section'][0])}x{round(item['section'][1])}", APoint(x + 80.0, y + 80.0, 0), 100.0)
        txt.Layer = TEXT_LAYER


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    out_json = out_path(cfg, "beam_section_check_result.json")
    tols = cfg.get("tolerances", {})
    overlap_tol = float(tols.get("beam_overlap_ratio", 0.70))
    sec_tol = float(tols.get("beam_section_tol_mm", 20.0))

    tx, ty = load_alignment(cfg)
    ydb_beams = [{**b, "start": (b["start"][0] + tx, b["start"][1] + ty), "end": (b["end"][0] + tx, b["end"][1] + ty)} for b in load_ydb_beams(cfg)]
    dwg_beams = load_dwg_beams(cfg)
    matches, summaries, unmatched_y_ids, unmatched_d_ids = match_and_summarize(ydb_beams, dwg_beams, overlap_tol, sec_tol)
    ydb_by_id = {b["id"]: b for b in ydb_beams}
    mismatch_count = sum(1 for s in summaries if s["section_ok"] is False)

    payload = {
        "ydb_path": str(cfg.get("ydb_path")),
        "translation": [round(tx, 6), round(ty, 6)],
        "ydb_beam_count": len(ydb_beams),
        "dwg_beam_count": len(dwg_beams),
        "matched_count": len(matches),
        "matched_dwg_count": len(summaries),
        "section_mismatch_count": mismatch_count,
        "unmatched_ydb_ids": unmatched_y_ids,
        "unmatched_dwg_ids": unmatched_d_ids,
        "matches": matches,
        "dwg_summaries": summaries,
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    draw_results(doc, matches, summaries, [ydb_by_id[i] for i in unmatched_y_ids])

    print("matched_dwg_count:", len(summaries))
    print("section_mismatch_count:", mismatch_count)
    print("unmatched_ydb_count:", len(unmatched_y_ids))
    print("json:", out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
