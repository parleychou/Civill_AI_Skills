from __future__ import annotations

import io
import json
import math
import sys

from pyautocad import ACAD, APoint, Autocad

from pingfa_config import activate_main_doc, clear_layer, ensure_layer, load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

LAYER = "beam_segment_mark_auto"
LAYER_COLOR = 2
TEXT_HEIGHT = 170.0


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)

    centerlines = {
        item["id"]: item
        for item in json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8")).get("centerlines", [])
    }
    segments = json.loads(out_path(cfg, "beam_span_rule_rebuild_result.json").read_text(encoding="utf-8")).get("segments", [])

    ensure_layer(doc, LAYER, LAYER_COLOR)
    clear_layer(doc, LAYER)

    drawn = 0
    for item in segments:
        seg = centerlines.get(item["segment_id"])
        if not seg:
            continue
        mx = (float(seg["start"][0]) + float(seg["end"][0])) / 2.0
        my = (float(seg["start"][1]) + float(seg["end"][1])) / 2.0
        sec = item.get("section") or []
        sec_str = f" {sec[0]}x{sec[1]}" if len(sec) >= 2 and sec[1] else ""
        label = f"{item.get('assigned_mark') or item['segment_id']}{sec_str}"
        txt = doc.ModelSpace.AddText(label, APoint(mx, my + 120.0, 0), TEXT_HEIGHT)
        txt.Layer = LAYER
        txt.Alignment = ACAD.acAlignmentMiddleCenter
        txt.TextAlignmentPoint = APoint(mx, my + 120.0, 0)
        deg = float(seg.get("angle_deg", 0.0)) % 360.0
        if 90.0 < deg <= 270.0:
            deg = (deg + 180.0) % 360.0
        try:
            txt.Rotation = math.radians(deg)
        except Exception:
            pass
        drawn += 1

    print("document:", doc.Name)
    print("drawn_label_count:", drawn)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
