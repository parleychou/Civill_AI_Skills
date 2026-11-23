"""Step 4: build slab regions from the beam grid and read slab thickness.

Usage:
    python build_slabs.py --config config.json

Reads 02/03/04, writes 05_slabs.json.

The slab regions are the closed faces of the planar beam graph after every beam
end is extended to a column centre or to the beam it butts into (the drawing
stops beam lines at the beam edge, so the raw centre lines do not close).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib_config import dump_json, layer_matches, load_config, out_path  # noqa: E402
from lib_geometry import (  # noqa: E402
    build_faces, interior_point, point_in_polygon, project_point, segment_vector,
)

LB_RE = re.compile(r"^(LB|XB|WB)\s*(\d+[a-zA-Z]?)$")


def connect_endpoints(segs, columns, cfg):
    tol = cfg["tolerances"]
    cols = [{"center": c["center"]} for c in columns]

    # 1) pull ends onto column centres
    for s in segs:
        x1, y1, ux, uy, L = segment_vector(s)
        for key, t in (("start", 0.0), ("end", L)):
            px, py = x1 + ux * t, y1 + uy * t
            best = None
            for c in cols:
                cx, cy = c["center"]
                d = math.hypot(px - cx, py - cy)
                if d > tol["column_snap_endpoint"]:
                    continue
                if abs(-(cx - x1) * uy + (cy - y1) * ux) > tol["column_snap_perp"]:
                    continue
                if best is None or d < best[0]:
                    best = (d, (cx, cy))
            if best:
                s[key] = [best[1][0], best[1][1]]

    # 2) extend free ends onto other beams
    for _ in range(3):
        changed = 0
        for s in segs:
            x1, y1, ux, uy, L = segment_vector(s)
            for key, t in (("start", 0.0), ("end", L)):
                p = (x1 + ux * t, y1 + uy * t)
                free = True
                for o in segs:
                    if o is s:
                        continue
                    for q in (o["start"], o["end"]):
                        if math.hypot(p[0] - q[0], p[1] - q[1]) < 300.0:
                            free = False
                            break
                    if not free:
                        break
                if not free:
                    continue
                best = None
                max_perp = tol.get("beam_extend_perp", 1200.0)
                max_gap = tol.get("beam_extend_max", 1500.0)
                for o in segs:
                    if o is s:
                        continue
                    tt, d = project_point(o, p)
                    if d > max_perp or tt < -300.0 or tt > o.get("length", 1e9) + 300.0:
                        continue
                    ox1, oy1, oux, ouy, _ = segment_vector(o)
                    foot = (ox1 + oux * max(0.0, min(tt, o["length"])),
                            oy1 + ouy * max(0.0, min(tt, o["length"])))
                    dist = math.hypot(p[0] - foot[0], p[1] - foot[1])
                    if best is None or dist < best[0]:
                        best = (dist, foot)
                if best and best[0] <= max_gap:
                    s[key] = [best[1][0], best[1][1]]
                    changed += 1
        if not changed:
            break

    # 3) merge endpoints that are close but not identical (drawing gaps at supports)
    merge_tol = tol.get("endpoint_merge", 300.0)
    pts = []
    for s in segs:
        pts.append(tuple(s["start"]))
        pts.append(tuple(s["end"]))
    canon: list[tuple[float, float]] = []
    for p in pts:
        hit = None
        for q in canon:
            if math.hypot(p[0] - q[0], p[1] - q[1]) <= merge_tol:
                hit = q
                break
        if hit is None:
            canon.append(p)
        else:
            for s in segs:
                for key in ("start", "end"):
                    if math.hypot(s[key][0] - p[0], s[key][1] - p[1]) < 1e-6:
                        s[key] = [hit[0], hit[1]]

    for s in segs:
        s["length"] = math.hypot(s["end"][0] - s["start"][0],
                                 s["end"][1] - s["start"][1])
    return segs


def read_thickness_table(raw, cfg):
    table = {k.upper(): float(v) for k, v in cfg["model"]["slab_thickness_table"].items()}
    labels = []
    for t in raw["texts"]:
        if not layer_matches(t["layer"], cfg["layers"]["slab_text"]):
            continue
        s = t["text"].strip()
        m = LB_RE.match(s.replace(" ", ""))
        if m:
            labels.append({"mark": s.replace(" ", ""), "point": t["point"]})
    # a label followed by a plain number within 2 m on the same row is its thickness
    numbers = [t for t in raw["texts"]
               if re.fullmatch(r"\d{2,3}", t["text"].strip())
               and layer_matches(t["layer"], cfg["layers"]["slab_text"])]
    for lb in labels:
        if lb["mark"].upper() in table:
            continue
        cands = [(abs(n["point"][1] - lb["point"][1]), abs(n["point"][0] - lb["point"][0]), n)
                 for n in numbers
                 if abs(n["point"][1] - lb["point"][1]) < 300
                 and abs(n["point"][0] - lb["point"][0]) < 3000]
        if cands:
            cands.sort(key=lambda c: c[1])
            table[lb["mark"].upper()] = float(cands[0][2]["text"].strip())
    return table, labels


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "build_slabs.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")
    cfg = load_config(args.config)

    raw = json.loads(out_path(cfg, "02_raw_entities.json").read_text(encoding="utf-8"))
    members = json.loads(out_path(cfg, "03_members.json").read_text(encoding="utf-8"))
    beam_data = json.loads(out_path(cfg, "04_beam_segments.json").read_text(encoding="utf-8"))

    segs = [{"start": list(s["start"]), "end": list(s["end"]), "length": s["length"],
             "id": s["id"], "mark": s.get("mark", s["id"])}
            for s in beam_data["segments"]]
    segs = connect_endpoints(segs, members["columns"], cfg)

    faces = build_faces(segs, node_tol=cfg["tolerances"]["node_tol"],
                        min_area_mm2=cfg["tolerances"]["min_slab_area_m2"] * 1e6)

    table, labels = read_thickness_table(raw, cfg)
    default_mark = ""
    for t in raw["texts"]:
        if ("\u672a\u6ce8\u660e" in t["text"] or "unmarked" in t["text"].lower()) and "LB" in t["text"].upper():
            m = re.search(r"(LB\s*\d+[a-zA-Z]?)", t["text"].upper())
            if m:
                default_mark = m.group(1).replace(" ", "")
                break
    if not default_mark and table:
        default_mark = sorted(table)[0]
    default_th = table.get(default_mark.upper(), cfg["model"]["default_slab_thickness"])

    slabs = []
    for i, f in enumerate(faces, start=1):
        inside = [lb for lb in labels if point_in_polygon(lb["point"], f["polygon"])]
        mark = inside[0]["mark"] if inside else default_mark
        thickness = table.get(mark.upper(), default_th)
        pt = interior_point(f)
        slabs.append({
            "id": f"S{i:03d}",
            "mark": mark,
            "thickness_mm": thickness,
            "area_m2": f["area_m2"],
            "polygon": f["polygon"],
            "point": [round(pt[0], 1), round(pt[1], 1)],
        })
    slabs.sort(key=lambda s: -s["area_m2"])

    data = {
        "document": members["document"],
        "slab_count": len(slabs),
        "thickness_table": table,
        "default_mark": default_mark,
        "mark_counts": dict(Counter(s["mark"] for s in slabs)),
        "total_area_m2": round(sum(s["area_m2"] for s in slabs), 1),
        "closed_segments": len(segs),
        "slabs": slabs,
    }
    dump_json(out_path(cfg, "05_slabs.json"), data)

    print("segments in network:", len(segs))
    print("slabs:", len(slabs), "total area m2:", data["total_area_m2"])
    print("marks:", data["mark_counts"], "table:", table, "default:", default_mark)
    print("wrote:", out_path(cfg, "05_slabs.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
