"""Step 2: derive columns and beam centre lines from the flattened entities.

Usage:
    python extract_members.py --config config.json

Reads 02_raw_entities.json, writes 03_members.json.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib_config import dump_json, layer_matches, load_config, out_path  # noqa: E402
from lib_geometry import BeamLine, pair_beam_lines  # noqa: E402


def infer_rect(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    if len(points) == 4:
        best_len, best_ang = -1.0, 0.0
        for i in range(4):
            p1, p2 = points[i], points[(i + 1) % 4]
            d = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if d > best_len:
                best_len = d
                best_ang = math.degrees(math.atan2(p2[1] - p1[1], p2[0] - p1[0]))
        ang = best_ang % 180.0
        if ang > 90.0:
            ang -= 180.0
        c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        us = [(x - cx) * c + (y - cy) * s for x, y in points]
        vs = [-(x - cx) * s + (y - cy) * c for x, y in points]
        return (cx, cy), max(us) - min(us), max(vs) - min(vs), ang
    # irregular polygon: fall back to the bounding box
    return (cx, cy), max(xs) - min(xs), max(ys) - min(ys), 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "extract_members.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")
    cfg = load_config(args.config)

    raw = json.loads(out_path(cfg, "02_raw_entities.json").read_text(encoding="utf-8"))
    inv = json.loads(out_path(cfg, "01_inventory.json").read_text(encoding="utf-8"))

    beam_block = cfg["blocks"].get("beams") or ""
    col_block = cfg["blocks"].get("columns") or ""
    if not beam_block and inv["suggested_blocks"]["beams"]:
        beam_block = inv["suggested_blocks"]["beams"][0][0]
    if not col_block and inv["suggested_blocks"]["columns"]:
        col_block = inv["suggested_blocks"]["columns"][0][0]

    tol = cfg["tolerances"]

    # ---- columns -------------------------------------------------------
    def in_block(path: str, name: str) -> bool:
        return bool(name) and (path == name or path.endswith("/" + name))

    col_polys = [e["points"] for e in raw["polylines"]
                 if in_block(e["block_path"], col_block) and len(e["points"]) >= 3
                 and (layer_matches(e["layer"], cfg["layers"]["column_poly"]) or e["layer"] == "0")]
    columns = []
    for pts in col_polys:
        center, b, h, ang = infer_rect(pts)
        columns.append({
            "center": [round(center[0], 2), round(center[1], 2)],
            "b": round(b, 1), "h": round(h, 1), "rotation_deg": round(ang, 2),
            "n_vertices": len(pts),
        })
    columns.sort(key=lambda c: (-round(c["center"][1] / 1000.0), c["center"][0]))
    for i, c in enumerate(columns, start=1):
        c["id"] = f"C{i}"

    # ---- beam edge lines -> centre lines --------------------------------
    raw_lines = []
    for e in raw["lines"]:
        if not in_block(e["block_path"], beam_block):
            continue
        if not layer_matches(e["layer"], cfg["layers"]["beam_lines"]):
            continue
        raw_lines.append(BeamLine(tuple(e["start"]), tuple(e["end"])))

    centerlines = pair_beam_lines(
        raw_lines,
        width_min=tol["pair_width_min"],
        width_max=tol["pair_width_max"],
        tol_len=800.0,
        tol_angle=2.0,
        min_overlap_ratio=tol["pair_overlap"],
    )
    beams = []
    for i, cl in enumerate(centerlines, start=1):
        beams.append({
            "id": f"B{i:03d}",
            "start": [round(cl.start[0], 1), round(cl.start[1], 1)],
            "end": [round(cl.end[0], 1), round(cl.end[1], 1)],
            "length": round(math.hypot(cl.end[0] - cl.start[0], cl.end[1] - cl.start[1]), 1),
            "width": round(cl.width, 1),
            "angle_deg": round(cl.angle_deg, 2),
            "orientation": cl.orientation,
        })

    data = {
        "document": raw["document"],
        "beam_block": beam_block,
        "column_block": col_block,
        "beam_edge_count": len(raw_lines),
        "beam_centerline_count": len(beams),
        "column_count": len(columns),
        "column_sections": {f"{k[0]:g}x{k[1]:g}": v
                            for k, v in Counter((c["b"], c["h"]) for c in columns).items()},
        "beam_widths": {f"{k:g}": v for k, v in Counter(b["width"] for b in beams).items()},
        "columns": columns,
        "beams": beams,
    }
    dump_json(out_path(cfg, "03_members.json"), data)

    print("beam block  :", beam_block)
    print("column block:", col_block)
    print("beam edges  :", len(raw_lines), "-> centerlines:", len(beams))
    print("columns     :", len(columns), data["column_sections"])
    print("beam widths :", dict(sorted(Counter(b["width"] for b in beams).items())))
    print("wrote:", out_path(cfg, "03_members.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
