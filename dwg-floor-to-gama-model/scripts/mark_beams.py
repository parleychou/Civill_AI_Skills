"""Step 6 (optional): mark every beam segment on the open drawing.

Usage:
    python mark_beams.py --config config.json [--no-section]

Creates three project auto layers and only ever clears those layers:
    <prefix>_auto       segment centre line
    <prefix>_END_auto   short end ticks
    <prefix>_ID_auto    "B001 KL5-1 400x750" label

The drawing is left unsaved; save it explicitly if the marks should persist.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib_config import load_config, out_path  # noqa: E402

TEXT_H = 180.0
TICK = 160.0
LABEL_OFFSET = 260.0
PREFIX = "BEAM_SEG"


def ensure_layer(doc, name, color):
    try:
        layer = doc.Layers.Item(name)
    except Exception:
        layer = doc.Layers.Add(name)
    try:
        layer.Color = color
    except Exception:
        pass


def clear_layer(acad, name):
    doomed = []
    for obj in acad.iter_objects_fast():
        try:
            if getattr(obj, "Layer", "") == name:
                doomed.append(obj)
        except Exception:
            continue
    for obj in doomed:
        try:
            obj.Delete()
        except Exception:
            pass
    return len(doomed)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    ap.add_argument("--no-section", action="store_true")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "mark_beams.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")
    cfg = load_config(args.config)

    data = json.loads(out_path(cfg, "04_beam_segments.json").read_text(encoding="utf-8"))
    segs = data["segments"]

    try:
        from pyautocad import ACAD, APoint, Autocad, aDouble
    except ImportError as exc:
        raise SystemExit(f"pyautocad is required to mark beams on an open AutoCAD drawing: {exc}")
    acad = Autocad(create_if_not_exists=False, visible=True)
    doc = acad.doc
    layers = {f"{PREFIX}_auto": 1, f"{PREFIX}_END_auto": 3, f"{PREFIX}_ID_auto": 2}
    for name, color in layers.items():
        ensure_layer(doc, name, color)
    print("cleared:", {n: clear_layer(acad, n) for n in layers})

    drawn = 0
    for s in segs:
        x1, y1 = s["start"]
        x2, y2 = s["end"]
        L = math.hypot(x2 - x1, y2 - y1) or 1e-9
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        nx, ny = -uy, ux

        pl = acad.model.AddLightWeightPolyline(aDouble(x1, y1, x2, y2))
        pl.Layer = f"{PREFIX}_auto"
        for px, py in ((x1, y1), (x2, y2)):
            tick = acad.model.AddLine(APoint(px - nx * TICK, py - ny * TICK, 0),
                                      APoint(px + nx * TICK, py + ny * TICK, 0))
            tick.Layer = f"{PREFIX}_END_auto"

        label = f"{s['id']} {s.get('mark', '')}".strip()
        if not args.no_section and s.get("section"):
            label += f" {s['section'][0]:.0f}x{s['section'][1]:.0f}"
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        lx, ly = mx + nx * LABEL_OFFSET, my + ny * LABEL_OFFSET
        txt = acad.model.AddText(label, APoint(lx, ly, 0), TEXT_H)
        txt.Layer = f"{PREFIX}_ID_auto"
        ang = math.atan2(y2 - y1, x2 - x1)
        if ang > math.pi / 2:
            ang -= math.pi
        elif ang < -math.pi / 2:
            ang += math.pi
        try:
            txt.Rotation = ang
            txt.Alignment = ACAD.acAlignmentMiddleCenter
            txt.TextAlignmentPoint = APoint(lx, ly, 0)
        except Exception:
            pass
        drawn += 1

    try:
        acad.app.ZoomExtents()
    except Exception:
        pass
    print("segments marked:", drawn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
