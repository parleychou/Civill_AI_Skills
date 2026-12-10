from __future__ import annotations

import io
import json
import math
import sys
from collections import defaultdict

from pyautocad import APoint, Autocad

from pingfa_config import activate_main_doc, clear_layer, ensure_layer, load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

ANNOTATION_LAYER = "beam_annotation_auto"
ANNOTATION_COLOR = 2
TEXT_HEIGHT = 120.0
MTEXT_WIDTH = 2800.0


def normalize_angle_rad(angle_deg: float) -> float:
    deg = angle_deg % 360.0
    if 90.0 < deg <= 270.0:
        deg = (deg + 180.0) % 360.0
    return math.radians(deg)


def build_annotation_text(mark: str, item: dict) -> str:
    sec = item.get("section") or []
    sec_str = f"{sec[0]}x{sec[1]}" if len(sec) >= 2 and sec[1] else "待确认"
    lines = [
        f"{mark} {sec_str}",
        f"箍筋: {item.get('stirrup') or '待确认'}",
        f"通长: {item.get('through_top_rebar') or '待确认'}",
        f"左/右顶: {item.get('left_top_rebar') or '待确认'} / {item.get('right_top_rebar') or '待确认'}",
        f"底筋: {item.get('bottom_rebar') or '待确认'}",
    ]
    if item.get("side_or_torsion_rebar"):
        lines.append(f"腰/扭: {item['side_or_torsion_rebar']}")
    return "\\P".join(lines)


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)

    centerlines = {
        it["id"]: it
        for it in json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8")).get("centerlines", [])
    }
    segment_marks = json.loads(out_path(cfg, "beam_segment_mark_result.json").read_text(encoding="utf-8")).get("segment_marks", [])
    out_json = out_path(cfg, "beam_annotation_reconnect_result.json")

    ensure_layer(doc, ANNOTATION_LAYER, ANNOTATION_COLOR)
    clear_layer(doc, ANNOTATION_LAYER)

    groups = defaultdict(list)
    for item in segment_marks:
        groups[item.get("assigned_mark") or item["segment_id"]].append(item)

    records = []
    for assigned_mark, items in sorted(groups.items()):
        segs = [centerlines[it["segment_id"]] for it in items if it["segment_id"] in centerlines]
        if not segs:
            continue
        xs = [float(s["start"][0]) for s in segs] + [float(s["end"][0]) for s in segs]
        ys = [float(s["start"][1]) for s in segs] + [float(s["end"][1]) for s in segs]
        mx = (min(xs) + max(xs)) / 2.0
        my = (min(ys) + max(ys)) / 2.0
        angle_deg = sum(float(s.get("angle_deg", 0.0)) for s in segs) / len(segs)
        sample = items[0]
        content = build_annotation_text(assigned_mark, sample)
        mtext = doc.ModelSpace.AddMText(APoint(mx, my, 0), MTEXT_WIDTH, content)
        mtext.Layer = ANNOTATION_LAYER
        try:
            mtext.Height = TEXT_HEIGHT
            mtext.Rotation = normalize_angle_rad(angle_deg)
        except Exception:
            pass
        records.append(
            {
                "assigned_mark": assigned_mark,
                "segment_ids": [it["segment_id"] for it in items],
                "point": [round(mx, 2), round(my, 2)],
                "angle_deg": round(angle_deg, 2),
                "text": content,
            }
        )

    out_json.write_text(
        json.dumps(
            {
                "document": doc.Name,
                "group_count": len(records),
                "annotations": records,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print("document:", doc.Name)
    print("annotation_group_count:", len(records))
    print("json:", out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
