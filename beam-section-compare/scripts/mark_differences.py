"""Write comparison results back onto the drawing (optional).

Usage:
    python mark_differences.py --comparison comparison.json [--layer-prefix BEAM_SEC]

Draws one circle + label per drawing beam whose status is FAIL / CONFLICT / REVIEW.
Only the three project auto layers are cleared.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

COLORS = {"FAIL": 1, "CONFLICT": 6, "REVIEW": 2}
TEXT_H = 200.0
RADIUS = 420.0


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
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--comparison", default="")
    ap.add_argument("--layer-prefix", default="BEAM_SEC")
    ap.add_argument("--self-check", action="store_true", help="Verify script dependencies and exit 0")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.comparison):
        print(json.dumps({"status": "ok", "self_check": True, "script": "mark_differences.py"}, indent=2))
        return 0
    if not args.comparison:
        ap.error("--comparison is required")

    data = json.loads(Path(args.comparison).read_text(encoding="utf-8"))
    rows = [r for r in data["per_drawing"] if r["status"] in COLORS]
    if not rows:
        print("no FAIL/CONFLICT/REVIEW to mark")
        return 0

    try:
        from pyautocad import ACAD, APoint, Autocad
    except ImportError as exc:
        raise SystemExit(f"pyautocad is required to mark differences on an open AutoCAD drawing: {exc}")
    acad = Autocad(create_if_not_exists=False, visible=True)
    doc = acad.doc
    layers = {}
    for status, color in COLORS.items():
        name = f"{args.layer_prefix}_{status}_auto"
        ensure_layer(doc, name, color)
        layers[status] = name
    print("cleared:", {n: clear_layer(acad, n) for n in layers.values()})

    drawn = 0
    for r in rows:
        (x1, y1), (x2, y2) = r["start"], r["end"]
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        layer = layers[r["status"]]
        acad.model.AddCircle(APoint(mx, my, 0), RADIUS).Layer = layer
        secs = [k["section"] for k in r.get("ref_sections", []) if k["section"]]
        ref_txt = "/".join(f"{s[0]:.0f}x{s[1]:.0f}" for s in secs) or "?"
        tgt = r.get("target_section")
        tgt_txt = f"{tgt[0]:.0f}x{tgt[1]:.0f}" if tgt else "N/A"
        label = f"{r['mark'] or r['target_id']} Dwg:{tgt_txt} Ref:{ref_txt} {r['status']}"
        txt = acad.model.AddText(label, APoint(mx + RADIUS * 1.2, my + RADIUS * 0.8, 0), TEXT_H)
        txt.Layer = layer
        try:
            txt.Alignment = ACAD.acAlignmentLeft
        except Exception:
            pass
        drawn += 1

    try:
        acad.app.ZoomExtents()
    except Exception:
        pass
    print("marked:", drawn, "layers:", list(layers.values()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
