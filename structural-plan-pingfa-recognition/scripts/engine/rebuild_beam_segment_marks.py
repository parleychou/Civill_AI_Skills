from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict

from pingfa_config import get_manual_overrides, load_config, out_path
from pingfa_parser import normalize_cad_text, parse_beam_annotation

FIELDS = ["left_top_rebar", "right_top_rebar", "through_top_rebar", "bottom_rebar", "stirrup"]
ORIGINAL_LINE_DIST_LIMIT = 420.0
ORIGINAL_END_DIST_LIMIT = 2000.0


def is_pending(value: str | None) -> bool:
    text = (value or "").strip()
    return not text or text in {"待确认", "덤횅훰"}


def normalize_symbol_text(text: str) -> str:
    return normalize_cad_text(text).replace(" ", "")


def normalize_rebar_text(text: str) -> str:
    raw = normalize_symbol_text(text)
    if not raw:
        return ""
    if raw.startswith("(") and "Φ" in raw and not raw.upper().startswith("(Y"):
        return f"架立筋:{raw}"
    m = re.fullmatch(r"([^;]+)\+\(([^)]+)\)", raw)
    if m:
        return f"{m.group(1)} 架立筋:({m.group(2)})"
    return raw


def best_value(values: list[str]) -> str:
    cleaned = [normalize_rebar_text(v) for v in values if not is_pending(v)]
    if not cleaned:
        return ""
    counts = Counter(cleaned)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    return ranked[0][0]


def point_segment_distance(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float]) -> tuple[float, float]:
    px, py = point
    x1, y1 = start
    x2, y2 = end
    dx, dy = x2 - x1, y2 - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5, 0.0
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / denom))
    return ((px - (x1 + t * dx)) ** 2 + (py - (y1 + t * dy)) ** 2) ** 0.5, t


def _is_valid_in_situ_longitudinal(text: str) -> str:
    parsed = parse_beam_annotation(text)
    # 16G101-1 §4.2.4: Ignore additional stirrups (8Φ10(2)), side/torsion bars (G/N), haunch bars (Y), stirrups (@)
    if parsed["is_additional_stirrup"] or parsed["is_side_or_torsion"]:
        return ""
    if parsed["kind"] in {"stirrup", "haunch_bar", "beam_mark", "section_override", "elevation_diff"}:
        return ""
    norm = normalize_symbol_text(text)
    if not norm or "Φ" not in norm or "@" in norm or ";" in norm or "x" in norm.lower():
        return ""
    return normalize_rebar_text(norm)


def group_support_extents(group_centers: list[dict]) -> tuple[tuple[float, float], tuple[float, float]]:
    longest = max(
        group_centers,
        key=lambda c: (float(c["end"][0]) - float(c["start"][0])) ** 2 + (float(c["end"][1]) - float(c["start"][1])) ** 2,
    )
    dx = float(longest["end"][0]) - float(longest["start"][0])
    dy = float(longest["end"][1]) - float(longest["start"][1])
    pts = []
    for c in group_centers:
        pts.append(tuple(map(float, c["start"])))
        pts.append(tuple(map(float, c["end"])))
    if abs(dx) >= abs(dy):
        pts.sort(key=lambda p: (p[0], p[1]))
    else:
        pts.sort(key=lambda p: (p[1], p[0]))
    return pts[0], pts[-1]


def extract_group_original_support_rebars(items: list[dict], center_map: dict[str, dict], text_items: list[dict]) -> tuple[str, str]:
    group_centers = [center_map[it["segment_id"]] for it in items if it["segment_id"] in center_map]
    if not group_centers:
        return "", ""
    left_support, right_support = group_support_extents(group_centers)
    left_best: tuple[float, str] | None = None
    right_best: tuple[float, str] | None = None
    for ti in text_items:
        if ti.get("mark") or not ti.get("point"):
            continue
        value = _is_valid_in_situ_longitudinal(ti.get("cleaned") or ti.get("raw") or "")
        if not value:
            continue
        px, py = map(float, ti["point"])
        best_line_dist = min(
            point_segment_distance((px, py), tuple(map(float, c["start"])), tuple(map(float, c["end"])))[0]
            for c in group_centers
        )
        if best_line_dist > ORIGINAL_LINE_DIST_LIMIT:
            continue
        left_d = ((px - left_support[0]) ** 2 + (py - left_support[1]) ** 2) ** 0.5
        right_d = ((px - right_support[0]) ** 2 + (py - right_support[1]) ** 2) ** 0.5
        if min(left_d, right_d) > ORIGINAL_END_DIST_LIMIT:
            continue
        if left_d <= right_d:
            cand = (left_d + best_line_dist * 0.5, value)
            if left_best is None or cand[0] < left_best[0]:
                left_best = cand
        else:
            cand = (right_d + best_line_dist * 0.5, value)
            if right_best is None or cand[0] < right_best[0]:
                right_best = cand
    return (left_best[1] if left_best else "", right_best[1] if right_best else "")


def extract_segment_bottom_rebar(segment_id: str, center_map: dict[str, dict], text_items: list[dict]) -> str:
    center = center_map.get(segment_id)
    if not center:
        return ""
    start = tuple(map(float, center["start"]))
    end = tuple(map(float, center["end"]))
    best: tuple[float, str] | None = None
    for ti in text_items:
        if ti.get("mark") or not ti.get("point"):
            continue
        value = _is_valid_in_situ_longitudinal(ti.get("cleaned") or ti.get("raw") or "")
        if not value:
            continue
        px, py = map(float, ti["point"])
        line_dist, t = point_segment_distance((px, py), start, end)
        if line_dist > 520.0 or not (0.2 <= t <= 0.8):
            continue
        score = abs(t - 0.5) * 1200.0 + line_dist
        if best is None or score < best[0]:
            best = (score, value)
    return best[1] if best else ""


def structural_family(mark: str) -> str:
    m = re.match(r"([A-Za-z]+[0-9]+[A-Za-z]?)", (mark or "").strip(), re.IGNORECASE)
    return m.group(1) if m else (mark or "").strip()


def parse_mark_suffix(mark: str) -> tuple[str, int] | None:
    m = re.search(r"-(a1|b1|\d+)$", (mark or "").strip(), re.IGNORECASE)
    if not m:
        return None
    suffix = m.group(1).lower()
    if suffix == "a1":
        return ("a", 1)
    if suffix == "b1":
        return ("b", 1)
    return ("n", int(suffix))


def final_group_best(items: list[dict], field: str) -> str:
    vals = [str(it.get(field, "") or "").strip() for it in items if not is_pending(it.get(field))]
    return best_value(vals)


def parse_concentrated_longitudinal(text: str) -> dict[str, str]:
    cleaned = normalize_symbol_text(text)
    if "Φ" not in cleaned:
        return {"through_top_rebar": "", "bottom_rebar": ""}
    parts = cleaned.split(";", 1)
    top = parts[0].strip()
    bottom = parts[1].strip() if len(parts) > 1 else ""
    return {
        "through_top_rebar": normalize_rebar_text(top) if top else "",
        "bottom_rebar": normalize_rebar_text(bottom) if ("Φ" in bottom) else "",
    }


def score_longitudinal(text: str) -> tuple[int, int]:
    cleaned = normalize_symbol_text(text)
    score = 0
    if ";" in cleaned:
        score += 100
    if "+(" in cleaned:
        score += 40
    if cleaned.startswith("(") and "Φ" in cleaned:
        score += 25
    if "Φ" in cleaned:
        score += 15
    return score, len(cleaned)


def score_stirrup(text: str) -> tuple[int, int]:
    cleaned = normalize_symbol_text(text)
    score = 0
    if "/" in cleaned and "@" in cleaned:
        score += 40
    if "@" in cleaned:
        score += 20
    if "(" in cleaned and ")" in cleaned:
        score += 10
    return score, len(cleaned)


def build_family_text_base(text_data: dict) -> dict[str, dict]:
    grouped = defaultdict(list)
    for item in text_data.get("items", []):
        mark = (item.get("mark") or "").strip()
        if mark:
            grouped[mark].append(item)

    result: dict[str, dict] = {}
    for family_mark, items in grouped.items():
        best_section = None
        best_long = ""
        best_stirrup = ""
        best_side = ""
        for item in items:
            section = item.get("section")
            if section and not best_section:
                best_section = [int(section[0]), int(section[1])]
            # Also check inline multiline concentrated mark itself (single MText with all lines!)
            candidates = [{"cleaned": line} for line in str(item.get("raw") or "").replace("\\P", "\n").splitlines()]
            candidates.extend(item.get("leader_related_items") or [])
            for rel in candidates:
                cleaned = rel.get("cleaned") or ""
                parsed = parse_beam_annotation(cleaned)
                norm = normalize_symbol_text(cleaned)
                if parsed["is_additional_stirrup"]:
                    continue
                if parsed["is_side_or_torsion"]:
                    if not best_side or len(norm) > len(best_side):
                        best_side = norm
                    continue
                if "@" in norm and "Φ" in norm:
                    if score_stirrup(cleaned) > score_stirrup(best_stirrup):
                        best_stirrup = cleaned
                elif "Φ" in norm and not parsed["mark"]:
                    if score_longitudinal(cleaned) > score_longitudinal(best_long):
                        best_long = cleaned
        parsed_long = parse_concentrated_longitudinal(best_long) if best_long else {"through_top_rebar": "", "bottom_rebar": ""}
        result[family_mark] = {
            "section": best_section,
            "through_top_rebar": parsed_long["through_top_rebar"],
            "bottom_rebar": parsed_long["bottom_rebar"],
            "stirrup": normalize_rebar_text(best_stirrup),
            "side_or_torsion_rebar": best_side,
        }
    return result


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    span_json = out_path(cfg, "beam_span_rule_rebuild_result.json")
    text_json = out_path(cfg, "beam_texts_result.json")
    mark_json = out_path(cfg, "beam_segment_mark_result.json")
    centerline_json = out_path(cfg, "beam_centerline_result.json")

    span_data = json.loads(span_json.read_text(encoding="utf-8"))
    text_data = json.loads(text_json.read_text(encoding="utf-8"))
    old_data = json.loads(mark_json.read_text(encoding="utf-8")) if mark_json.exists() else {}
    centerline_data = json.loads(centerline_json.read_text(encoding="utf-8"))

    manual_rebar_overrides = get_manual_overrides(cfg, "beam_rebar")
    manual_section_overrides = get_manual_overrides(cfg, "beam_section")

    span_map = {item["segment_id"]: item for item in span_data.get("segments", [])}
    old_map = {item["segment_id"]: item for item in old_data.get("segment_marks", [])}
    center_map = {item["id"]: item for item in centerline_data.get("centerlines", [])}
    family_text_base = build_family_text_base(text_data)

    merged: list[dict] = []
    for seg_id, span_item in span_map.items():
        old = old_map.get(seg_id, {})
        family = span_item.get("family_mark", "") or structural_family(span_item.get("assigned_mark", ""))
        base = family_text_base.get(family, {})
        merged.append(
            {
                "segment_id": seg_id,
                "assigned_mark": span_item.get("assigned_mark", seg_id),
                "run_id": old.get("run_id", family),
                "left_top_rebar": old.get("left_top_rebar", ""),
                "right_top_rebar": old.get("right_top_rebar", ""),
                "through_top_rebar": old.get("through_top_rebar", "") or base.get("through_top_rebar", ""),
                "bottom_rebar": old.get("bottom_rebar", "") or base.get("bottom_rebar", ""),
                "stirrup": old.get("stirrup", "") or base.get("stirrup", ""),
                "side_or_torsion_rebar": base.get("side_or_torsion_rebar", ""),
                "has_original_top": bool(old.get("has_original_top")),
                "section": span_item.get("section") or base.get("section") or old.get("section", []),
            }
        )

    by_assigned = defaultdict(list)
    by_family = defaultdict(list)
    for item in merged:
        by_assigned[item["assigned_mark"]].append(item)
        by_family[structural_family(item["assigned_mark"])].append(item)

    updated = 0

    # Step 1: same-span multi-segment sharing + in-situ support top rebars
    for _assigned_mark, items in by_assigned.items():
        shared = {f: best_value([str(it.get(f, "")) for it in items]) for f in FIELDS}
        shared_has_orig = any(bool(it.get("has_original_top")) for it in items)
        shared_left = best_value([str(it.get("left_top_rebar", "")) for it in items])
        shared_right = best_value([str(it.get("right_top_rebar", "")) for it in items])
        g_left, g_right = extract_group_original_support_rebars(items, center_map, text_data.get("items", []))
        if g_left:
            shared_left = g_left
        if g_right:
            shared_right = g_right
        if g_left or g_right:
            shared_has_orig = True
        for it in items:
            for f in FIELDS:
                if is_pending(it.get(f)) and shared[f]:
                    it[f] = shared[f]
                    updated += 1
            if shared_left and it.get("left_top_rebar") != shared_left:
                it["left_top_rebar"] = shared_left
                updated += 1
            if shared_right and it.get("right_top_rebar") != shared_right:
                it["right_top_rebar"] = shared_right
                updated += 1
            if not it.get("has_original_top") and shared_has_orig and (shared_left or shared_right):
                it["has_original_top"] = True

    # Step 2: family-level concentrated through/bottom/stirrup inheritance
    for family_mark, items in by_family.items():
        base = family_text_base.get(family_mark, {})
        fam_known = {f: best_value([str(it.get(f, "")) for it in items]) for f in ("through_top_rebar", "bottom_rebar", "stirrup")}
        source = {f: base.get(f) or fam_known[f] for f in ("through_top_rebar", "bottom_rebar", "stirrup")}
        for it in items:
            for f in ("through_top_rebar", "bottom_rebar", "stirrup"):
                if is_pending(it.get(f)) and source[f]:
                    it[f] = source[f]
                    updated += 1

    # Step 3: symmetric intermediate support borrowing (16G101-1 §4.2.4.1(3), page_035.png)
    def borrow_adjacent(items_list: list[dict]) -> None:
        nonlocal updated
        by_asg = defaultdict(list)
        for it in items_list:
            by_asg[it["assigned_mark"]].append(it)
        fam_groups = defaultdict(dict)
        for am, its in by_asg.items():
            parsed = parse_mark_suffix(am)
            if parsed:
                fam_groups[structural_family(am)][am] = {"items": its, "parsed": parsed}
        for _fam, lmap in fam_groups.items():
            numeric = sorted((v["parsed"][1], lbl, v["items"]) for lbl, v in lmap.items() if v["parsed"][0] == "n")
            a_grp = next((v["items"] for v in lmap.values() if v["parsed"][0] == "a"), None)
            b_grp = next((v["items"] for v in lmap.values() if v["parsed"][0] == "b"), None)
            num_map = {n: its for n, _lbl, its in numeric}
            for n, _lbl, its in numeric:
                if not final_group_best(its, "left_top_rebar"):
                    src = None
                    if n == 1 and a_grp:
                        src = final_group_best(a_grp, "right_top_rebar") or final_group_best(a_grp, "left_top_rebar")
                    if not src and (n - 1) in num_map:
                        src = final_group_best(num_map[n - 1], "right_top_rebar") or final_group_best(num_map[n - 1], "left_top_rebar")
                    if src:
                        for it in its:
                            if is_pending(it.get("left_top_rebar")):
                                it["left_top_rebar"] = src
                                it["has_original_top"] = True
                                updated += 1
                if not final_group_best(its, "right_top_rebar"):
                    src = None
                    if (n + 1) in num_map:
                        src = final_group_best(num_map[n + 1], "left_top_rebar") or final_group_best(num_map[n + 1], "right_top_rebar")
                    if not src and b_grp:
                        src = final_group_best(b_grp, "left_top_rebar") or final_group_best(b_grp, "right_top_rebar")
                    if src:
                        for it in its:
                            if is_pending(it.get("right_top_rebar")):
                                it["right_top_rebar"] = src
                                it["has_original_top"] = True
                                updated += 1
            if a_grp and num_map.get(1):
                src = final_group_best(num_map[1], "left_top_rebar") or final_group_best(num_map[1], "right_top_rebar")
                if src:
                    for it in a_grp:
                        if is_pending(it.get("right_top_rebar")):
                            it["right_top_rebar"] = src
                            it["has_original_top"] = True
                            updated += 1
            if b_grp and numeric:
                src = final_group_best(num_map[numeric[-1][0]], "right_top_rebar") or final_group_best(num_map[numeric[-1][0]], "left_top_rebar")
                if src:
                    for it in b_grp:
                        if is_pending(it.get("left_top_rebar")):
                            it["left_top_rebar"] = src
                            it["has_original_top"] = True
                            updated += 1

    borrow_adjacent(merged)

    # Normalize direction & apply optional project-configured overrides
    for it in merged:
        center = center_map.get(it["segment_id"], {})
        if center.get("start") and center.get("end"):
            dx = float(center["end"][0]) - float(center["start"][0])
            dy = float(center["end"][1]) - float(center["start"][1])
            if (abs(dx) >= abs(dy) and dx < 0) or (abs(dx) < abs(dy) and dy < 0):
                it["left_top_rebar"], it["right_top_rebar"] = it["right_top_rebar"], it["left_top_rebar"]
        for f in FIELDS:
            it[f] = "待确认" if is_pending(it.get(f)) else normalize_rebar_text(str(it[f]))
        if is_pending(it.get("left_top_rebar")) and is_pending(it.get("right_top_rebar")):
            it["has_original_top"] = False
        ov = manual_rebar_overrides.get(it["assigned_mark"])
        if ov:
            it.update(ov)
            it["has_original_top"] = True
        sec_ov = manual_section_overrides.get(it["assigned_mark"])
        if sec_ov:
            it["section"] = list(sec_ov)

    borrow_adjacent(merged)

    # Step 5: support side fallback to through-top per 16G101-1
    for it in merged:
        through = str(it.get("through_top_rebar", "") or "").strip()
        if through and not is_pending(through):
            if is_pending(it.get("left_top_rebar")):
                it["left_top_rebar"] = through
                updated += 1
            if is_pending(it.get("right_top_rebar")):
                it["right_top_rebar"] = through
                updated += 1

    # Step 6: in-situ midspan bottom rebar overrides concentrated bottom
    for it in merged:
        bottom = extract_segment_bottom_rebar(it["segment_id"], center_map, text_data.get("items", []))
        if bottom and it.get("bottom_rebar") != bottom:
            it["bottom_rebar"] = bottom
            updated += 1

    # Re-apply explicit config overrides last
    for it in merged:
        ov = manual_rebar_overrides.get(it["assigned_mark"])
        if ov:
            it.update(ov)
        sec_ov = manual_section_overrides.get(it["assigned_mark"])
        if sec_ov:
            it["section"] = list(sec_ov)

    merged.sort(key=lambda x: x["segment_id"])
    out = {
        "document": span_data.get("document", old_data.get("document", "")),
        "segment_count": len(merged),
        "segment_marks": merged,
    }
    mark_json.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"segment_count": len(merged), "updated_fields": updated, "json": str(mark_json)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
