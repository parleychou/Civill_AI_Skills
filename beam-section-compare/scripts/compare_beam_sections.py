"""Compare beam plan sections between a drawing and a reference (YJK floor or another drawing).

Usage:
    python compare_beam_sections.py --config config.json

Outputs: comparison.json, comparison.md, comparison.csv in report.output_dir.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib_match import (  # noqa: E402
    STATUS_ORDER, aggregate_by_target, align_by_columns, compare, family_matrix,
    section_matrix,
)
from load_sources import load_side  # noqa: E402

DEFAULTS = {
    "matching": {"angle_tol": 2.5, "perp_tol": 700.0, "overlap_min": 0.7},
    "compare": {"tolerance_mm": 20.0},
    "report": {"output_dir": "compare_out", "title": "Beam Section Comparison"},
}


def sec(v):
    return f"{v[0]:.0f}x{v[1]:.0f}" if v else "-"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "compare_beam_sections.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    for k, v in DEFAULTS.items():
        cfg.setdefault(k, v)
        if isinstance(v, dict):
            for kk, vv in v.items():
                cfg[k].setdefault(kk, vv)

    out_dir = Path(cfg["report"]["output_dir"])
    if not out_dir.is_absolute():
        out_dir = cfg_path.parent / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    # Resolve relative input paths against the config file, not the CWD
    for side in ("drawing", "reference"):
        spec = cfg[side]
        for key in ("segments", "members", "beams", "columns", "path"):
            if key in spec and spec[key]:
                p = Path(spec[key])
                spec[key] = str(p if p.is_absolute() else cfg_path.parent / p)

    drawing = load_side(cfg["drawing"])
    reference = load_side(cfg["reference"])
    if not drawing["beams"]:
        raise SystemExit("Drawing side contains no beam segments")
    if not reference["beams"]:
        raise SystemExit("Reference side contains no beam segments")

    tx, ty, align = align_by_columns(reference["columns"], drawing["columns"])
    rows = compare(reference, drawing, (tx, ty), cfg["matching"],
                   cfg["compare"]["tolerance_mm"])
    per_drawing = aggregate_by_target(rows, drawing, cfg["compare"]["tolerance_mm"])
    matrix = section_matrix(rows)
    families = family_matrix(per_drawing, rows)

    ref_status = Counter(r["status"] for r in rows)
    dwg_status = Counter(r["status"] for r in per_drawing)
    unknown_dwg = [r for r in per_drawing if not r["target_section"]]

    result = {
        "title": cfg["report"]["title"],
        "drawing": {"name": drawing["name"], "beam_count": len(drawing["beams"]),
                    "column_count": len(drawing["columns"])},
        "reference": {"name": reference["name"], "beam_count": len(reference["beams"]),
                      "column_count": len(reference["columns"])},
        "translation": [round(tx, 2), round(ty, 2)],
        "alignment": align,
        "tolerance_mm": cfg["compare"]["tolerance_mm"],
        "matching": cfg["matching"],
        "status_reference": dict(ref_status),
        "status_drawing": dict(dwg_status),
        "section_conflicts": matrix,
        "families": families,
        "rows": rows,
        "per_drawing": per_drawing,
    }
    (out_dir / "comparison.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- csv ----------------------------------------------------------
    with (out_dir / "comparison.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["RefMark", "RefSection", "DrawingMark", "DrawingSection", "Source",
                    "WidthDelta_mm", "DepthDelta_mm", "Status", "Coverage", "PosX", "PosY"])
        for r in rows:
            m = r["match"] or {}
            d = m.get("delta", ["", ""])
            w.writerow([r["ref_mark"] or r["ref_id"], sec(r["ref_section"]),
                        m.get("target_mark", ""), sec(m.get("target_section")),
                        m.get("target_source", ""), d[0], d[1], r["status"],
                        m.get("overlap", ""), r["ref_start"][0], r["ref_start"][1]])

    # ---- markdown -----------------------------------------------------
    md = [f"# {cfg['report']['title']}", "",
          "## 1. Basis", "",
          "| Item | Value |", "|---|---|",
          f"| Drawing | {drawing['name']} ({len(drawing['beams'])} beams / {len(drawing['columns'])} columns) |",
          f"| Reference | {reference['name']} ({len(reference['beams'])} beams / {len(reference['columns'])} columns) |",
          f"| Alignment | Same-section column centers, dx={tx:.1f}, dy={ty:.1f} mm |",
          f"| Column residual | median {align['median_mm']} mm, max {align['max_mm']} mm ({align['matched_columns']}/{align['column_count']} matched) |",
          f"| Tolerances | section ±{cfg['compare']['tolerance_mm']:.0f} mm; perp <= {cfg['matching']['perp_tol']:.0f} mm; overlap >= {cfg['matching']['overlap_min']:.0%} |",
          ""]

    md += ["## 2. Summary", "",
           "| Status | Reference Beams | Drawing Beams |", "|---|---|---|"]
    for st in STATUS_ORDER:
        md.append(f"| {st} | {ref_status.get(st, 0)} | {dwg_status.get(st, 0)} |")
    md += [f"| Total | {len(rows)} | {len(per_drawing)} |", ""]

    md += ["## 3. Section Discrepancies (by Reference Beam)", "",
           "| Ref Mark | Ref Section | Drawing Mark | Drawing Section | Source | dW | dH | Status | Position |",
           "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["status"] not in ("FAIL", "REVIEW"):
            continue
        m = r["match"] or {}
        d = m.get("delta", ["", ""])
        md.append(f"| {r['ref_mark'] or r['ref_id']} | {sec(r['ref_section'])} | "
                  f"{m.get('target_mark', '-') or '-'} | {sec(m.get('target_section'))} | "
                  f"{m.get('target_source', '') or '-'} | {d[0]} | {d[1]} | {r['status']} | "
                  f"({r['ref_start'][0]:,.0f},{r['ref_start'][1]:,.0f}) |")
    md.append("")

    md += ["## 4. Discrepancy Breakdown", "", "| Drawing Section | Reference Section | Source | Count |", "|---|---|---|---|"]
    for item in matrix:
        md.append(f"| {sec(item['ref_section'])} | {sec(item['target_section'])} | "
                  f"{item['target_source']} | {item['count']} |")
    md.append("")

    md += ["## 5. Beam Family Section Matrix", "", "| Beam Family | Drawing Sections | Reference Sections |", "|---|---|---|"]
    for f in families:
        dwg = ", ".join(f"{sec(i['section'])}x{i['count']}" for i in f["target"]) or "-"
        ref = ", ".join(f"{sec(i['section'])}x{i['count']}" for i in f["reference"]) or "-"
        md.append(f"| {f['family']} | {dwg} | {ref} |")
    md.append("")

    if unknown_dwg:
        md += ["## 6. Drawing Beams Missing Section", "", "| Drawing Mark | Matched Ref Beams | Position |", "|---|---|---|"]
        for r in unknown_dwg:
            md.append(f"| {r['mark'] or r['target_id']} | {len(r['ref_ids'])} | "
                      f"({r['start'][0]:,.0f},{r['start'][1]:,.0f}) |")
        md.append("")

    md += ["## 7. Recommendations", "",
           "1. Resolve `FAIL` beams with nonzero width delta first (often beam width pairing or mis-assigned labels).",
           "2. Where depth deltas cluster in one beam family, check if local beam drops (`(-0.150)` elevation notes) explain them.",
           "3. `CONFLICT` indicates multiple differing reference sections on one drawing beam (typically end/cantilever spans).",
           "4. `REVIEW` indicates missing drawing section labels; confirm with engineer rather than treating as `PASS`.",
           ""]

    (out_dir / "comparison.md").write_text("\n".join(md), encoding="utf-8")

    print(f"drawing  : {drawing['name']}  beams={len(drawing['beams'])}")
    print(f"reference: {reference['name']}  beams={len(reference['beams'])}")
    print(f"translation: ({tx:.1f}, {ty:.1f})  columns {align['matched_columns']}/{align['column_count']}"
          f"  median {align['median_mm']} mm  max {align['max_mm']} mm")
    print("status reference:", dict(ref_status))
    print("status drawing  :", dict(dwg_status))
    print("diffs by type   :", [(sec(i['ref_section']), sec(i['target_section']), i['count'])
                                for i in matrix])
    print("wrote:", out_dir / "comparison.json", ", comparison.md, comparison.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
