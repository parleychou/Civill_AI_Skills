from __future__ import annotations

import io
import json
import math
import sys

from pyautocad import Autocad

from pingfa_config import (
    activate_main_doc,
    affine_apply,
    affine_rotation_rad,
    entity_polyline_points,
    entity_text_point,
    entity_text_string,
    iter_space_entities,
    layer_matches,
    load_config,
    out_path,
)
from pingfa_parser import parse_beam_annotation

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()


def point_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def point_to_segment_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> tuple[float, float]:
    x, y = point
    x1, y1 = start
    x2, y2 = end
    dx = x2 - x1
    dy = y2 - y1
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-9:
        return point_distance(point, start), 0.0
    t = ((x - x1) * dx + (y - y1) * dy) / seg_len_sq
    t_clamped = max(0.0, min(1.0, t))
    proj_x = x1 + t_clamped * dx
    proj_y = y1 + t_clamped * dy
    return math.hypot(x - proj_x, y - proj_y), t


def parse_beam_mark(raw: str) -> dict:
    """Backward-compatible wrapper around enhanced 16G101-1 beam annotation parser."""
    parsed = parse_beam_annotation(raw)
    return {
        "raw": parsed["raw"],
        "cleaned": parsed["cleaned"],
        "mark": parsed["mark"],
        "beam_type": parsed["beam_type"],
        "role": parsed["role"],
        "span_text": parsed["span_text"],
        "normal_spans": parsed["normal_spans"],
        "cantilever_ends": parsed["cantilever_ends"],
        "section": parsed["section"],
        "end_height": parsed["end_height"],
        "haunch": parsed["haunch"],
        "elevation_diff": parsed["elevation_diff"],
        "kind": parsed["kind"],
        "is_additional_stirrup": parsed["is_additional_stirrup"],
        "is_side_or_torsion": parsed["is_side_or_torsion"],
    }


def collect_leader_candidates(doc, cfg: dict) -> list[dict]:
    leader_inc = cfg["layers"].get("beam_leader", ["S-BEAM-TEXT", "BEAM-TEXT", "LEADER", "DIM"])
    allowed_blocks = cfg.get("blocks", {}).get("beam_text") or None
    max_depth = int(cfg.get("options", {}).get("max_block_depth", 6))

    candidates: list[dict] = []
    seen: set[tuple[int, int, int, int]] = set()
    for obj, layer, tf, _stack in iter_space_entities(doc, allowed_blocks=allowed_blocks, max_depth=max_depth):
        obj_name = getattr(obj, "ObjectName", "")
        if obj_name not in {"AcDbLine", "AcDbPolyline", "AcDb2dPolyline", "AcDbLeader", "AcDbMLeader"}:
            continue
        if obj_name not in {"AcDbLeader", "AcDbMLeader"} and not layer_matches(layer, leader_inc, ["AUTO"]):
            continue
        pts: list[tuple[float, float]] = []
        if obj_name == "AcDbLine":
            try:
                p1 = affine_apply(tf, (float(obj.StartPoint[0]), float(obj.StartPoint[1])))
                p2 = affine_apply(tf, (float(obj.EndPoint[0]), float(obj.EndPoint[1])))
                pts = [p1, p2]
            except Exception:
                continue
        else:
            try:
                pts = [affine_apply(tf, p) for p in entity_polyline_points(obj)]
            except Exception:
                continue
        if len(pts) < 2:
            continue
        total_len = sum(point_distance(a, b) for a, b in zip(pts, pts[1:]))
        if total_len < 120.0 or total_len > 16000.0:
            continue
        p_first, p_last = pts[0], pts[-1]
        key = (round(p_first[0] / 5.0), round(p_first[1] / 5.0), round(p_last[0] / 5.0), round(p_last[1] / 5.0))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(
            {
                "object_name": obj_name,
                "layer": layer,
                "points": [[round(p[0], 2), round(p[1], 2)] for p in pts],
                "start": p_first,
                "end": p_last,
                "length": round(total_len, 2),
                "segment_count": len(pts) - 1,
            }
        )
    return candidates


def load_beam_centerlines(cfg: dict) -> list[dict]:
    beam_json = out_path(cfg, "beam_centerline_result.json")
    if not beam_json.exists():
        return []
    return list(json.loads(beam_json.read_text(encoding="utf-8")).get("centerlines", []))


def find_target_segment(
    beam_end: tuple[float, float],
    centerlines: list[dict],
    max_dist: float = 900.0,
) -> dict | None:
    best = None
    best_score = None
    for seg in centerlines:
        start = (float(seg["start"][0]), float(seg["start"][1]))
        end = (float(seg["end"][0]), float(seg["end"][1]))
        dist, t = point_to_segment_distance(beam_end, start, end)
        if dist > max_dist:
            continue
        if t < -0.15 or t > 1.15:
            continue
        score = (dist, abs(t - 0.5))
        if best_score is None or score < best_score:
            best_score = score
            best = {
                "segment_id": seg["id"],
                "distance": round(dist, 2),
                "projection_t": round(t, 4),
            }
    return best


def attach_leaders(items: list[dict], leader_candidates: list[dict], max_text_dist: float = 1200.0) -> list[dict]:
    for item in items:
        if not item.get("mark"):
            continue
        pt = tuple(item["point"])
        best = None
        best_score = None
        for cand in leader_candidates:
            d_start = point_distance(pt, cand["start"])
            d_end = point_distance(pt, cand["end"])
            if min(d_start, d_end) > max_text_dist:
                continue
            if d_start <= d_end:
                text_end, beam_end, dist = cand["start"], cand["end"], d_start
            else:
                text_end, beam_end, dist = cand["end"], cand["start"], d_end
            score = (dist, cand["length"])
            if best_score is None or score < best_score:
                best_score = score
                best = {
                    "object_name": cand["object_name"],
                    "layer": cand["layer"],
                    "points": cand["points"],
                    "text_end": [round(text_end[0], 2), round(text_end[1], 2)],
                    "beam_end": [round(beam_end[0], 2), round(beam_end[1], 2)],
                    "length": cand["length"],
                    "segment_count": cand["segment_count"],
                }
        if best is not None:
            item["leader"] = best
    return items


def attach_segment_proximate_leaders(
    items: list[dict],
    leader_candidates: list[dict],
    centerlines: list[dict],
) -> list[dict]:
    for item in items:
        if not item.get("mark") or item.get("leader"):
            continue
        pt = tuple(item["point"])
        best = None
        best_score = None
        for cand in leader_candidates:
            p1, p2 = cand["start"], cand["end"]
            dist_to_line, _ = point_to_segment_distance(pt, p1, p2)
            if dist_to_line > 900.0:
                continue
            for text_end, beam_end in ((p1, p2), (p2, p1)):
                target = find_target_segment(beam_end, centerlines, max_dist=600.0)
                if not target:
                    continue
                score = (target["distance"], point_distance(pt, text_end), cand["length"])
                if best_score is None or score < best_score:
                    best_score = score
                    best = {
                        "object_name": cand["object_name"],
                        "layer": cand["layer"],
                        "points": cand["points"],
                        "text_end": [round(text_end[0], 2), round(text_end[1], 2)],
                        "beam_end": [round(beam_end[0], 2), round(beam_end[1], 2)],
                        "length": cand["length"],
                        "segment_count": cand["segment_count"],
                        "target": target,
                    }
        if best is not None:
            item["leader"] = {k: v for k, v in best.items() if k != "target"}
            item["leader_target"] = best["target"]
    return items


def collect_leader_neighbor_items(anchor: dict, all_items: list[dict], max_dist: float = 1800.0) -> list[dict]:
    ax, ay = anchor["point"]
    rot = float(anchor.get("rotation", 0.0))
    neighbors = []
    for other in all_items:
        if other is anchor:
            continue
        if other.get("mark"):
            continue
        ox, oy = other["point"]
        d = math.hypot(ox - ax, oy - ay)
        if d > max_dist:
            continue
        oroot = float(other.get("rotation", 0.0))
        ang_diff = abs((math.degrees(rot - oroot) + 90.0) % 180.0 - 90.0)
        if ang_diff > 15.0:
            continue
        neighbors.append(
            {
                "raw": other["raw"],
                "cleaned": other["cleaned"],
                "kind": other.get("kind"),
                "point": other["point"],
                "distance": round(d, 2),
            }
        )
    neighbors.sort(key=lambda x: x["distance"])
    return neighbors


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    result_json = out_path(cfg, "beam_texts_result.json")

    txt_inc = cfg["layers"].get("beam_text", ["S-BEAM-TEXT", "BEAM-TEXT", "梁标注"])
    allowed_blocks = cfg.get("blocks", {}).get("beam_text") or None
    max_depth = int(cfg.get("options", {}).get("max_block_depth", 6))

    leader_candidates = collect_leader_candidates(doc, cfg)
    centerlines = load_beam_centerlines(cfg)

    items: list[dict] = []
    seen_texts: set[tuple[str, int, int]] = set()
    for obj, layer, tf, _stack in iter_space_entities(doc, allowed_blocks=allowed_blocks, max_depth=max_depth):
        obj_name = getattr(obj, "ObjectName", "")
        if obj_name not in {"AcDbText", "AcDbMText"}:
            continue
        if not layer_matches(layer, txt_inc, ["AUTO"]):
            continue
        text = entity_text_string(obj)
        if not text.strip():
            continue
        pt = entity_text_point(obj)
        if pt is None:
            continue
        wx, wy = affine_apply(tf, pt)
        parsed = parse_beam_mark(text)
        dedup_key = (parsed["cleaned"], round(wx / 5.0), round(wy / 5.0))
        if dedup_key in seen_texts:
            continue
        seen_texts.add(dedup_key)
        rot = float(getattr(obj, "Rotation", 0.0) or 0.0) + affine_rotation_rad(tf)
        items.append(
            {
                "layer": layer,
                "object_name": obj_name,
                "point": [round(wx, 2), round(wy, 2)],
                "rotation": round(rot, 6),
                **parsed,
            }
        )

    items = attach_leaders(items, leader_candidates)
    items = attach_segment_proximate_leaders(items, leader_candidates, centerlines)
    for item in items:
        leader = item.get("leader")
        if not leader:
            # Also attach direct nearby target for mark items without explicit leader
            if item.get("mark"):
                item["leader_target"] = find_target_segment(tuple(item["point"]), centerlines, max_dist=1400.0)
                item["leader_related_items"] = collect_leader_neighbor_items(item, items)
            else:
                item["leader_target"] = None
                item["leader_related_items"] = []
            continue
        beam_end = tuple(leader["beam_end"])
        item["leader_target"] = find_target_segment(beam_end, centerlines)
        item["leader_related_items"] = collect_leader_neighbor_items(item, items)

    payload = {
        "document": doc.Name,
        "source_layers": txt_inc,
        "source_blocks": cfg.get("blocks", {}).get("beam_text", []),
        "count": len(items),
        "mark_count": sum(1 for it in items if it.get("mark")),
        "leader_candidate_count": len(leader_candidates),
        "centerline_count": len(centerlines),
        "items": items,
    }
    result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("document:", doc.Name)
    print("beam_text_count:", len(items))
    print("mark_count:", payload["mark_count"])
    print("json:", result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
