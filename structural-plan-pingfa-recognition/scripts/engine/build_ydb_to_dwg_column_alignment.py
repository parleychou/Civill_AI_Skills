from __future__ import annotations

import io
import json
import math
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

from pyautocad import APoint, Autocad

from pingfa_config import activate_main_doc, clear_layer, ensure_layer, load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

ALIGN_POINT_LAYER = "ydb_align_point_auto"
ALIGN_LINK_LAYER = "ydb_align_link_auto"
ALIGN_TEXT_LAYER = "ydb_align_text_auto"
SIZE_TOL = 250.0
MATCH_TOL = 500.0
FALLBACK_MATCH_TOL = 2600.0
LAYER_COLORS = {ALIGN_POINT_LAYER: 1, ALIGN_LINK_LAYER: 3, ALIGN_TEXT_LAYER: 2}


def resolve_stdflr_id(cur, cfg: dict) -> tuple[int, int]:
    explicit_id = cfg.get("ydb_stdflr_id")
    if explicit_id is not None:
        cur.execute("SELECT ID, No_ FROM tblStdFlr WHERE ID = ?", (int(explicit_id),))
        row = cur.fetchone()
        if row:
            return int(row[0]), int(row[1])
    floor_no = int(cfg.get("ydb_floor_no", 1))
    cur.execute("SELECT ID, No_ FROM tblStdFlr WHERE No_ = ?", (floor_no,))
    row = cur.fetchone()
    if row is None:
        cur.execute("SELECT ID, No_ FROM tblStdFlr ORDER BY No_")
        avail = cur.fetchall()
        raise RuntimeError(f"Standard floor No_={floor_no} not found in YDB. Available: {avail}")
    return int(row[0]), int(row[1])


def load_drawing_columns(cfg: dict) -> list[dict]:
    data = json.loads(out_path(cfg, "column_index_for_beams.json").read_text(encoding="utf-8"))
    cols = []
    for item in data.get("columns", []):
        support = item.get("beam_support_point", {})
        point = support.get("point") or item["center"]
        cols.append(
            {
                "id": item["id"],
                "grid": item.get("grid"),
                "center": tuple(item["center"]),
                "support_point": tuple(point),
                "match_points": [tuple(point), tuple(item["center"])],
                "size": tuple(item["size"]),
                "bbox": tuple(item["bbox"]),
            }
        )
    return cols


def load_ydb_floor_columns(cfg: dict) -> tuple[int, int, list[dict]]:
    ydb_path = Path(str(cfg.get("ydb_path") or ""))
    if not ydb_path.is_file():
        raise FileNotFoundError(f"ydb_path not found: {ydb_path}")
    conn = sqlite3.connect(str(ydb_path))
    cur = conn.cursor()
    stdflr_id, floor_no = resolve_stdflr_id(cur, cfg)
    cur.execute(
        """
        SELECT c.ID, c.No_, c.StdFlrID, c.SectID, c.JtID, c.EccX, c.EccY, c.Rotation,
               j.X, j.Y, s.b, s.h
        FROM tblColSeg c
        LEFT JOIN tblJoint j ON c.JtID = j.ID
        LEFT JOIN tblColSect s ON c.SectID = s.ID
        WHERE c.StdFlrID = ?
        ORDER BY c.No_
        """,
        (stdflr_id,),
    )
    rows = cur.fetchall()
    conn.close()
    cols = []
    for r in rows:
        cols.append(
            {
                "id": r[0],
                "no": r[1],
                "stdflr_id": r[2],
                "sect_id": r[3],
                "jt_id": r[4],
                "ecc_x": r[5],
                "ecc_y": r[6],
                "rotation": r[7],
                "point": (float(r[8]), float(r[9])),
                "size": (float(r[10] or 0.0), float(r[11] or 0.0)),
            }
        )
    return stdflr_id, floor_no, cols


def size_compatible(ydb_size: tuple[float, float], dwg_size: tuple[float, float]) -> bool:
    ya, yb = sorted(ydb_size)
    da, db = sorted(dwg_size)
    return abs(ya - da) <= SIZE_TOL and abs(yb - db) <= SIZE_TOL


def candidate_translations(ydb_cols: list[dict], dwg_cols: list[dict]) -> list[tuple[float, float]]:
    buckets: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
    for yc in ydb_cols:
        for dc in dwg_cols:
            if not size_compatible(yc["size"], dc["size"]):
                continue
            tx = dc["support_point"][0] - yc["point"][0]
            ty = dc["support_point"][1] - yc["point"][1]
            buckets[(round(tx / 50.0), round(ty / 50.0))].append((tx, ty))
    ranked = sorted(buckets.items(), key=lambda kv: len(kv[1]), reverse=True)
    return [(sum(v[0] for v in vals) / len(vals), sum(v[1] for v in vals) / len(vals)) for _, vals in ranked[:20]]


def match_with_translation(ydb_cols: list[dict], dwg_cols: list[dict], tx: float, ty: float) -> dict:
    used: set[str] = set()
    matches = []
    unmatched = []
    for yc in ydb_cols:
        px, py = yc["point"][0] + tx, yc["point"][1] + ty
        best = None
        for dc in dwg_cols:
            if dc["id"] in used or not size_compatible(yc["size"], dc["size"]):
                continue
            best_pt = min(dc["match_points"], key=lambda mp: math.hypot(px - mp[0], py - mp[1]))
            d = math.hypot(px - best_pt[0], py - best_pt[1])
            if d <= MATCH_TOL and (best is None or d < best[0]):
                best = (d, dc, best_pt)
        if best is None:
            unmatched.append(yc["id"])
            continue
        dist, dc, mp = best
        used.add(dc["id"])
        matches.append(
            {
                "ydb_id": yc["id"],
                "ydb_no": yc["no"],
                "dwg_id": dc["id"],
                "dwg_grid": dc.get("grid"),
                "distance": round(dist, 3),
                "ydb_point": [round(yc["point"][0], 3), round(yc["point"][1], 3)],
                "transformed_point": [round(px, 3), round(py, 3)],
                "dwg_support_point": [round(dc["support_point"][0], 3), round(dc["support_point"][1], 3)],
                "dwg_match_point": [round(mp[0], 3), round(mp[1], 3)],
                "ydb_size": list(yc["size"]),
                "dwg_size": list(dc["size"]),
            }
        )
    if unmatched:
        unmatched_dwg = [dc for dc in dwg_cols if dc["id"] not in used]
        for ydb_id in list(unmatched):
            yc = next(it for it in ydb_cols if it["id"] == ydb_id)
            px, py = yc["point"][0] + tx, yc["point"][1] + ty
            best = None
            for dc in unmatched_dwg:
                for mp in dc["match_points"]:
                    d = math.hypot(px - mp[0], py - mp[1])
                    if d <= FALLBACK_MATCH_TOL and (best is None or d < best[0]):
                        best = (d, dc, mp)
            if best is None:
                continue
            dist, dc, mp = best
            used.add(dc["id"])
            unmatched_dwg = [it for it in unmatched_dwg if it["id"] != dc["id"]]
            matches.append(
                {
                    "ydb_id": yc["id"],
                    "ydb_no": yc["no"],
                    "dwg_id": dc["id"],
                    "dwg_grid": dc.get("grid"),
                    "distance": round(dist, 3),
                    "ydb_point": [round(yc["point"][0], 3), round(yc["point"][1], 3)],
                    "transformed_point": [round(px, 3), round(py, 3)],
                    "dwg_support_point": [round(dc["support_point"][0], 3), round(dc["support_point"][1], 3)],
                    "dwg_match_point": [round(mp[0], 3), round(mp[1], 3)],
                    "ydb_size": list(yc["size"]),
                    "dwg_size": list(dc["size"]),
                    "fallback_match": True,
                }
            )
            unmatched.remove(ydb_id)
    return {"translation": [tx, ty], "matches": matches, "matched_count": len(matches), "unmatched_ydb_ids": unmatched}


def choose_best_alignment(ydb_cols: list[dict], dwg_cols: list[dict]) -> dict:
    candidates = candidate_translations(ydb_cols, dwg_cols)
    if not candidates:
        raise RuntimeError("No size-compatible column translation candidates found between YDB and DWG.")
    best = None
    for tx, ty in candidates:
        res = match_with_translation(ydb_cols, dwg_cols, tx, ty)
        if best is None:
            best = res
        elif res["matched_count"] > best["matched_count"]:
            best = res
        elif res["matched_count"] == best["matched_count"]:
            avg = sum(x["distance"] for x in res["matches"]) / max(1, res["matched_count"])
            bavg = sum(x["distance"] for x in best["matches"]) / max(1, best["matched_count"])
            if avg < bavg:
                best = res
    return best


def draw_alignment(doc, matches: list[dict]) -> None:
    for lname in (ALIGN_POINT_LAYER, ALIGN_LINK_LAYER, ALIGN_TEXT_LAYER):
        ensure_layer(doc, lname, LAYER_COLORS[lname])
        clear_layer(doc, lname)
    for item in matches:
        x1, y1 = item["transformed_point"]
        x2, y2 = item.get("dwg_match_point", item["dwg_support_point"])
        doc.ModelSpace.AddCircle(APoint(x1, y1, 0), 120.0).Layer = ALIGN_POINT_LAYER
        doc.ModelSpace.AddLine(APoint(x1, y1, 0), APoint(x2, y2, 0)).Layer = ALIGN_LINK_LAYER
        txt = doc.ModelSpace.AddText(f"{item['ydb_no']}->{item['dwg_id']}", APoint(x1 + 80.0, y1 + 80.0, 0), 120.0)
        txt.Layer = ALIGN_TEXT_LAYER


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    out_json = out_path(cfg, "ydb_to_dwg_alignment_result.json")
    stdflr_id, floor_no, ydb_cols = load_ydb_floor_columns(cfg)
    dwg_cols = load_drawing_columns(cfg)
    result = choose_best_alignment(ydb_cols, dwg_cols)
    tx, ty = result["translation"]
    avg_dist = sum(x["distance"] for x in result["matches"]) / max(1, result["matched_count"])

    payload = {
        "ydb_path": str(cfg.get("ydb_path")),
        "floor_no": floor_no,
        "stdflr_id": stdflr_id,
        "ydb_column_count": len(ydb_cols),
        "dwg_column_count": len(dwg_cols),
        "translation": [round(tx, 6), round(ty, 6)],
        "matched_count": result["matched_count"],
        "average_distance": round(avg_dist, 3),
        "matches": result["matches"],
        "unmatched_ydb_ids": result["unmatched_ydb_ids"],
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    draw_alignment(doc, result["matches"])

    print("floor_no:", floor_no)
    print("stdflr_id:", stdflr_id)
    print("matched_count:", f"{result['matched_count']}/{len(ydb_cols)}")
    print("average_distance:", round(avg_dist, 3))
    print("json:", out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
