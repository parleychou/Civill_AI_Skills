from __future__ import annotations

import json
import math
import sys

from pingfa_config import load_config, out_path

COLUMN_PAD = 1.0
BEAM_AXIS_TOL = 180.0
BEAM_FORWARD_TOL = 260.0
SAME_MARK_GAP_TOL = 320.0


def point_in_bbox(point: tuple[float, float], bbox: list[float], pad: float = 0.0) -> bool:
    return bbox[0] - pad <= point[0] <= bbox[2] + pad and bbox[1] - pad <= point[1] <= bbox[3] + pad


def point_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def dot(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1]


def unit(v: tuple[float, float]) -> tuple[float, float]:
    l = math.hypot(v[0], v[1])
    return (1.0, 0.0) if l <= 1e-9 else (v[0] / l, v[1] / l)


def point_to_segment_distance(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float]) -> tuple[float, float]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    l2 = dx * dx + dy * dy
    if l2 <= 1e-9:
        return point_distance(point, start), 0.0
    t = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / l2
    return math.hypot(point[0] - (start[0] + t * dx), point[1] - (start[1] + t * dy)), t


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    run_data = json.loads(out_path(cfg, "beam_run_rebuild_result.json").read_text(encoding="utf-8"))
    columns = json.loads(out_path(cfg, "column_index_for_beams.json").read_text(encoding="utf-8")).get("columns", [])
    assignments = {it["segment_id"]: it for it in json.loads(out_path(cfg, "beam_span_rule_rebuild_result.json").read_text(encoding="utf-8")).get("segments", [])}
    run_items = run_data.get("items", [])

    unsupported = []
    for item in run_items:
        seg_id = item["segment_id"]
        assigned_mark = assignments.get(seg_id, {}).get("assigned_mark", "")
        sec = assignments.get(seg_id, {}).get("section") or []
        cur_depth = float(sec[1]) if len(sec) >= 2 else 0.0
        start, end = tuple(item["start"]), tuple(item["end"])
        for side_name, pt, other in (("start", start, end), ("end", end, start)):
            if any(len(c.get("bbox") or []) == 4 and point_in_bbox(pt, c["bbox"], COLUMN_PAD) for c in columns):
                continue
            if any(
                o["segment_id"] != seg_id
                and assigned_mark
                and assignments.get(o["segment_id"], {}).get("assigned_mark", "") == assigned_mark
                and min(point_distance(pt, tuple(o["start"])), point_distance(pt, tuple(o["end"]))) <= SAME_MARK_GAP_TOL
                for o in run_items
            ):
                continue
            direction = unit((pt[0] - other[0], pt[1] - other[1]))
            found = False
            for o in run_items:
                oid = o["segment_id"]
                if oid == seg_id:
                    continue
                osec = assignments.get(oid, {}).get("section") or []
                odepth = float(osec[1]) if len(osec) >= 2 else 0.0
                if odepth + 1e-6 < cur_depth:
                    continue
                dist, t = point_to_segment_distance(pt, tuple(o["start"]), tuple(o["end"]))
                if -0.08 <= t <= 1.08 and dist <= BEAM_AXIS_TOL and dot((pt[0] - other[0], pt[1] - other[1]), direction) >= -BEAM_FORWARD_TOL:
                    found = True
                    break
            if not found and not assigned_mark.endswith(("-a1", "-b1")):
                unsupported.append({"segment_id": seg_id, "assigned_mark": assigned_mark, "side": side_name, "point": [pt[0], pt[1]], "depth": cur_depth})

    out_json = out_path(cfg, "beam_run_support_verification.json")
    payload = {
        "segment_count": len(run_items),
        "unsupported_endpoint_count": len(unsupported),
        "unsupported_endpoints": unsupported[:50],
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
