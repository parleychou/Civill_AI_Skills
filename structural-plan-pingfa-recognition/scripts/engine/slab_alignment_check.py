from __future__ import annotations

import io
import json
import sqlite3
import sys
from pathlib import Path

from pyautocad import APoint, Autocad
from shapely.geometry import Point, Polygon

from build_ydb_to_dwg_column_alignment import resolve_stdflr_id
from pingfa_config import activate_main_doc, clear_layer, ensure_layer, load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

POINT_LAYER = "slab_align_point_auto"
LINK_LAYER = "slab_align_link_auto"
TEXT_LAYER = "slab_align_text_auto"
NO_LAYER = "slab_check_no_auto"
MISMATCH_LAYER = "slab_check_text_auto"
LAYER_COLORS = {POINT_LAYER: 1, LINK_LAYER: 3, TEXT_LAYER: 2, NO_LAYER: 4, MISMATCH_LAYER: 1}


def parse_csv_floats(raw: str | None) -> list[float]:
    if not raw:
        return []
    out = []
    for tok in raw.split(","):
        try:
            out.append(float(tok.strip()))
        except Exception:
            continue
    return out


def load_ydb_slabs(cfg: dict, tx: float, ty: float) -> tuple[int, int, list[dict]]:
    conn = sqlite3.connect(str(Path(str(cfg.get("ydb_path")))))
    cur = conn.cursor()
    stdflr_id, floor_no = resolve_stdflr_id(cur, cfg)
    cur.execute(
        "SELECT ID, No_, Thickness, xc, yc, VertexX, VertexY, RoomIsHole FROM tblSlab WHERE StdFlrID=? ORDER BY No_",
        (stdflr_id,),
    )
    rows = cur.fetchall()
    conn.close()
    slabs = []
    for sid, no_, thk, xc, yc, vx_raw, vy_raw, is_hole in rows:
        pts = [(x + tx, y + ty) for x, y in zip(parse_csv_floats(vx_raw), parse_csv_floats(vy_raw))]
        poly = Polygon(pts) if len(pts) >= 3 else None
        if poly is not None and not poly.is_valid:
            poly = poly.buffer(0)
        slabs.append(
            {
                "id": int(sid),
                "no": int(no_),
                "thickness": None if thk is None else int(thk),
                "center": (float(xc) + tx, float(yc) + ty),
                "polygon": poly,
                "room_is_hole": int(is_hole or 0),
            }
        )
    return stdflr_id, floor_no, slabs


def load_dwg_slabs(cfg: dict) -> list[dict]:
    data = json.loads(out_path(cfg, "slab_recognition_result.json").read_text(encoding="utf-8"))
    slabs = []
    for item in data.get("slabs", []):
        poly = Polygon(item["polygon"])
        if not poly.is_valid:
            poly = poly.buffer(0)
        slabs.append(
            {
                "id": item["id"],
                "slab_id": item["slab_id"],
                "label": item["label"],
                "slab_mark": item.get("slab_mark"),
                "thickness_mm": item.get("thickness_mm"),
                "representative_point": tuple(item["representative_point"]),
                "polygon": poly,
                "area": float(item.get("area") or 0.0),
            }
        )
    return slabs


def match_slabs(ydb_slabs: list[dict], dwg_slabs: list[dict]):
    matches = []
    unmatched_ydb = []
    matched_dwg: set[str] = set()
    ydb_by_id: dict[int, dict] = {}
    for ydb in ydb_slabs:
        if ydb["room_is_hole"]:
            continue
        ydb_by_id[ydb["id"]] = ydb
        cpt = Point(ydb["center"])
        inside = []
        for dwg in dwg_slabs:
            poly = dwg["polygon"]
            if poly.contains(cpt) or poly.touches(cpt):
                score = 0.0
                if ydb["polygon"] is not None:
                    try:
                        score = ydb["polygon"].intersection(poly).area / max(ydb["polygon"].area, 1.0)
                    except Exception:
                        pass
                inside.append((score, abs(poly.area - (ydb["polygon"].area if ydb["polygon"] is not None else poly.area)), dwg))
        if inside:
            inside.sort(key=lambda x: (-x[0], x[1], x[2]["slab_id"]))
            dwg = inside[0][2]
            matched_dwg.add(dwg["id"])
            matches.append(
                {
                    "ydb_id": ydb["id"],
                    "ydb_no": ydb["no"],
                    "dwg_id": dwg["id"],
                    "dwg_slab_id": dwg["slab_id"],
                    "dwg_slab_mark": dwg.get("slab_mark"),
                    "ydb_center": [round(ydb["center"][0], 3), round(ydb["center"][1], 3)],
                    "dwg_rep": [round(dwg["representative_point"][0], 3), round(dwg["representative_point"][1], 3)],
                    "ydb_thickness": ydb["thickness"],
                    "dwg_thickness": dwg.get("thickness_mm"),
                    "center_inside": True,
                    "overlap_ratio": round(inside[0][0], 4),
                }
            )
            continue
        best = None
        for dwg in dwg_slabs:
            dist = dwg["polygon"].distance(cpt)
            if dist <= 1200.0 and (best is None or dist < best[0]):
                best = (dist, dwg)
        if best is not None:
            dwg = best[1]
            matched_dwg.add(dwg["id"])
            matches.append(
                {
                    "ydb_id": ydb["id"],
                    "ydb_no": ydb["no"],
                    "dwg_id": dwg["id"],
                    "dwg_slab_id": dwg["slab_id"],
                    "dwg_slab_mark": dwg.get("slab_mark"),
                    "ydb_center": [round(ydb["center"][0], 3), round(ydb["center"][1], 3)],
                    "dwg_rep": [round(dwg["representative_point"][0], 3), round(dwg["representative_point"][1], 3)],
                    "ydb_thickness": ydb["thickness"],
                    "dwg_thickness": dwg.get("thickness_mm"),
                    "center_inside": False,
                    "center_distance": round(best[0], 3),
                }
            )
        else:
            unmatched_ydb.append(ydb["id"])

    # Second pass: 1 YDB slab -> multiple finer DWG slabs
    unmatched_dwg = [it["id"] for it in dwg_slabs if it["id"] not in matched_dwg]
    dwg_by_id = {it["id"]: it for it in dwg_slabs}
    for dwg_id in list(unmatched_dwg):
        dwg = dwg_by_id[dwg_id]
        poly, rpt = dwg["polygon"], Point(dwg["representative_point"])
        best = None
        for ydb in ydb_by_id.values():
            if ydb["polygon"] is None:
                continue
            try:
                inter = ydb["polygon"].intersection(poly).area
            except Exception:
                inter = 0.0
            dwg_ratio = inter / max(poly.area, 1.0)
            contains_rep = ydb["polygon"].contains(rpt) or ydb["polygon"].touches(rpt)
            cdist = ydb["polygon"].distance(rpt)
            if not contains_rep and dwg_ratio < 0.45 and cdist > 300.0:
                continue
            sc = (1000.0 if contains_rep else 0.0) + dwg_ratio * 100.0 - cdist * 0.01
            if best is None or sc > best[0]:
                best = (sc, ydb, dwg_ratio, contains_rep)
        if best is None:
            continue
        _, ydb, dwg_ratio, contains_rep = best
        matches.append(
            {
                "ydb_id": ydb["id"],
                "ydb_no": ydb["no"],
                "dwg_id": dwg["id"],
                "dwg_slab_id": dwg["slab_id"],
                "dwg_slab_mark": dwg.get("slab_mark"),
                "ydb_center": [round(ydb["center"][0], 3), round(ydb["center"][1], 3)],
                "dwg_rep": [round(dwg["representative_point"][0], 3), round(dwg["representative_point"][1], 3)],
                "ydb_thickness": ydb["thickness"],
                "dwg_thickness": dwg.get("thickness_mm"),
                "center_inside": contains_rep,
                "dwg_overlap_ratio": round(dwg_ratio, 4),
                "dwg_fallback_from_ydb_polygon": True,
            }
        )
        matched_dwg.add(dwg["id"])
        unmatched_dwg.remove(dwg_id)
    return matches, unmatched_ydb, unmatched_dwg


def summarize_by_dwg(matches: list[dict], dwg_slabs: list[dict]) -> list[dict]:
    by_dwg: dict[str, list[dict]] = {}
    for it in matches:
        by_dwg.setdefault(it["dwg_id"], []).append(it)
    dwg_by_id = {x["id"]: x for x in dwg_slabs}
    summaries = []
    for dwg_id, items in by_dwg.items():
        items.sort(key=lambda x: x["ydb_no"])
        dwg = dwg_by_id[dwg_id]
        thk = dwg.get("thickness_mm")
        try:
            dwg_thk_int = int(thk) if thk is not None else None
        except Exception:
            dwg_thk_int = None
        ydb_thks = sorted({x["ydb_thickness"] for x in items if x.get("ydb_thickness") not in (None, 0, 9999)})
        thk_ok = (dwg_thk_int in ydb_thks) if (dwg_thk_int is not None and ydb_thks) else None
        summaries.append(
            {
                "dwg_id": dwg_id,
                "dwg_slab_id": dwg["slab_id"],
                "dwg_slab_mark": dwg.get("slab_mark"),
                "dwg_thickness": thk,
                "ydb_nos": [x["ydb_no"] for x in items],
                "ydb_thicknesses": ydb_thks,
                "thickness_ok": thk_ok,
                "dwg_rep": [round(dwg["representative_point"][0], 3), round(dwg["representative_point"][1], 3)],
            }
        )
    summaries.sort(key=lambda x: x["dwg_slab_id"])
    return summaries


def draw_results(doc, matches: list[dict], unmatched_ydb: list[dict], summaries: list[dict]) -> None:
    for lname in (POINT_LAYER, LINK_LAYER, TEXT_LAYER, NO_LAYER, MISMATCH_LAYER):
        ensure_layer(doc, lname, LAYER_COLORS[lname])
        clear_layer(doc, lname)
    for item in summaries:
        x, y = item["dwg_rep"]
        doc.ModelSpace.AddText(f"No:{'/'.join(str(v) for v in item['ydb_nos'][:10])}", APoint(x + 60.0, y - 120.0, 0), 60.0).Layer = NO_LAYER
        if item["thickness_ok"] is False:
            doc.ModelSpace.AddText(
                f"{item['dwg_slab_id']} YDB厚:{'/'.join(str(v) for v in item['ydb_thicknesses'])} DWG厚:{item['dwg_thickness']}",
                APoint(x + 60.0, y + 120.0, 0),
                60.0,
            ).Layer = MISMATCH_LAYER
    for item in matches:
        x1, y1 = item["ydb_center"]
        x2, y2 = item["dwg_rep"]
        doc.ModelSpace.AddCircle(APoint(x1, y1, 0), 60.0).Layer = POINT_LAYER
        doc.ModelSpace.AddLine(APoint(x1, y1, 0), APoint(x2, y2, 0)).Layer = LINK_LAYER
    for item in unmatched_ydb:
        x, y = item["center"]
        doc.ModelSpace.AddCircle(APoint(x, y, 0), 80.0).Layer = POINT_LAYER
        doc.ModelSpace.AddText(f"YDB板未匹配 No:{item['no']}", APoint(x + 80.0, y + 80.0, 0), 60.0).Layer = TEXT_LAYER


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    out_json = out_path(cfg, "slab_alignment_check_result.json")
    align = json.loads(out_path(cfg, "ydb_to_dwg_alignment_result.json").read_text(encoding="utf-8"))
    tx, ty = float(align["translation"][0]), float(align["translation"][1])

    stdflr_id, floor_no, ydb_slabs = load_ydb_slabs(cfg, tx, ty)
    dwg_slabs = load_dwg_slabs(cfg)
    matches, unmatched_y_ids, unmatched_d_ids = match_slabs(ydb_slabs, dwg_slabs)
    ydb_by_id = {x["id"]: x for x in ydb_slabs}
    summaries = summarize_by_dwg(matches, dwg_slabs)
    mismatch_count = sum(1 for x in summaries if x["thickness_ok"] is False)

    payload = {
        "ydb_path": str(cfg.get("ydb_path")),
        "translation": [round(tx, 6), round(ty, 6)],
        "floor_no": floor_no,
        "stdflr_id": stdflr_id,
        "ydb_slab_count": len(ydb_slabs),
        "dwg_slab_count": len(dwg_slabs),
        "matched_count": len(matches),
        "matched_dwg_count": len(summaries),
        "thickness_mismatch_count": mismatch_count,
        "unmatched_ydb_ids": unmatched_y_ids,
        "unmatched_dwg_ids": unmatched_d_ids,
        "matches": matches,
        "dwg_summaries": summaries,
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    draw_results(doc, matches, [ydb_by_id[i] for i in unmatched_y_ids], summaries)

    print("matched_dwg_count:", len(summaries))
    print("thickness_mismatch_count:", mismatch_count)
    print("json:", out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
