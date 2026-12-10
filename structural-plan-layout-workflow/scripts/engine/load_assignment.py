# -*- coding: utf-8 -*-
"""Structural gravity-load assignment engine for frame structures (SKILL-UPGRADE-LOADS.md §2 & §3)."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

DEFAULT_LOAD_CONFIG: dict[str, Any] = {
    "concrete_unit_weight_kn_m3": 25.0,
    "finish_kpa": 1.5,
    "roof_finish_kpa": 2.5,
    "ceiling_kpa": 0.4,
    "partition_unit_kpa": 2.2,
    "default_live_kpa": 2.0,
    "balcony_live_kpa": 2.5,
    "room_live_kpa": {
        "卧室": 2.0,
        "主卧": 2.0,
        "次卧": 2.0,
        "起居室": 2.0,
        "客厅": 2.0,
        "餐厅": 2.0,
        "厨房": 2.0,
        "卫生间": 2.0,
        "阳台": 2.5,
        "走道": 2.5,
        "走廊": 2.5,
        "门厅": 2.5,
        "楼梯间": 3.5,
        "楼梯": 3.5,
        "电梯厅": 3.5,
        "前室": 3.5,
        "设备": 5.0,
        "机房": 7.0,
        "上人屋面": 2.0,
        "不上人屋面": 0.5,
        "屋面": 2.0,
    },
    "partition_beam_max_ratio": 0.90,
    "beam_wall_lateral_tol_mm": 300.0,
    "beam_wall_angle_tol_deg": 12.0,
    "min_overlap_mm": 100.0,
    "allow_beam_replacing_wall": True,
    "multi_wall_on_beam_mode": "max",
}


def normalize_load_config(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_LOAD_CONFIG)
    cfg["room_live_kpa"] = dict(DEFAULT_LOAD_CONFIG["room_live_kpa"])
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k == "room_live_kpa" and isinstance(v, dict):
                cfg["room_live_kpa"].update({str(rk): float(rv) for rk, rv in v.items()})
            elif v is not None:
                cfg[k] = v
    return cfg


def _dist(a, b) -> float:
    return math.hypot(float(b[0]) - float(a[0]), float(b[1]) - float(a[1]))


def _point_in_poly(pt, poly) -> bool:
    if not poly or len(poly) < 3:
        return False
    x, y = float(pt[0]), float(pt[1])
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = float(poly[i][0]), float(poly[i][1])
        xj, yj = float(poly[j][0]), float(poly[j][1])
        if (yi > y) != (yj > y):
            x_int = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_int:
                inside = not inside
        j = i
    return inside


def _beam_depth_mm(beam: dict[str, Any]) -> float:
    sec = beam.get("section") or {}
    if sec.get("depth"):
        return float(sec["depth"])
    label = str(sec.get("label") or "")
    if "x" in label.lower():
        try:
            return float(label.lower().split("x")[1])
        except Exception:
            pass
    return 450.0


def collinear_projection_overlap(wall_start, wall_end, beam_start, beam_end, lateral_tol=300.0, angle_tol_deg=12.0):
    L_w = _dist(wall_start, wall_end)
    L_b = _dist(beam_start, beam_end)
    if L_w <= 1.0 or L_b <= 1.0:
        return 0.0, None
    dw = [(wall_end[0] - wall_start[0]) / L_w, (wall_end[1] - wall_start[1]) / L_w]
    db = [(beam_end[0] - beam_start[0]) / L_b, (beam_end[1] - beam_start[1]) / L_b]
    if abs(dw[0] * db[0] + dw[1] * db[1]) < math.cos(math.radians(angle_tol_deg)):
        return 0.0, None
    nw = [-dw[1], dw[0]]
    p1 = abs((beam_start[0] - wall_start[0]) * nw[0] + (beam_start[1] - wall_start[1]) * nw[1])
    p2 = abs((beam_end[0] - wall_start[0]) * nw[0] + (beam_end[1] - wall_start[1]) * nw[1])
    if p1 > lateral_tol or p2 > lateral_tol:
        return 0.0, None
    t1 = (beam_start[0] - wall_start[0]) * dw[0] + (beam_start[1] - wall_start[1]) * dw[1]
    t2 = (beam_end[0] - wall_start[0]) * dw[0] + (beam_end[1] - wall_start[1]) * dw[1]
    lo, hi = max(0.0, min(t1, t2)), min(L_w, max(t1, t2))
    return (hi - lo, (lo, hi)) if hi > lo else (0.0, None)


def _merge_intervals(intervals):
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged = [list(ordered[0])]
    for a, b in ordered[1:]:
        if a <= merged[-1][1] + 5.0:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _subtract_intervals(total_len, covered):
    rem = []
    cur = 0.0
    for a, b in _merge_intervals(covered):
        if a - cur > 20.0:
            rem.append((cur, a))
        cur = max(cur, b)
    if total_len - cur > 20.0:
        rem.append((cur, total_len))
    return rem


def assign_floor_loads(
    slabs: list[dict[str, Any]],
    beams: list[dict[str, Any]],
    wall_centerlines: list[dict[str, Any]] | None = None,
    columns: list[dict[str, Any]] | None = None,
    stair_regions: list[dict[str, Any]] | None = None,
    story_height_mm: float = 3000.0,
    is_roof: bool = False,
    load_config: dict[str, Any] | None = None,
    infill_walls: list[dict[str, Any]] | None = None,
    room_texts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if wall_centerlines is None:
        wall_centerlines = infill_walls or []
    cfg = normalize_load_config(load_config)
    gamma_c = float(cfg["concrete_unit_weight_kn_m3"])
    finish = float(cfg.get("roof_finish_kpa", 2.5)) if is_roof else float(cfg["finish_kpa"])
    ceiling = float(cfg["ceiling_kpa"])
    part_unit = float(cfg["partition_unit_kpa"])
    default_live = float(cfg["default_live_kpa"])
    balcony_live = float(cfg["balcony_live_kpa"])
    room_live_map = cfg["room_live_kpa"]
    max_beam_ratio = float(cfg["partition_beam_max_ratio"])
    lat_tol = float(cfg["beam_wall_lateral_tol_mm"])
    ang_tol = float(cfg["beam_wall_angle_tol_deg"])
    min_ov = float(cfg["min_overlap_mm"])
    allow_replace = bool(cfg["allow_beam_replacing_wall"])
    multi_mode = str(cfg.get("multi_wall_on_beam_mode") or "max").lower()
    h_story_m = max(0.5, float(story_height_mm) / 1000.0)

    # Ensure each slab has an id & area & thickness
    for idx, s in enumerate(slabs, start=1):
        s.setdefault("id", f"SLAB-{idx:03d}")
        s.setdefault("thickness", 120)
        if "is_stair" not in s and stair_regions:
            c = s.get("center")
            s["is_stair"] = bool(c and any(_point_in_poly(c, r.get("polygon")) for r in stair_regions))

    partition_loads: list[dict[str, Any]] = []
    beam_load_map: dict[str, list[float]] = {}
    beam_load_total_kn = 0.0
    active_walls: list[dict[str, Any]] = []
    replaced_walls: list[dict[str, Any]] = []
    slab_equiv_kn: dict[str, float] = {s["id"]: 0.0 for s in slabs}

    def _find_host_slab(pt):
        for s in slabs:
            if s.get("room_is_hole"):
                continue
            if _point_in_poly(pt, s.get("polygon")):
                return s
        return None

    sorted_walls = sorted(list(wall_centerlines or []), key=lambda w: (str(w.get("id") or ""), round(float(w["start"][0]), 1), round(float(w["start"][1]), 1)))
    sorted_beams = sorted(list(beams or []), key=lambda b: (str(b.get("id") or ""), round(float(b["start"][0]), 1), round(float(b["start"][1]), 1)))

    for w_idx, w in enumerate(sorted_walls, start=1):
        wid = str(w.get("id") or f"WALL-{w_idx:03d}")
        ws, we = w["start"], w["end"]
        Lw = _dist(ws, we)
        if Lw < 100.0:
            continue
        dw = [(we[0] - ws[0]) / Lw, (we[1] - ws[1]) / Lw]
        covered_ivs = []
        hits = []
        for bm in sorted_beams:
            ov, iv = collinear_projection_overlap(ws, we, bm["start"], bm["end"], lateral_tol=lat_tol, angle_tol_deg=ang_tol)
            if ov >= min_ov and iv is not None:
                covered_ivs.append(iv)
                hits.append((bm, ov))
        merged_cov = _merge_intervals(covered_ivs)
        covered_len = sum(b - a for a, b in merged_cov)
        cov_ratio = covered_len / max(Lw, 1.0)
        for bm, ov in hits:
            q_line = round(part_unit * max(0.5, h_story_m - _beam_depth_mm(bm) / 1000.0), 2)
            bid = str(bm.get("id") or "?")
            partition_loads.append({"wall_id": wid, "beam_id": bid, "overlap_mm": round(ov, 1), "q": q_line, "total_kn": round(q_line * ov / 1000.0, 2)})
            beam_load_map.setdefault(bid, []).append(q_line)
            beam_load_total_kn += q_line * ov / 1000.0
        w_rec = dict(w, id=wid, beam_coverage_ratio=round(cov_ratio, 3))
        if cov_ratio >= max_beam_ratio and allow_replace:
            w_rec["load_disposition"] = "replaced_by_beam"
            replaced_walls.append(w_rec)
        else:
            for a, b in _subtract_intervals(Lw, merged_cov):
                seg_m = (b - a) / 1000.0
                if seg_m <= 0.05:
                    continue
                mid_pt = [ws[0] + dw[0] * 0.5 * (a + b), ws[1] + dw[1] * 0.5 * (a + b)]
                host = _find_host_slab(mid_pt)
                if host is not None:
                    q_sl = part_unit * max(0.5, h_story_m - float(host.get("thickness") or 120.0) / 1000.0)
                    slab_equiv_kn[host["id"]] += q_sl * seg_m
            w_rec["load_disposition"] = "partial_beam_and_slab" if covered_len > 0 else "slab_equivalent_load"
            active_walls.append(w_rec)

    for bm in beams:
        qs = beam_load_map.get(str(bm.get("id") or ""))
        bm["partition_load_kn_m"] = round(sum(qs) if (qs and multi_mode == "sum") else (max(qs) if qs else 0.0), 2)

    col_xs = [float(c["center"][0]) for c in (columns or []) if c.get("center")]
    col_ys = [float(c["center"][1]) for c in (columns or []) if c.get("center")]
    core_bbox = (min(col_xs), min(col_ys), max(col_xs), max(col_ys)) if col_xs else None

    for s in slabs:
        if s.get("room_is_hole"):
            s["dead"], s["live"], s["room_usage"] = 0.0, 0.0, "洞口"
            continue
        area_m2 = max(float(s.get("area") or 0.0) / 1e6, 0.01)
        thk_mm = float(s.get("thickness") or 120.0)
        self_wt = gamma_c * (thk_mm / 1000.0)
        part_eq = slab_equiv_kn.get(s["id"], 0.0) / area_m2
        s["dead"] = round(self_wt + finish + ceiling + part_eq, 2)
        if s.get("is_stair"):
            s["live"], s["room_usage"] = float(room_live_map.get("楼梯间", 3.5)), "楼梯间"
        else:
            matched_rooms = []
            for rt in room_texts or []:
                pt = rt.get("point")
                txt = str(rt.get("text") or "")
                if pt and _point_in_poly(pt, s["polygon"]):
                    for kw, lv in room_live_map.items():
                        if kw in txt:
                            matched_rooms.append((float(lv), kw))
            if matched_rooms:
                matched_rooms.sort(key=lambda x: (-x[0], x[1]))
                s["live"], s["room_usage"] = matched_rooms[0]
            elif is_roof:
                s["live"], s["room_usage"] = float(room_live_map.get("屋面", 2.0)), "屋面"
            elif core_bbox and s.get("center") and (
                s["center"][0] < core_bbox[0] - 500 or s["center"][0] > core_bbox[2] + 500 or s["center"][1] < core_bbox[1] - 500 or s["center"][1] > core_bbox[3] + 500
            ):
                s["live"], s["room_usage"] = balcony_live, "阳台/外挑"
            else:
                s["live"], s["room_usage"] = default_live, "默认房间"
        s["partition_equiv_kpa"] = round(part_eq, 2)

    non_hole = [s for s in slabs if not s.get("room_is_hole")]
    return {
        "slabs": slabs,
        "beams": beams,
        "active_walls": active_walls,
        "replaced_walls": replaced_walls,
        "active_infill_walls": active_walls,
        "replaced_infill_walls": replaced_walls,
        "partition_loads": partition_loads,
        "load_summary": {
            "story_height_mm": round(float(story_height_mm), 1),
            "slab_area_m2": round(sum(float(s.get("area") or 0.0) for s in non_hole) / 1e6, 2),
            "non_hole_slab_count": len(non_hole),
            "stair_slab_count": sum(1 for s in non_hole if s.get("is_stair")),
            "partition_walls_total": len(sorted_walls),
            "partition_walls_replaced_by_beam": len(replaced_walls),
            "partition_walls_kept_on_slab": len(active_walls),
            "beam_load_count": len(beam_load_map),
            "beam_load_entries": len(partition_loads),
            "beam_load_total_kn": round(beam_load_total_kn, 2),
        },
    }


def validate_floor_loads(slabs: list[dict[str, Any]], load_config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = normalize_load_config(load_config)
    exp_stair = float(cfg["room_live_kpa"].get("楼梯间", 3.5))
    missing = []
    stair_bad = []
    non_hole_area = 0.0
    loaded_area = 0.0
    for s in slabs or []:
        if s.get("room_is_hole"):
            continue
        area = float(s.get("area") or 0.0)
        non_hole_area += area
        dead = float(s.get("dead") or 0.0)
        live = float(s.get("live") or 0.0)
        if dead <= 0.0 or live <= 0.0:
            missing.append(s.get("id", "?"))
        else:
            loaded_area += area
        if s.get("is_stair") and abs(live - exp_stair) > 0.05:
            stair_bad.append(s.get("id", "?"))
    area_ratio = (loaded_area / non_hole_area) if non_hole_area > 0 else 1.0
    errors = []
    if missing:
        errors.append(f"{len(missing)} non-hole slab(s) missing dead/live load.")
    if stair_bad:
        errors.append(f"{len(stair_bad)} stair slab(s) live != {exp_stair} kPa.")
    if non_hole_area > 0 and abs(area_ratio - 1.0) > 0.01:
        errors.append(f"Loaded slab area coverage {area_ratio:.3f} outside 1.00 +- 0.01.")
    return {
        "slabs_missing_loads": len(missing),
        "stair_live_mismatches": len(stair_bad),
        "loaded_slab_area_ratio": round(area_ratio, 4),
        "load_validation_errors": errors,
        "loads_passed": len(errors) == 0,
    }


def export_beam_loads_csv(partition_loads: list[dict[str, Any]], csv_path: str | Path) -> Path:
    out = Path(csv_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["wall_id", "beam_id", "overlap_mm", "q_kN_per_m", "total_kN"])
        for r in partition_loads or []:
            w.writerow([r.get("wall_id", ""), r.get("beam_id", ""), r.get("overlap_mm", 0.0), r.get("q", 0.0), r.get("total_kn", 0.0)])
    return out
