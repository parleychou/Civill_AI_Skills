"""Optional step 7: audit drawing beam sections against a YJK standard floor.

Usage:
    python audit_sections.py --config config.json \
        --beams-dump yjk_beams.txt --columns-dump yjk_columns.txt

The dumps come from assets/gama_dump_floor.cs (GAMA host card, Print output pasted
into text files). Nothing here reads a .ydb: the reference values are what the
open YJK model reports through GAMA.

Writes 06_section_audit.json and 06_section_audit.md.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib_config import dump_json, load_config, out_path  # noqa: E402


def load_dump(path: Path, tag: str):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split("|")
        if len(parts) < 2 or parts[0] != tag:
            continue
        rows.append([float(v) for v in parts[2:]])
    return rows


def seg_vec(x1, y1, x2, y2):
    L = math.hypot(x2 - x1, y2 - y1) or 1e-9
    return (x2 - x1) / L, (y2 - y1) / L, L


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    ap.add_argument("--beams-dump", default="")
    ap.add_argument("--columns-dump", default="")
    ap.add_argument("--tolerance", type=float, default=None)
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "audit_sections.py"}, indent=2))
        return 0
    if not args.config or not args.beams_dump or not args.columns_dump:
        ap.error("--config, --beams-dump, and --columns-dump are required")
    cfg = load_config(args.config)

    tol_sec = args.tolerance if args.tolerance is not None else 20.0
    members = json.loads(out_path(cfg, "03_members.json").read_text(encoding="utf-8"))
    beam_data = json.loads(out_path(cfg, "04_beam_segments.json").read_text(encoding="utf-8"))

    yjk_raw = load_dump(Path(args.beams_dump), "B")
    yjk_cols_raw = load_dump(Path(args.columns_dump), "C")
    yjk = []
    for i, r in enumerate(yjk_raw):
        x1, y1, x2, y2, b, h = r
        ux, uy, L = seg_vec(x1, y1, x2, y2)
        yjk.append({"i": i, "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "b": b, "h": h, "ux": ux, "uy": uy, "L": L,
                    "angle": math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180.0})

    # ---- translation from column centres ------------------------------
    dwg_cols = [(c["center"][0], c["center"][1], c["b"], c["h"]) for c in members["columns"]]
    yjk_cols = [(r[0], r[1], r[2], r[3]) for r in yjk_cols_raw]
    cand = []
    for yc in yjk_cols:
        for dc in dwg_cols:
            if abs(yc[2] - dc[2]) <= 25 and abs(yc[3] - dc[3]) <= 25:
                cand.append((dc[0] - yc[0], dc[1] - yc[1]))
    best = None
    for tx, ty in cand:
        hits = sum(1 for yc in yjk_cols
                   if any(math.hypot(yc[0] + tx - dc[0], yc[1] + ty - dc[1]) < 120
                          for dc in dwg_cols))
        if best is None or hits > best[0]:
            best = (hits, tx, ty)
    if best is None:
        raise SystemExit("no column pair shares a section; check the two inputs")
    _, tx, ty = best
    res = []
    for yc in yjk_cols:
        d = min(math.hypot(yc[0] + tx - dc[0], yc[1] + ty - dc[1]) for dc in dwg_cols)
        res.append(d)
    res.sort()

    draw = []
    for s in beam_data["segments"]:
        ux, uy, L = seg_vec(*s["start"], *s["end"])
        draw.append({**s, "ux": ux, "uy": uy, "L": L})

    perp_tol = cfg["tolerances"].get("match_perp", 700.0)
    rows = []
    for b in yjk:
        px, py = b["x1"] + tx, b["y1"] + ty
        qx, qy = b["x2"] + tx, b["y2"] + ty
        mx, my = (px + qx) / 2.0, (py + qy) / 2.0
        cands = []
        for s in draw:
            da = abs(b["angle"] - s["angle_deg"])
            if min(da, 180 - da) > 2.5:
                continue
            perp = abs(-(mx - s["start"][0]) * s["uy"] + (my - s["start"][1]) * s["ux"])
            if perp > perp_tol:
                continue
            t1 = (s["start"][0] - px) * b["ux"] + (s["start"][1] - py) * b["uy"]
            t2 = (s["end"][0] - px) * b["ux"] + (s["end"][1] - py) * b["uy"]
            ov = max(0.0, min(b["L"], max(t1, t2)) - max(0.0, min(t1, t2)))
            if ov <= 1.0:
                continue
            cands.append({"s": s, "perp": perp, "ov": ov})
        cands.sort(key=lambda c: -c["ov"])
        match = None
        if cands:
            cover = min(sum(c["ov"] for c in cands), b["L"]) / b["L"]
            main = cands[0]
            if cover >= 0.70:
                s = main["s"]
                dxm, dym = mx - s["start"][0], my - s["start"][1]
                t_mid = dxm * s["ux"] + dym * s["uy"]
                local, bestd = None, 1e9
                for c in s.get("orig_candidates", []):
                    gap = abs(c["t"] - t_mid)
                    if gap <= b["L"] / 2.0 + 400.0 and gap < bestd:
                        bestd, local = gap, c["section"]
                dsec = local or s.get("section")
                match = {"dwg_id": s["id"], "mark": s.get("mark", ""),
                         "dwg_section": dsec, "source": "in_situ" if local else s.get("section_source", ""),
                         "overlap": round(cover, 2), "perp_mm": round(main["perp"], 1)}
                if not dsec:
                    status = "REVIEW"
                else:
                    db, dh = dsec[0] - b["b"], dsec[1] - b["h"]
                    match["delta"] = [round(db, 1), round(dh, 1)]
                    status = "PASS" if abs(db) <= tol_sec and abs(dh) <= tol_sec else "FAIL"
            else:
                status = "UNMATCHED"
        else:
            status = "UNMATCHED"
        rows.append({"yjk_index": b["i"], "yjk_section": [b["b"], b["h"]],
                     "start": [round(px, 1), round(py, 1)], "end": [round(qx, 1), round(qy, 1)],
                     "status": status, "match": match})

    summary = {
        "reference": "YJK standard floor via GAMA host dump",
        "translation": [round(tx, 2), round(ty, 2)],
        "column_residual_mm": {
            "count": len(res),
            "mean": round(sum(res) / len(res), 1) if res else None,
            "median": round(res[len(res) // 2], 1) if res else None,
            "max": round(res[-1], 1) if res else None,
        },
        "yjk_status": dict(Counter(r["status"] for r in rows)),
        "rows": rows,
    }
    dump_json(out_path(cfg, "06_section_audit.json"), summary)

    md = ["# Beam section audit", "",
          f"- translation: {summary['translation']}",
          f"- column residual: {summary['column_residual_mm']}",
          f"- status: {summary['yjk_status']}", "",
          "| YJK idx | model | drawing | source | delta | status |",
          "|---|---|---|---|---|---|"]
    for r in rows:
        if r["status"] == "PASS":
            continue
        m = r["match"] or {}
        sec = m.get("dwg_section")
        md.append(f"| {r['yjk_index']} | {r['yjk_section'][0]:.0f}x{r['yjk_section'][1]:.0f} | "
                  f"{(f'{sec[0]:.0f}x{sec[1]:.0f}' if sec else '—')} | {m.get('source', '')} | "
                  f"{m.get('delta', '')} | {r['status']} |")
    out_path(cfg, "06_section_audit.md").write_text("\n".join(md), encoding="utf-8")

    print("yjk beams:", len(rows), "status:", summary["yjk_status"])
    print("column residual:", summary["column_residual_mm"])
    print("wrote:", out_path(cfg, "06_section_audit.json"), "and 06_section_audit.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
