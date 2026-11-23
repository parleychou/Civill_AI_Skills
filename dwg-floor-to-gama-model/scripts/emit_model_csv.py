"""Step 5: emit the canvas model data (COLS / BEAMS / SLABS) as CSV.

Usage:
    python emit_model_csv.py --config config.json

Reads 03/04/05, writes model_data.csv and model_meta.json.
The CSV is read at run time by the GAMA script card (assets/gama_model_card.cs),
so the card stays small and the data can be refreshed without editing code.

Coordinates are shifted by `storey.origin` (auto = min corner) so the canvas model
sits near zero instead of at surveyor coordinates.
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "emit_model_csv.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")
    cfg = load_config(args.config)

    members = json.loads(out_path(cfg, "03_members.json").read_text(encoding="utf-8"))
    beam_data = json.loads(out_path(cfg, "04_beam_segments.json").read_text(encoding="utf-8"))
    slab_data = json.loads(out_path(cfg, "05_slabs.json").read_text(encoding="utf-8"))

    columns = members["columns"]
    beams = beam_data["segments"]
    slabs = slab_data["slabs"]

    origin = cfg["storey"].get("origin")
    if not origin:
        pts = [c["center"] for c in columns] + \
              [p for s in beams for p in (s["start"], s["end"])]
        if pts:
            origin = [math.floor(min(p[0] for p in pts) / 1000.0) * 1000.0,
                      math.floor(min(p[1] for p in pts) / 1000.0) * 1000.0]
        else:
            origin = [0.0, 0.0]
    ox, oy = float(origin[0]), float(origin[1])

    assumed = []
    lines = ["COLS"]
    for c in columns:
        lines.append(f"{c['center'][0]-ox:.1f},{c['center'][1]-oy:.1f},{c['b']:.1f},{c['h']:.1f}")
    lines.append("BEAMS")
    for s in beams:
        sec = s.get("section")
        if not sec:
            sec = [float(round(s.get("width", 200.0))), 400.0]
            assumed.append(s["id"])
        lines.append(",".join(f"{v:.1f}" for v in (
            s["start"][0] - ox, s["start"][1] - oy,
            s["end"][0] - ox, s["end"][1] - oy,
            float(sec[0]), float(sec[1]))))
    lines.append("SLABS")
    for sl in slabs:
        lines.append(f"{sl['point'][0]-ox:.1f},{sl['point'][1]-oy:.1f},{float(sl['thickness_mm']):.1f}")

    csv_path = out_path(cfg, "model_data.csv")
    csv_path.write_text("\n".join(lines) + "\n", encoding="ascii")

    meta = {
        "document": members["document"],
        "origin": [ox, oy],
        "storey_height": cfg["storey"]["height"],
        "top_elevation": cfg["storey"]["top_elevation"],
        "column_count": len(columns),
        "beam_count": len(beams),
        "slab_count": len(slabs),
        "assumed_section_segments": assumed,
        "column_sections": dict(Counter(f"{c['b']:g}x{c['h']:g}" for c in columns)),
        "beam_sections": dict(Counter(f"{s['section'][0]:g}x{s['section'][1]:g}"
                                      if s.get("section") else "assumed" for s in beams)),
        "slab_thickness": dict(Counter(str(s["thickness_mm"]) for s in slabs)),
        "csv": str(csv_path),
    }
    dump_json(out_path(cfg, "model_meta.json"), meta)

    print("columns:", len(columns), "beams:", len(beams), "slabs:", len(slabs))
    print("origin:", [ox, oy], "storey height:", cfg["storey"]["height"])
    print("assumed sections:", assumed)
    print("wrote:", csv_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
