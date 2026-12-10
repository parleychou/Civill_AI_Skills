# -*- coding: utf-8 -*-
"""Structural gravity-load assignment engine: slab dead/live loads, partition-to-beam line loads,
partition-to-slab equivalent area loads, beam-vs-partition deduplication, load completeness validation,
and CSV export for YJK beam-load import.

Implements the specifications in SKILL-UPGRADE-LOADS.md (§2.1-§2.5, E3, E4, E5, E6, E7).
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

from geometry_utils import (
    dot,
    line_length,
    midpoint,
    normal_vector,
    normalize_direction,
    point_in_polygon,
    point_line_distance,
    round_point,
)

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
    "multi_wall_on_beam_mode": "max",  # "max" | "sum"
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


def collinear_projection_overlap(
    wall_start: list[float],
    wall_end: list[float],
    beam_start: list[float],
    beam_end: list[float],
    lateral_tol: float = 300.0,
    angle_tol_deg: float = 12.0,
) -> tuple[float, tuple[float, float] | None]:
    """Compute strict collinear projection overlap of a beam onto a partition wall segment [0, L_wall].

    Uses BOTH endpoints' perpendicular distances to the wall line (never midpoint distance) so
    walls that merely cross a beam orthogonally or obliquely are NEVER misclassified as beam-supported.
    """
    L_w = line_length(wall_start, wall_end)
    L_b = line_length(beam_start, beam_end)
    if L_w <= 1.0 or L_b <= 1.0:
        return 0.0, None
    dw = [(wall_end[0] - wall_start[0]) / L_w, (wall_end[1] - wall_start[1]) / L_w]
    db = [(beam_end[0] - beam_start[0]) / L_b, (beam_end[1] - beam_start[1]) / L_b]
    cos_min = math.cos(math.radians(angle_tol_deg))
    if abs(dw[0] * db[0] + dw[1] * db[1]) < cos_min:
        return 0.0, None

    # Both beam endpoints must stay within lateral_tol of the infinite wall line (or beam segment overlaps within tol)
    n_w = [-dw[1], dw[0]]
    p_bs = abs((beam_start[0] - wall_start[0]) * n_w[0] + (beam_start[1] - wall_start[1]) * n_w[1])
    p_be = abs((beam_end[0] - wall_start[0]) * n_w[0] + (beam_end[1] - wall_start[1]) * n_w[1])
    if p_bs > lateral_tol or p_be > lateral_tol:
        return 0.0, None

    t_bs = (beam_start[0] - wall_start[0]) * dw[0] + (beam_start[1] - wall_start[1]) * dw[1]
    t_be = (beam_end[0] - wall_start[0]) * dw[0] + (beam_end[1] - wall_start[1]) * dw[1]
    lo = max(0.0, min(t_bs, t_be))
    hi = min(L_w, max(t_bs, t_be))
    ov = max(0.0, hi - lo)
    if ov <= 0.0:
        return 0.0, None
    return ov, (lo, hi)


def _merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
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


def _subtract_intervals(total_len: float, covered: list[tuple[float, float]]) -> list[tuple[float, float]]:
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
    infill_walls: list[dict[str, Any]],
    room_texts: list[dict[str, Any]] | None = None,
    columns: list[dict[str, Any]] | None = None,
    shear_walls: list[dict[str, Any]] | None = None,
    story_height_mm: float = 3000.0,
    is_roof: bool = False,
    load_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assign slab dead/live loads, partition-to-beam line loads, and partition-to-slab equivalent area loads.

    Implements the 3-way collinear partition-vs-beam rule:
    - covered / L >= partition_beam_max_ratio (0.90): beam replaces partition wall (no duplicate wall kept,
      full partition line load q retained on covering beam(s)).
    - 0 < covered / L < 0.90: covered segments assign line load q to beam(s); uncovered remainder converts
      to equivalent area load q_eq added to the host slab's dead load.
    - covered == 0: entire wall converts to equivalent area load q_eq on the host slab's dead load.
    """
    cfg = normalize_load_config(load_config)
    gamma_c = float(cfg["concrete_unit_weight_kn_m3"])
    finish = float(cfg.get("roof_finish_kpa", 2.5)) if is_roof else float(cfg["finish_kpa"])
    ceiling = float(cfg["ceiling_kpa"])
    part_unit = float(cfg["partition_unit_kpa"])
    default_live = float(cfg["default_live_kpa"])
    balcony_live = float(cfg["balcony_live_kpa"])
    room_live_map: dict[str, float] = cfg["room_live_kpa"]
    max_beam_ratio = float(cfg["partition_beam_max_ratio"])
    lat_tol = float(cfg["beam_wall_lateral_tol_mm"])
    ang_tol = float(cfg["beam_wall_angle_tol_deg"])
    min_ov = float(cfg["min_overlap_mm"])
    allow_replace = bool(cfg["allow_beam_replacing_wall"])
    multi_mode = str(cfg.get("multi_wall_on_beam_mode") or "max").lower()
    h_story_m = max(0.5, float(story_height_mm) / 1000.0)

    # 1. Three-way partition wall vs beam classification
    partition_loads: list[dict[str, Any]] = []
    beam_load_map: dict[str, list[float]] = {}
    beam_load_total_kn = 0.0
    active_walls: list[dict[str, Any]] = []
    replaced_walls: list[dict[str, Any]] = []
    slab_equiv_kn: dict[str, float] = {s["id"]: 0.0 for s in slabs}
    slab_equiv_details: dict[str, list[dict[str, Any]]] = {s["id"]: [] for s in slabs}

    def _find_host_slab(pt: list[float]) -> dict[str, Any] | None:
        for s in slabs:
            if s.get("room_is_hole"):
                continue
            if point_in_polygon(pt, s["polygon"], include_boundary=True):
                return s
        return None

    # Filter out stray exterior architectural lines that lie completely outside the closed slab footprint
    slab_xs = [float(p[0]) for s in slabs for p in (s.get("polygon") or [])]
    slab_ys = [float(p[1]) for s in slabs for p in (s.get("polygon") or [])]
    slab_env = (min(slab_xs), min(slab_ys), max(slab_xs), max(slab_ys)) if slab_xs else None

    def _inside_structural_floor(ws, we) -> bool:
        if slab_env is None:
            return True
        m = midpoint(ws, we)
        if not (slab_env[0] - 250.0 <= m[0] <= slab_env[2] + 250.0 and slab_env[1] - 250.0 <= m[1] <= slab_env[3] + 250.0):
            return False
        if _find_host_slab(m) is not None:
            return True
        # Also keep walls running right along a perimeter beam/wall
        return any(
            collinear_projection_overlap(ws, we, bm["start"], bm["end"], lateral_tol=lat_tol, angle_tol_deg=ang_tol)[0] >= min_ov
            for bm in (beams or [])
        )

    sorted_walls = sorted(
        [w for w in (infill_walls or []) if _inside_structural_floor(w["start"], w["end"])],
        key=lambda w: (str(w.get("id") or ""), round(float(w["start"][0]), 1), round(float(w["start"][1]), 1)),
    )
    sorted_beams = sorted(
        list(beams or []),
        key=lambda b: (str(b.get("id") or ""), round(float(b["start"][0]), 1), round(float(b["start"][1]), 1)),
    )

    for w_idx, w in enumerate(sorted_walls, start=1):
        wid = str(w.get("id") or f"WALL-{w_idx:03d}")
        ws, we = w["start"], w["end"]
        Lw = line_length(ws, we)
        if Lw < 100.0:
            continue
        dw = [(we[0] - ws[0]) / Lw, (we[1] - ws[1]) / Lw]

        covered_intervals: list[tuple[float, float]] = []
        beam_hits: list[tuple[dict[str, Any], float, tuple[float, float]]] = []
        for bm in sorted_beams:
            ov, iv = collinear_projection_overlap(ws, we, bm["start"], bm["end"], lateral_tol=lat_tol, angle_tol_deg=ang_tol)
            if ov >= min_ov and iv is not None:
                covered_intervals.append(iv)
                beam_hits.append((bm, ov, iv))

        merged_cov = _merge_intervals(covered_intervals)
        covered_len = sum(b - a for a, b in merged_cov)
        cov_ratio = covered_len / max(Lw, 1.0)

        # Assign beam line loads for covered segments
        for bm, ov, iv in beam_hits:
            h_beam_m = _beam_depth_mm(bm) / 1000.0
            eff_h = max(0.5, h_story_m - h_beam_m)
            q_line = round(part_unit * eff_h, 2)
            bid = str(bm.get("id") or "?")
            partition_loads.append(
                {
                    "wall_id": wid,
                    "beam_id": bid,
                    "overlap_mm": round(ov, 1),
                    "q": q_line,
                    "total_kn": round(q_line * (ov / 1000.0), 2),
                }
            )
            beam_load_map.setdefault(bid, []).append(q_line)
            beam_load_total_kn += q_line * (ov / 1000.0)

        w_rec = dict(w)
        w_rec["id"] = wid
        w_rec["beam_coverage_ratio"] = round(cov_ratio, 3)

        if cov_ratio >= max_beam_ratio and allow_replace:
            w_rec["load_disposition"] = "replaced_by_beam"
            replaced_walls.append(w_rec)
        else:
            # Allocate uncovered portion(s) as equivalent area load onto host slab(s)
            rem_intervals = _subtract_intervals(Lw, merged_cov)
            for a, b in rem_intervals:
                seg_len_m = (b - a) / 1000.0
                if seg_len_m <= 0.05:
                    continue
                mid_t = 0.5 * (a + b)
                mid_pt = [ws[0] + dw[0] * mid_t, ws[1] + dw[1] * mid_t]
                host = _find_host_slab(mid_pt)
                if host is None:
                    continue
                h_slab_m = float(host.get("thickness") or 120.0) / 1000.0
                q_slab_line = part_unit * max(0.5, h_story_m - h_slab_m)
                slab_equiv_kn[host["id"]] += q_slab_line * seg_len_m
                slab_equiv_details[host["id"]].append(
                    {"wall_id": wid, "length_m": round(seg_len_m, 2), "q_line": round(q_slab_line, 2)}
                )
            w_rec["load_disposition"] = "partial_beam_and_slab" if covered_len > 0 else "slab_equivalent_load"
            active_walls.append(w_rec)

    # Attach aggregated partition line load onto each beam record
    for bm in beams:
        bid = str(bm.get("id") or "")
        qs = beam_load_map.get(bid)
        if qs:
            bm["partition_load_kn_m"] = round(sum(qs) if multi_mode == "sum" else max(qs), 2)
        else:
            bm["partition_load_kn_m"] = 0.0

    # 2. Compute core vertical-support bbox for balcony fallback heuristic
    core_xs, core_ys = [], []
    for c in columns or []:
        pt = c.get("center")
        if pt:
            core_xs.append(float(pt[0]))
            core_ys.append(float(pt[1]))
    for sw in shear_walls or []:
        for pt in (sw["start"], sw["end"]):
            core_xs.append(float(pt[0]))
            core_ys.append(float(pt[1]))
    core_bbox = (min(core_xs), min(core_ys), max(core_xs), max(core_ys)) if core_xs else None

    # 3. Assign Dead & Live loads onto EVERY slab
    for s in slabs:
        sid = s["id"]
        poly = s["polygon"]
        area_m2 = max(float(s.get("area") or 0.0) / 1e6, 0.01)
        thk_mm = float(s.get("thickness") or 120.0)
        if s.get("room_is_hole"):
            s["dead"] = 0.0
            s["live"] = 0.0
            s["self_weight_kpa"] = 0.0
            s["partition_equiv_kpa"] = 0.0
            s["room_usage"] = "洞口"
            s["load_source"] = "hole"
            continue

        self_wt = gamma_c * (thk_mm / 1000.0)
        part_eq = slab_equiv_kn.get(sid, 0.0) / area_m2
        dead = round(self_wt + finish + ceiling + part_eq, 2)

        # Room usage & live load priority: stair -> room text -> roof -> exterior balcony -> default
        live = default_live
        usage = "默认房间"
        source = "default"
        if s.get("is_stair"):
            live = float(room_live_map.get("楼梯间", 3.5))
            usage = "楼梯间"
            source = "stair_region"
        else:
            matched_rooms = []
            for rt in room_texts or []:
                pt = rt.get("point")
                txt = str(rt.get("text") or "")
                if pt and point_in_polygon(pt, poly, include_boundary=False):
                    for kw, lv in room_live_map.items():
                        if kw in txt:
                            matched_rooms.append((float(lv), kw))
            if matched_rooms:
                matched_rooms.sort(key=lambda x: (-x[0], x[1]))
                live, usage = matched_rooms[0]
                source = "room_text"
            elif is_roof:
                live = float(room_live_map.get("屋面", 2.0))
                usage = "屋面"
                source = "roof"
            elif core_bbox is not None:
                c = s.get("interior_point") or s.get("center")
                if c and (
                    c[0] < core_bbox[0] - 500.0
                    or c[0] > core_bbox[2] + 500.0
                    or c[1] < core_bbox[1] - 500.0
                    or c[1] > core_bbox[3] + 500.0
                ):
                    live = balcony_live
                    usage = "阳台/外挑"
                    source = "exterior_balcony_heuristic"

        s["dead"] = dead
        s["live"] = round(live, 2)
        s["self_weight_kpa"] = round(self_wt, 2)
        s["partition_equiv_kpa"] = round(part_eq, 2)
        s["room_usage"] = usage
        s["load_source"] = source

    non_hole_slabs = [s for s in slabs if not s.get("room_is_hole")]
    loaded_area_m2 = round(sum(float(s.get("area") or 0.0) for s in non_hole_slabs if float(s.get("dead") or 0.0) > 0 and float(s.get("live") or 0.0) > 0) / 1e6, 2)
    total_non_hole_area_m2 = round(sum(float(s.get("area") or 0.0) for s in non_hole_slabs) / 1e6, 2)
    loaded_beams = [bid for bid, qs in beam_load_map.items() if qs]

    load_summary = {
        "story_height_mm": round(float(story_height_mm), 1),
        "slab_area_m2": total_non_hole_area_m2,
        "loaded_slab_area_m2": loaded_area_m2,
        "non_hole_slab_count": len(non_hole_slabs),
        "stair_slab_count": sum(1 for s in non_hole_slabs if s.get("is_stair")),
        "slab_dead_range_kpa": (
            [min(s["dead"] for s in non_hole_slabs), max(s["dead"] for s in non_hole_slabs)] if non_hole_slabs else [0.0, 0.0]
        ),
        "slab_live_range_kpa": (
            [min(s["live"] for s in non_hole_slabs), max(s["live"] for s in non_hole_slabs)] if non_hole_slabs else [0.0, 0.0]
        ),
        "partition_walls_total": len(sorted_walls),
        "partition_walls_replaced_by_beam": len(replaced_walls),
        "partition_walls_kept_on_slab": len(active_walls),
        "beam_load_count": len(loaded_beams),
        "beam_load_entries": len(partition_loads),
        "beam_load_total_kn": round(beam_load_total_kn, 2),
    }

    return {
        "slabs": slabs,
        "beams": beams,
        "active_infill_walls": active_walls,
        "replaced_infill_walls": replaced_walls,
        "partition_loads": partition_loads,
        "load_summary": load_summary,
    }


def validate_floor_loads(
    slabs: list[dict[str, Any]],
    load_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate load completeness across every non-hole slab (SKILL-UPGRADE-LOADS.md §2.5)."""
    cfg = normalize_load_config(load_config)
    expected_stair_live = float(cfg["room_live_kpa"].get("楼梯间", 3.5))
    missing_loads = []
    stair_mismatches = []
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
            missing_loads.append(s.get("id", "?"))
        else:
            loaded_area += area
        if s.get("is_stair") and abs(live - expected_stair_live) > 0.05:
            stair_mismatches.append({"id": s.get("id", "?"), "live": live, "expected": expected_stair_live})

    area_ratio = (loaded_area / non_hole_area) if non_hole_area > 0 else 1.0
    errors = []
    if missing_loads:
        errors.append(f"{len(missing_loads)} non-hole slab(s) missing dead/live load: {missing_loads[:8]}")
    if stair_mismatches:
        errors.append(f"{len(stair_mismatches)} stair slab(s) have live != {expected_stair_live} kPa: {stair_mismatches[:5]}")
    if non_hole_area > 0 and abs(area_ratio - 1.0) > 0.01:
        errors.append(f"Loaded slab area coverage {area_ratio:.3f} outside 1.00 +- 0.01")

    return {
        "slabs_missing_loads": len(missing_loads),
        "stair_live_mismatches": len(stair_mismatches),
        "loaded_slab_area_ratio": round(area_ratio, 4),
        "load_validation_errors": errors,
        "loads_passed": len(errors) == 0,
    }


def export_beam_loads_csv(partition_loads: list[dict[str, Any]], csv_path: str | Path) -> Path:
    """Export beam partition line loads to CSV as the auditable trail.

    Loads are authored into the model directly (NSBeam.Load + DistributedLoad(Q));
    the CSV stays the import/audit path for YJK-side checks.
    """
    out = Path(csv_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["wall_id", "beam_id", "overlap_mm", "q_kN_per_m", "total_kN"])
        for row in partition_loads or []:
            writer.writerow(
                [
                    row.get("wall_id", ""),
                    row.get("beam_id", ""),
                    row.get("overlap_mm", 0.0),
                    row.get("q", 0.0),
                    row.get("total_kn", 0.0),
                ]
            )
    return out
