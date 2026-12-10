from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import dataclass

from pingfa_config import get_manual_overrides, load_config, out_path
from pingfa_parser import classify_beam_role


@dataclass
class Segment:
    id: str
    start: tuple[float, float]
    end: tuple[float, float]
    width: float
    angle_deg: float
    orientation: str

    @property
    def midpoint(self) -> tuple[float, float]:
        return ((self.start[0] + self.end[0]) / 2.0, (self.start[1] + self.end[1]) / 2.0)


def angle_gap_deg(a: float, b: float) -> float:
    diff = abs((a - b) % 180.0)
    return min(diff, abs(180.0 - diff))


def point_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def midpoint(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)


def project_point(point: tuple[float, float], angle_deg: float) -> float:
    rad = math.radians(angle_deg)
    return point[0] * math.cos(rad) + point[1] * math.sin(rad)


def ordering_value(seg: Segment, angle_deg: float) -> float:
    rad = math.radians(angle_deg % 180.0)
    ux = math.cos(rad)
    uy = math.sin(rad)
    if abs(ux) >= abs(uy):
        if ux < 0:
            ux, uy = -ux, -uy
    else:
        if uy < 0:
            ux, uy = -ux, -uy
    mx, my = seg.midpoint
    return mx * ux + my * uy


def sort_segment_ids(seg_ids: list[str], segments: dict[str, Segment], angle_deg: float) -> list[str]:
    return sorted(seg_ids, key=lambda sid: (ordering_value(segments[sid], angle_deg), sid))


def parse_span_descriptor(span_text: str) -> tuple[int, int]:
    m = re.match(r"^\s*(\d+)\s*([abAB]?)\s*$", str(span_text or ""))
    if not m:
        return 1, 0
    normal = int(m.group(1))
    flag = m.group(2).lower()
    cantilever = 1 if flag == "a" else 2 if flag == "b" else 0
    return normal, cantilever


def structural_mark(mark: str) -> bool:
    return bool(re.match(r"^(JZLg|JZL|WKL|KBL|KZL|TZL|KL|XL|LL|Lg|L)\d+", str(mark or "").strip(), re.IGNORECASE))


def load_segments(cfg: dict) -> dict[str, Segment]:
    data = json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8"))
    result: dict[str, Segment] = {}
    for item in data.get("centerlines", []):
        result[item["id"]] = Segment(
            id=item["id"],
            start=(float(item["start"][0]), float(item["start"][1])),
            end=(float(item["end"][0]), float(item["end"][1])),
            width=float(item["width"]),
            angle_deg=float(item["angle_deg"]),
            orientation=str(item["orientation"]),
        )
    return result


def load_columns(cfg: dict) -> list[dict]:
    data = json.loads(out_path(cfg, "column_index_for_beams.json").read_text(encoding="utf-8"))
    return list(data.get("columns", []))


def load_mark_items(cfg: dict) -> list[dict]:
    data = json.loads(out_path(cfg, "beam_texts_result.json").read_text(encoding="utf-8"))
    return [item for item in data.get("items", []) if item.get("mark") and item.get("leader_target")]


def point_in_bbox(pt: tuple[float, float], bbox: list[float], pad: float = 420.0) -> bool:
    return bbox[0] - pad <= pt[0] <= bbox[2] + pad and bbox[1] - pad <= pt[1] <= bbox[3] + pad


def endpoint_columns(seg: Segment, columns: list[dict]) -> dict[str, set[str]]:
    result = {"start": set(), "end": set()}
    for side, pt in (("start", seg.start), ("end", seg.end)):
        for col in columns:
            bbox = col.get("bbox") or []
            if len(bbox) == 4 and point_in_bbox(pt, bbox):
                result[side].add(col.get("id", ""))
    return result


# width (b) -> every h declared for that width on this floor (from concentrated marks).
# A single number is wrong here: b=300 legitimately covers 550/700/750, so taking the maximum
# made every 300-wide 十字梁 look "deeper" than its neighbour and split the span.
_WIDTH_TO_HS: dict[int, set[float]] = {}
DEPTH_SUPPORT_TOL = 50.0


def load_width_to_height(mark_items: list[dict]) -> None:
    global _WIDTH_TO_HS
    table: dict[int, set[float]] = {}
    for item in mark_items:
        section = item.get("section") or []
        if len(section) >= 2 and section[1]:
            key = int(round(float(section[0])))
            table.setdefault(key, set()).add(float(section[1]))
    _WIDTH_TO_HS = table


def depth_of(seg: Segment) -> float | None:
    hs = _WIDTH_TO_HS.get(int(round(seg.width))) or set()
    if len(hs) == 1:
        return next(iter(hs))
    return None


# 集中标注 that points at a segment (segment_id -> [b, h]); 原位标注 wins over it.
_MARK_SECTION: dict[str, list[int]] = {}
SECTION_WIDTH_TOL = 50.0


def load_mark_sections(mark_items: list[dict]) -> None:
    global _MARK_SECTION
    table: dict[str, list[int]] = {}
    for item in mark_items:
        section = item.get("section") or []
        sid = (item.get("leader_target") or {}).get("segment_id")
        if sid and len(section) >= 2 and section[0] and section[1] and sid not in table:
            table[sid] = [int(section[0]), int(section[1])]
    _MARK_SECTION = table


def segment_section(seg: Segment, fallback_h: float | None = None) -> tuple[float, float] | None:
    """Real (b, h) of one drawn segment: 原位标注 > 集中标注 > run section > width table."""
    sec = _INSITU_SECTION.get(seg.id) or _MARK_SECTION.get(seg.id)
    if sec and len(sec) >= 2 and sec[0] and sec[1]:
        return float(sec[0]), float(sec[1])
    h = fallback_h if fallback_h else depth_of(seg)
    if h:
        return float(seg.width), float(h)
    return None


def crossing_is_support(point: tuple[float, float], current: Segment, segments: dict[str, Segment],
                        current_h: float | None,
                        perp_tol: float = 420.0, angle_tol: float = 20.0) -> bool:
    """Does a beam crossing `current` near `point` really end its span?

    16G101 for 十字梁 / 井字梁: two beams of the same depth are mutually supported, so neither
    one ends the other's span. Only a beam that is clearly *deeper* than the beam being read
    acts as a support. Width alone is only a last-resort hint when the crossing beam's depth
    cannot be resolved at all.
    """
    for other in segments.values():
        if other.id == current.id:
            continue
        if angle_gap_deg(other.angle_deg, current.angle_deg) < angle_tol:
            continue
        if not beam_reaches_point(point, other, perp_tol):
            continue
        other_sec = segment_section(other)
        if other_sec and current_h:
            if other_sec[1] - current_h >= DEPTH_SUPPORT_TOL:
                return True
            continue
        hs = _WIDTH_TO_HS.get(int(round(other.width))) or set()
        if hs and current_h:
            if all(h - current_h >= DEPTH_SUPPORT_TOL for h in hs):
                return True
            continue
        if other.width - current.width >= SECTION_WIDTH_TOL:
            return True
    return False


def joint_has_column(point: tuple[float, float], columns: list[dict]) -> bool:
    for col in columns:
        bbox = col.get("bbox") or []
        if len(bbox) == 4 and point_in_bbox(point, bbox):
            return True
    return False


def share_main_support(seg_a: Segment, seg_b: Segment, columns: list[dict]) -> bool:
    cols_a = endpoint_columns(seg_a, columns)
    cols_b = endpoint_columns(seg_b, columns)
    for sa in ("start", "end"):
        for sb in ("start", "end"):
            if cols_a[sa] and cols_b[sb] and (cols_a[sa] & cols_b[sb]):
                return True
    return False


def share_secondary_support(seg_a: Segment, seg_b: Segment, tol: float = 100.0) -> bool:
    for pa in (seg_a.start, seg_a.end):
        for pb in (seg_b.start, seg_b.end):
            if point_distance(pa, pb) <= tol:
                return True
    return False


def closest_endpoint_pair(seg_a: Segment, seg_b: Segment) -> tuple[tuple[float, float], tuple[float, float], float]:
    best = (seg_a.start, seg_b.start, point_distance(seg_a.start, seg_b.start))
    for pa in (seg_a.start, seg_a.end):
        for pb in (seg_b.start, seg_b.end):
            gap = point_distance(pa, pb)
            if gap < best[2]:
                best = (pa, pb, gap)
    return best


def point_to_segment_distance(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float]) -> tuple[float, float]:
    x, y = point
    x1, y1 = start
    x2, y2 = end
    dx, dy = x2 - x1, y2 - y1
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-9:
        return point_distance(point, start), 0.0
    t = ((x - x1) * dx + (y - y1) * dy) / seg_len_sq
    return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)), t


def beam_reaches_point(point: tuple[float, float], other: Segment, tol: float) -> bool:
    """Does `other` really pass through (or end at) `point`?

    `point_to_segment_distance` measures against the *infinite line*, so a beam that merely
    points at the joint from far away would look like a crossing. A support must actually
    reach the joint: the projection parameter has to stay inside the drawn segment.
    """
    dist, t = point_to_segment_distance(point, other.start, other.end)
    return -0.05 <= t <= 1.05 and dist <= tol


def point_hits_main_support(point: tuple[float, float], main_segments: list[Segment]) -> bool:
    for seg in main_segments:
        dist, t = point_to_segment_distance(point, seg.start, seg.end)
        if -0.1 <= t <= 1.1 and dist <= seg.width / 2.0 + 120.0:
            return True
    return False


def nearest_main_segment_id(point: tuple[float, float], main_segments: list[Segment]) -> str:
    best_id = ""
    best_score = None
    for seg in main_segments:
        dist, t = point_to_segment_distance(point, seg.start, seg.end)
        if not (-0.15 <= t <= 1.15):
            continue
        if dist > seg.width / 2.0 + 450.0:
            continue
        score = (dist, min(point_distance(point, seg.start), point_distance(point, seg.end)))
        if best_score is None or score < best_score:
            best_score = score
            best_id = seg.id
    return best_id


def secondary_main_signature(seg: Segment, main_segments: list[Segment]) -> tuple[str, str]:
    a = nearest_main_segment_id(seg.start, main_segments)
    b = nearest_main_segment_id(seg.end, main_segments)
    pair = sorted([x for x in (a, b) if x])
    if len(pair) == 2:
        return pair[0], pair[1]
    if len(pair) == 1:
        return pair[0], ""
    return "", ""


def share_cross_same_span(seg_a: Segment, seg_b: Segment, main_segments: list[Segment]) -> bool:
    pt_a, pt_b, gap = closest_endpoint_pair(seg_a, seg_b)
    if gap > max(seg_a.width, seg_b.width) + 180.0:
        return False
    return not point_hits_main_support(midpoint(pt_a, pt_b), main_segments)


def share_same_main_support_pair(seg_a: Segment, seg_b: Segment, main_segments: list[Segment]) -> bool:
    sig_a = secondary_main_signature(seg_a, main_segments)
    sig_b = secondary_main_signature(seg_b, main_segments)
    return bool(all(sig_a) and all(sig_b) and sig_a == sig_b)


BENT_CONTINUOUS_ANGLE_TOL = 15.0
BENT_CONTINUOUS_GAP_TOL = 300.0


def share_bent_continuous(seg_a: Segment, seg_b: Segment,
                          angle_tol: float = BENT_CONTINUOUS_ANGLE_TOL,
                          gap_tol: float = BENT_CONTINUOUS_GAP_TOL) -> bool:
    """折线连续梁：端点相接、夹角 < 15° 的两段属于同一根梁。

    16G101 的折线梁（斜梁、折角梁）在折点处不断开编号：只要两侧没有各自的集中标注，
    它们就是同一根连续梁，跨仍按折点处的支座划分。`share_secondary_chain` 只认 10° 以内
    的微偏，10°~15° 的折线段因此被漏掉。
    """
    if angle_gap_deg(seg_a.angle_deg, seg_b.angle_deg) > angle_tol:
        return False
    _, _, gap = closest_endpoint_pair(seg_a, seg_b)
    return gap <= max(seg_a.width, seg_b.width) + gap_tol


def share_secondary_chain(seg_a: Segment, seg_b: Segment) -> bool:
    if angle_gap_deg(seg_a.angle_deg, seg_b.angle_deg) > 10.0:
        return False
    _, _, gap = closest_endpoint_pair(seg_a, seg_b)
    return gap <= max(seg_a.width, seg_b.width) + 220.0


def share_partial_main_support_signature(seg_a: Segment, seg_b: Segment, main_segments: list[Segment]) -> bool:
    sig_a = {item for item in secondary_main_signature(seg_a, main_segments) if item}
    sig_b = {item for item in secondary_main_signature(seg_b, main_segments) if item}
    return bool(sig_a and sig_b and (sig_a & sig_b))


def share_secondary_cantilever_extension(seg_a: Segment, seg_b: Segment, main_segments: list[Segment]) -> bool:
    if angle_gap_deg(seg_a.angle_deg, seg_b.angle_deg) > 35.0:
        return False
    _, _, gap = closest_endpoint_pair(seg_a, seg_b)
    if gap > max(seg_a.width, seg_b.width) + 520.0:
        return False
    return share_partial_main_support_signature(seg_a, seg_b, main_segments)


def nearest_endpoint_gap(seg_a: Segment, seg_b: Segment) -> float:
    return min(point_distance(pa, pb) for pa in (seg_a.start, seg_a.end) for pb in (seg_b.start, seg_b.end))


def family_segments(
    start_seg_id: str,
    role: str,
    width: float,
    angle_deg: float,
    segments: dict[str, Segment],
    columns: list[dict],
    blocked: set[str],
    main_segments: list[Segment] | None = None,
    angle_tol_override: float | None = None,
    marked_targets: set[str] | None = None,
) -> list[str]:
    accepted: list[str] = []
    queue = [start_seg_id]
    seen: set[str] = set()
    angle_tol = angle_tol_override if angle_tol_override is not None else (25.0 if role == "main" else 15.0)
    width_tol = 80.0
    main_segments = main_segments or []
    # a segment carrying its own concentrated mark is its own beam and may never be absorbed
    # into a neighbour just because the two happen to meet at a shallow angle
    marked_targets = marked_targets or set()
    while queue:
        seg_id = queue.pop(0)
        if seg_id in seen or seg_id in blocked:
            continue
        seen.add(seg_id)
        seg = segments[seg_id]
        if abs(seg.width - width) > width_tol or angle_gap_deg(seg.angle_deg, angle_deg) > angle_tol:
            continue
        accepted.append(seg_id)
        for other_id, other in segments.items():
            if other_id in seen or other_id in blocked:
                continue
            if abs(other.width - width) > width_tol:
                continue
            bent = (
                other_id not in marked_targets
                and share_bent_continuous(seg, other)
            )
            if angle_gap_deg(other.angle_deg, angle_deg) > angle_tol and not bent:
                continue
            if role == "main":
                shares = share_main_support(seg, other, columns) or bent
            else:
                shares = (
                    share_secondary_support(seg, other)
                    or share_cross_same_span(seg, other, main_segments)
                    or share_same_main_support_pair(seg, other, main_segments)
                    or share_secondary_chain(seg, other)
                    or bent
                )
            if shares:
                queue.append(other_id)
    return sort_segment_ids(accepted, segments, angle_deg)


def joint_ends_span(prev: Segment, current: Segment, segments: dict[str, Segment],
                    columns: list[dict], run_h: float | None = None) -> bool:
    """Is the joint shared by these two collinear segments a genuine support?

    A column always is. A crossing beam only is when it is deeper than the beam being read --
    two beams of the same depth are mutually supported (十字梁 / 井字梁) and the span runs
    straight through the crossing. Two sides drawn with different sections are different
    beams, so the joint also ends the span there.
    """
    pa, pb, _gap = closest_endpoint_pair(prev, current)
    joint = midpoint(pa, pb)
    if joint_has_column(joint, columns):
        return True
    prev_sec = segment_section(prev, run_h)
    curr_sec = segment_section(current, run_h)
    if prev_sec and curr_sec:
        if (abs(prev_sec[0] - curr_sec[0]) >= SECTION_WIDTH_TOL
                or abs(prev_sec[1] - curr_sec[1]) >= DEPTH_SUPPORT_TOL):
            return True
    prev_h = prev_sec[1] if prev_sec else None
    curr_h = curr_sec[1] if curr_sec else None
    if crossing_is_support(joint, current, segments, prev_h):
        return True
    if crossing_is_support(joint, current, segments, curr_h):
        return True
    return False


def axis_offset_gap(seg_a: Segment, seg_b: Segment) -> float:
    """Perpendicular distance between the axes of two (roughly parallel) segments."""
    rad = math.radians(seg_a.angle_deg % 180.0)
    nx, ny = -math.sin(rad), math.cos(rad)
    da = (seg_a.start[0] + seg_a.end[0]) / 2.0 * nx + (seg_a.start[1] + seg_a.end[1]) / 2.0 * ny
    db = (seg_b.start[0] + seg_b.end[0]) / 2.0 * nx + (seg_b.start[1] + seg_b.end[1]) / 2.0 * ny
    return abs(da - db)


def cluster_collinear_lines(ordered_ids: list[str], segments: dict[str, Segment], angle_deg: float,
                            offset_tol: float = 1000.0, angle_tol: float = 6.0) -> list[list[str]]:
    """Split a family into physical beam lines.

    The same mark is often used on two parallel beams (e.g. L7 drawn twice 2.8 m apart, L10
    twice 2.7 m apart). Those are different beams and each line gets its own run. Only a
    clearly parallel copy starts a new line: bent beams (angle gap > angle_tol) and small
    anchoring offsets stay on the same line.
    """
    lines: list[list[str]] = []
    for sid in ordered_ids:
        seg = segments[sid]
        bent_line = None
        first_line = None
        for line in lines:
            refs = [segments[other] for other in line]
            if any(angle_gap_deg(seg.angle_deg, r.angle_deg) <= angle_tol for r in refs):
                if all(axis_offset_gap(seg, r) > offset_tol
                       for r in refs if angle_gap_deg(seg.angle_deg, r.angle_deg) <= angle_tol):
                    continue  # a parallel copy far away -> another beam
            if first_line is None:
                first_line = line
            # a bent piece (折线连续梁) joins the line it physically continues
            if bent_line is None and any(share_bent_continuous(seg, r) for r in refs):
                bent_line = line
        chosen = bent_line or first_line
        if chosen is not None:
            chosen.append(sid)
        else:
            lines.append([sid])
    for line in lines:
        line.sort(key=lambda sid: (ordering_value(segments[sid], angle_deg), sid))
    lines.sort(key=lambda line: (ordering_value(segments[line[0]], angle_deg), line[0]))
    return lines


def joint_is_hard(prev: Segment, current: Segment, segments: dict[str, Segment], columns: list[dict],
                  main_ids: set[str], run_h: float | None = None) -> bool:
    """A joint that may never be merged back: column, section change, or a main beam crossing."""
    pa, pb, _gap = closest_endpoint_pair(prev, current)
    joint = midpoint(pa, pb)
    if joint_has_column(joint, columns):
        return True
    prev_sec = segment_section(prev, run_h)
    curr_sec = segment_section(current, run_h)
    if prev_sec and curr_sec:
        if (abs(prev_sec[0] - curr_sec[0]) >= SECTION_WIDTH_TOL
                or abs(prev_sec[1] - curr_sec[1]) >= DEPTH_SUPPORT_TOL):
            return True
    for other in segments.values():
        if other.id in (prev.id, current.id) or other.id not in main_ids:
            continue
        if angle_gap_deg(other.angle_deg, current.angle_deg) < 20.0:
            continue
        if beam_reaches_point(joint, other, 420.0):
            return True
    return False


def joint_soft_score(prev: Segment, current: Segment, segments: dict[str, Segment],
                     run_h: float | None = None) -> float:
    """How much deeper the crossing secondary beam is -- smaller means safer to merge."""
    pa, pb, _gap = closest_endpoint_pair(prev, current)
    joint = midpoint(pa, pb)
    side_hs = [sec[1] for sec in (segment_section(prev, run_h), segment_section(current, run_h)) if sec]
    score = 0.0
    for other in segments.values():
        if other.id in (prev.id, current.id):
            continue
        if angle_gap_deg(other.angle_deg, current.angle_deg) < 20.0:
            continue
        if not beam_reaches_point(joint, other, 420.0):
            continue
        other_sec = segment_section(other)
        if not other_sec:
            continue
        for h in side_hs:
            score = max(score, other_sec[1] - h)
    return score


def merge_weak_joints_to_expected(span_groups: list[list[str]], segments: dict[str, Segment],
                                  columns: list[dict], main_ids: set[str], run_h: float | None,
                                  expected_groups: int) -> list[list[str]]:
    """Bring the span count down to the declared (n) by merging the weakest joints only.

    Never drops a segment: a joint that is a column, a section change or a main-beam crossing
    is hard and stays; only crossings with a deeper *secondary* beam may be merged, weakest
    first, and only as far as the concentrated mark declares.
    """
    groups = [list(g) for g in span_groups]
    while len(groups) > expected_groups:
        best_idx = None
        best_score = None
        for idx in range(len(groups) - 1):
            prev = segments[groups[idx][-1]]
            current = segments[groups[idx + 1][0]]
            if joint_is_hard(prev, current, segments, columns, main_ids, run_h):
                continue
            score = joint_soft_score(prev, current, segments, run_h)
            if best_score is None or score < best_score:
                best_score = score
                best_idx = idx
        if best_idx is None:
            break
        groups[best_idx] = groups[best_idx] + groups[best_idx + 1]
        del groups[best_idx + 1]
    return groups


def split_same_span_groups(
    ordered_ids: list[str],
    segments: dict[str, Segment],
    role: str,
    columns: list[dict],
    main_segments: list[Segment] | None = None,
    current_h: float | None = None,
) -> list[list[str]]:
    """Split a family run into spans.

    Two collinear segments that touch belong to one span unless the joint between them is a
    real support (column, deeper crossing beam, or a section change) -- see joint_ends_span.
    """
    if not ordered_ids:
        return []
    main_segments = main_segments or []
    groups: list[list[str]] = [[ordered_ids[0]]]
    for seg_id in ordered_ids[1:]:
        current = segments[seg_id]
        prev = segments[groups[-1][-1]]
        gap = nearest_endpoint_gap(prev, current)
        same_line = angle_gap_deg(prev.angle_deg, current.angle_deg) <= 10.0
        touching = same_line and gap <= max(prev.width, current.width) + 160.0
        if not touching and share_bent_continuous(prev, current):
            # 折线连续梁：the bend itself is not a support, let joint_ends_span decide
            touching = True
        if role == "main" and share_main_support(prev, current, columns):
            groups.append([seg_id])
            continue
        if touching and not joint_ends_span(prev, current, segments, columns, current_h):
            groups[-1].append(seg_id)
        else:
            groups.append([seg_id])
    return groups


def support_signature_span_groups(
    ordered_ids: list[str],
    segments: dict[str, Segment],
    expected_groups: int,
    main_segments: list[Segment] | None = None,
) -> list[list[str]] | None:
    if expected_groups <= 1 or len(ordered_ids) <= expected_groups:
        return None
    main_segments = main_segments or []
    seq: list[str] = []
    for seg_id in ordered_ids:
        sig = secondary_main_signature(segments[seg_id], main_segments)
        key = "|".join([item for item in sig if item])
        if not key:
            return None
        seq.append(key)
    unique_seq: list[str] = []
    for key in seq:
        if not unique_seq or unique_seq[-1] != key:
            unique_seq.append(key)
    if len(unique_seq) != expected_groups + 1:
        return None
    groups: list[list[str]] = []
    start = 0
    for next_key in unique_seq[1:]:
        end = next((idx for idx in range(start, len(seq)) if seq[idx] == next_key), None)
        if end is None or end < start:
            return None
        groups.append(ordered_ids[start : end + 1])
        start = end + 1
    if start != len(ordered_ids) or len(groups) != expected_groups:
        return None
    return groups


def label_sequence(mark: str, span_text: str, group_count: int) -> list[str]:
    normal, cantilever = parse_span_descriptor(span_text)
    labels: list[str] = []
    if cantilever >= 1:
        labels.append(f"{mark}-a1")
    for i in range(1, normal + 1):
        labels.append(f"{mark}-{i}")
    if cantilever >= 2:
        labels.append(f"{mark}-b1")
    if not labels:
        labels = [mark]
    while len(labels) < group_count:
        labels.append(f"{mark}-{len(labels) + 1}")
    return labels[:group_count]


def trim_span_groups_around_anchor(
    span_groups: list[list[str]],
    target_seg_id: str,
    expected_group_count: int,
    prefer_anchor_as_start: bool = False,
) -> list[list[str]]:
    if expected_group_count <= 0 or len(span_groups) <= expected_group_count:
        return span_groups
    anchor_idx = next((i for i, group in enumerate(span_groups) if target_seg_id in group), None)
    if anchor_idx is None:
        return span_groups[:expected_group_count]
    if prefer_anchor_as_start:
        start = min(anchor_idx, len(span_groups) - expected_group_count)
        return span_groups[start : start + expected_group_count]
    best = None
    best_score = None
    for start in range(0, len(span_groups) - expected_group_count + 1):
        end = start + expected_group_count - 1
        if not (start <= anchor_idx <= end):
            continue
        center = (start + end) / 2.0
        score = (abs(anchor_idx - center), abs(start - anchor_idx))
        if best_score is None or score < best_score:
            best_score = score
            best = (start, end)
    return span_groups[best[0] : best[1] + 1] if best is not None else span_groups


def trim_span_groups_anchor_forward(span_groups: list[list[str]], target_seg_id: str, expected_group_count: int) -> list[list[str]]:
    if expected_group_count <= 0 or len(span_groups) <= expected_group_count:
        return span_groups
    anchor_idx = next((i for i, group in enumerate(span_groups) if target_seg_id in group), None)
    if anchor_idx is None:
        return span_groups[:expected_group_count]
    if anchor_idx + expected_group_count <= len(span_groups):
        return span_groups[anchor_idx : anchor_idx + expected_group_count]
    return span_groups[max(0, len(span_groups) - expected_group_count) :]


def trim_span_groups_tail(span_groups: list[list[str]], expected_group_count: int) -> list[list[str]]:
    if expected_group_count <= 0 or len(span_groups) <= expected_group_count:
        return span_groups
    return span_groups[max(0, len(span_groups) - expected_group_count) :]


def merge_terminal_singletons_for_expected_count(
    span_groups: list[list[str]],
    target_seg_id: str,
    expected_group_count: int,
) -> list[list[str]]:
    if len(span_groups) != expected_group_count + 1:
        return span_groups
    if not any(target_seg_id in g for g in span_groups):
        return span_groups
    candidates: list[list[list[str]]] = []
    if len(span_groups) >= 2 and len(span_groups[0]) == 1:
        merged = [list(g) for g in span_groups]
        merged[1] = merged[0] + merged[1]
        candidates.append(merged[1:])
    if len(span_groups) >= 2 and len(span_groups[-1]) == 1:
        merged = [list(g) for g in span_groups]
        merged[-2] = merged[-2] + merged[-1]
        candidates.append(merged[:-1])
    if not candidates:
        return span_groups
    best_groups = None
    best_score = None
    for groups in candidates:
        new_anchor = next((i for i, g in enumerate(groups) if target_seg_id in g), None)
        if new_anchor is None:
            continue
        center = (len(groups) - 1) / 2.0
        size_var = sum(abs(len(g) - 2) for g in groups)
        score = (abs(new_anchor - center), size_var, new_anchor)
        if best_score is None or score < best_score:
            best_score = score
            best_groups = groups
    return best_groups or span_groups


# Section annotations bound by the `insitu` stage (segment_id -> [b, h]). When present it
# is authoritative: the stage already proved, per annotation, which span it belongs to.
_INSITU_SECTION: dict[str, list[int]] = {}
_SECTION_TEXT = re.compile(r"^(\d{3,4})\s*[x×]\s*(\d{3,4})$")


def load_insitu_sections(cfg: dict) -> None:
    global _INSITU_SECTION
    _INSITU_SECTION = {}
    path = out_path(cfg, "insitu_match_result.json")
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    for item in data.get("bindings", []):
        m = _SECTION_TEXT.match((item.get("text") or "").strip())
        if not m:
            continue
        sid = item.get("segment_id")
        if sid and sid not in _INSITU_SECTION:
            _INSITU_SECTION[sid] = [int(m.group(1)), int(m.group(2))]


def _run_axis(run: dict, segments: dict[str, Segment]):
    """Mean axis of a run, folding 0/180 (and any wrap-around) into one half-plane.

    A run mixes segments stored as 0 deg and 180 deg depending on which line came first;
    averaging them raw would yield 90 deg and collapse every projection.
    """
    ids = [sid for g in run.get("span_groups", []) for sid in g["segment_ids"] if sid in segments]
    if not ids:
        return None, None
    base = segments[ids[0]].angle_deg % 180.0
    total = 0.0
    for sid in ids:
        delta = (segments[sid].angle_deg % 180.0) - base
        if delta > 90.0:
            delta -= 180.0
        elif delta < -90.0:
            delta += 180.0
        total += delta
    ang = (base + total / len(ids)) % 180.0
    rad = math.radians(ang)
    return ang, (math.cos(rad), math.sin(rad))


def attach_cantilever_segments(run: dict, segments: dict[str, Segment], columns: list[dict]) -> list[str]:
    """Attach the free-ended segment beyond a run when the span descriptor says (Na)/(Nb).

    16G101-1: `KL5(7a)` = 7 spans + **one cantilever end**, `KL5(7b)` = 7 spans + two cantilever
    ends. The cantilever is drawn as its own segment outside the last column, so it is never
    part of the supported span chain -- without this step it stays unassigned and the run ends
    up one group short (which then shifts every `-a1` / `-1` label onto the wrong span).
    """
    normal, cantilever = parse_span_descriptor(run.get("span_text") or "")
    if cantilever <= 0:
        return []
    if not run.get("span_groups"):
        return []
    run_angle, u = _run_axis(run, segments)
    if run_angle is None:
        return []
    ux, uy = u

    def proj(p):
        return p[0] * ux + p[1] * uy

    added: list[str] = []
    for _ in range(cantilever):
        ids = [sid for g in run["span_groups"] for sid in g["segment_ids"] if sid in segments]
        if not ids:
            break
        lo = min(ids, key=lambda s: proj(segments[s].midpoint))
        hi = max(ids, key=lambda s: proj(segments[s].midpoint))
        best = None
        for which, anchor_id in (("start", lo), ("end", hi)):
            seg = segments[anchor_id]
            outer, outer_side = (
                (seg.start, "start") if proj(seg.start) <= proj(seg.end) else (seg.end, "end")
            )
            if which == "end":
                outer, outer_side = (
                    (seg.end, "end") if proj(seg.end) >= proj(seg.start) else (seg.start, "start")
                )
            for sid, cand in segments.items():
                if sid in set(ids):
                    continue
                if angle_gap_deg(cand.angle_deg, run_angle) > 8.0:
                    continue
                if abs(cand.width - seg.width) > 80.0:
                    continue
                d1 = abs((cand.start[0] - outer[0]) * uy - (cand.start[1] - outer[1]) * ux)
                d2 = abs((cand.end[0] - outer[0]) * uy - (cand.end[1] - outer[1]) * ux)
                if min(d1, d2) > 300.0:
                    continue
                near_start = point_distance(cand.start, outer)
                near_end = point_distance(cand.end, outer)
                near = min(near_start, near_end)
                if near > 1200.0:
                    continue
                far = cand.end if near_start < near_end else cand.start
                far_side = "end" if near_start < near_end else "start"
                # the cantilever hangs off its own free (unsupported) tip
                if endpoint_columns(cand, columns).get(far_side):
                    continue
                # and it must reach outward, away from the run
                if which == "start" and proj(far) > proj(outer) - 100.0:
                    continue
                if which == "end" and proj(far) < proj(outer) + 100.0:
                    continue
                if best is None or near < best[0]:
                    best = (near, which, sid)
        if best is None:
            break
        _, which, sid = best
        if which == "start":
            run["span_groups"].insert(0, {"label": "", "segment_ids": [sid]})
        else:
            run["span_groups"].append({"label": "", "segment_ids": [sid]})
        added.append(sid)
    return added


def fix_cantilever_labels(run: dict, segments: dict[str, Segment], columns: list[dict]) -> None:
    """Number a run that declares cantilever ends: `<mark>-a1` at the start free end,
    `<mark>-b1` at the end free end, and `1..n` on the supported spans in between."""
    mark = run.get("mark") or ""
    normal, cantilever = parse_span_descriptor(run.get("span_text") or "")
    groups = run.get("span_groups") or []
    if cantilever <= 0 or len(groups) < 2 or not mark:
        return
    run_angle, u = _run_axis(run, segments)
    if run_angle is None:
        return
    ux, uy = u

    def proj(p):
        return p[0] * ux + p[1] * uy

    def gproj(group):
        pts = [segments[sid].midpoint for sid in group["segment_ids"] if sid in segments]
        if not pts:
            return 0.0
        return sum(proj(p) for p in pts) / len(pts)

    ordered = sorted(groups, key=gproj)
    first, last = ordered[0], ordered[-1]

    def free_at(group, side):
        ids = [sid for sid in group["segment_ids"] if sid in segments]
        if not ids:
            return False
        if side == "start":
            seg = min((segments[s] for s in ids), key=lambda g: min(proj(g.start), proj(g.end)))
            outer = seg.start if proj(seg.start) <= proj(seg.end) else seg.end
            outer_side = "start" if outer == seg.start else "end"
        else:
            seg = max((segments[s] for s in ids), key=lambda g: max(proj(g.start), proj(g.end)))
            outer = seg.end if proj(seg.end) >= proj(seg.start) else seg.start
            outer_side = "end" if outer == seg.end else "start"
        return not endpoint_columns(seg, columns).get(outer_side)

    start_free = free_at(first, "start")
    end_free = free_at(last, "end")

    labels = [None] * len(ordered)
    if cantilever == 1:
        holder = 0 if start_free or not end_free else len(ordered) - 1
        labels[holder] = f"{mark}-a1"
    else:
        labels[0] = f"{mark}-a1"
        labels[-1] = f"{mark}-b1"

    n = 0
    for i in range(len(ordered)):
        if labels[i]:
            continue
        n += 1
        labels[i] = f"{mark}-{n}"
    for group, label in zip(ordered, labels):
        group["label"] = label


def choose_original_section(group: list[str], segments: dict[str, Segment], text_items: list[dict]) -> list[int] | None:
    """Pick the in-situ (原位标注) section that physically belongs to this span group.

    16G101-1: an in-situ section annotation modifies the span it is written on. The text
    must therefore sit inside this group's own span extent (projection t in [0, 1]) and
    within a small perpendicular offset of that specific beam axis. Picking "the nearest
    text to the group midpoint" instead lets a neighbouring beam's section leak in -- for
    an 8.4 m span that radius reaches ~2.9 m and swallows the adjacent frame beam's 400x600.
    """
    for sid in group:
        if sid in _INSITU_SECTION:
            return list(_INSITU_SECTION[sid])

    MAX_PERP = 900.0
    best = None
    best_score = None
    for sid in group:
        seg = segments[sid]
        ax, ay = seg.start
        bx, by = seg.end
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 <= 0:
            continue
        seg_angle = math.degrees(math.atan2(dy, dx)) % 180.0
        drawn_w = float(getattr(seg, "width", 0.0) or 0.0)
        for item in text_items:
            if item.get("mark"):
                continue
            section = item.get("section")
            if not section:
                continue
            # The beam is drawn as two lines: the drawn gap IS its real width, so an
            # in-situ section with a different width belongs to another beam.
            if drawn_w > 0 and abs(float(section[0]) - drawn_w) > 60.0:
                continue
            pt = tuple(item.get("point") or (0.0, 0.0))
            t = ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / l2
            if t < 0.0 or t > 1.0:
                continue
            perp = abs((pt[0] - ax) * dy - (pt[1] - ay) * dx) / math.sqrt(l2)
            if perp > MAX_PERP:
                continue
            rot = item.get("rotation")
            if rot is not None:
                # rotation is stored in RADIANS by extract_beam_texts; compare in degrees
                rot_deg = math.degrees(float(rot))
                da = abs(rot_deg - seg_angle) % 180.0
                da = min(da, 180.0 - da)
                if da > 20.0:
                    continue
            score = perp
            if best_score is None or score < best_score:
                best_score = score
                best = [int(section[0]), int(section[1])]
    return best


def relabel_run_groups(run: dict, segments: dict[str, Segment]) -> None:
    groups = list(run.get("span_groups", []))
    if not groups:
        return
    all_sids = [sid for g in groups for sid in g.get("segment_ids", []) if sid in segments]
    if not all_sids:
        return
    angle_deg = sum(segments[sid].angle_deg for sid in all_sids) / len(all_sids)
    ordered = []
    for g in groups:
        sids = [sid for sid in g.get("segment_ids", []) if sid in segments]
        if sids:
            ordered.append((min(ordering_value(segments[sid], angle_deg) for sid in sids), sids))
    ordered.sort(key=lambda item: item[0])
    labels = label_sequence(run.get("mark", ""), run.get("span_text", ""), len(ordered))
    run["span_groups"] = [{"label": labels[i], "segment_ids": sids} for i, (_, sids) in enumerate(ordered)]
    run["segment_ids"] = [sid for _, sids in ordered for sid in sids]


def attach_unassigned_segments_to_runs(
    family_runs: list[dict],
    segments: dict[str, Segment],
    columns: list[dict],
    main_segment_ids: set[str],
    marked_targets: set[str] | None = None,
) -> None:
    current_main = [segments[sid] for sid in main_segment_ids if sid in segments]
    marked_targets = marked_targets or set()
    changed = True
    guard = 0
    while changed and guard < 200:
        changed = False
        guard += 1
        occupied = {sid for run in family_runs for sid in run.get("segment_ids", [])}
        unassigned = [sid for sid in segments if sid not in occupied]
        if not unassigned:
            break
        for run in family_runs:
            role = run.get("role", "")
            mark = run.get("mark", "")
            span_text = run.get("span_text", "")
            existing = [sid for sid in run.get("segment_ids", []) if sid in segments]
            if not existing:
                continue
            normal, cantilever = parse_span_descriptor(span_text)
            expected_groups = max(1, normal + cantilever)
            fam_w = max(segments[sid].width for sid in existing)
            fam_ang = sum(segments[sid].angle_deg for sid in existing) / len(existing)
            group_count = len(run.get("span_groups", []))
            allow_growth = group_count < expected_groups
            additions: list[str] = []
            for sid in unassigned:
                seg = segments[sid]
                if abs(seg.width - fam_w) > 80.0:
                    continue
                shares_any = False
                shares_terminal = False
                for g in run.get("span_groups", []):
                    gsids = [gid for gid in g.get("segment_ids", []) if gid in segments]
                    if not gsids:
                        continue
                    for gid in (gsids[0], gsids[-1]):
                        base_seg = segments[gid]
                        if role == "main":
                            shares = share_main_support(seg, base_seg, columns)
                        else:
                            shares = (
                                share_secondary_support(seg, base_seg)
                                or share_cross_same_span(seg, base_seg, current_main)
                                or share_same_main_support_pair(seg, base_seg, current_main)
                            )
                            if not shares and cantilever > 0:
                                shares = share_secondary_cantilever_extension(seg, base_seg, current_main)
                        if not shares and sid not in marked_targets:
                            shares = share_bent_continuous(seg, base_seg)
                        if shares:
                            shares_any = True
                            if gid in (existing[0], existing[-1]):
                                shares_terminal = True
                            break
                    if shares_any:
                        break
                if not shares_any:
                    continue
                ang_gap = angle_gap_deg(seg.angle_deg, fam_ang)
                if ang_gap <= (25.0 if role == "main" else 20.0):
                    additions.append(sid)
                elif role != "main" and shares_terminal and ang_gap <= 40.0:
                    additions.append(sid)
                elif role != "main" and allow_growth and nearest_endpoint_gap(seg, segments[existing[0]]) <= fam_w + 260.0:
                    additions.append(sid)
            if not additions:
                continue
            merged = sort_segment_ids(existing + additions, segments, fam_ang)
            run_h = None
            for sid in existing:
                sec = segment_section(segments[sid])
                if sec:
                    run_h = sec[1]
                    break
            span_groups = split_same_span_groups(merged, segments, role, columns, current_main, run_h)
            if role != "main":
                span_groups = merge_terminal_singletons_for_expected_count(span_groups, run["target_segment"], expected_groups)
                span_groups = trim_span_groups_around_anchor(span_groups, run["target_segment"], expected_groups, False)
            new_cnt = len(span_groups)
            acceptable = (new_cnt == expected_groups) if role == "main" else (group_count <= new_cnt <= expected_groups)
            if not acceptable:
                continue
            new_ids = [sid for g in span_groups for sid in g]
            # trimming must never drop a segment: a dropped one would fall back to
            # `unassigned` and be re-absorbed on the next pass, looping forever.
            if set(new_ids) != set(merged) or not set(existing).issubset(new_ids):
                continue
            # `merge_terminal_singletons_for_expected_count` may merge back across a real
            # support; a hard joint (column / section change / main-beam crossing) must stay split
            if role != "main" and any(
                joint_is_hard(segments[g[0][-1]], segments[g[1][0]], segments, columns,
                              set(main_segment_ids), run_h)
                for g in zip(span_groups, span_groups[1:])
                if g[0] and g[1]
            ):
                continue
            run["segment_ids"] = new_ids
            labels = label_sequence(mark, span_text, new_cnt)
            run["span_groups"] = [{"label": labels[i], "segment_ids": g} for i, g in enumerate(span_groups)]
            relabel_run_groups(run, segments)
            changed = True
            break


def apply_manual_segment_assignments(
    family_runs: list[dict],
    assignments: dict[str, dict],
    segments: dict[str, Segment],
    manual_overrides: dict[str, dict],
) -> None:
    if not manual_overrides:
        return
    runs_by_mark = {run.get("mark", ""): run for run in family_runs}
    for seg_id, override in manual_overrides.items():
        if seg_id not in segments:
            continue
        for run in family_runs:
            changed = False
            for g in run.get("span_groups", []):
                if seg_id in g.get("segment_ids", []):
                    g["segment_ids"] = [sid for sid in g["segment_ids"] if sid != seg_id]
                    changed = True
            if changed:
                run["span_groups"] = [g for g in run.get("span_groups", []) if g.get("segment_ids")]
                run["segment_ids"] = [sid for g in run["span_groups"] for sid in g.get("segment_ids", [])]
        assignments[seg_id] = {
            "assigned_mark": override["assigned_mark"],
            "family_mark": override["family_mark"],
            "role": override["role"],
            "section": list(override["section"]),
            "source_segment": seg_id,
            "span_text": "",
        }
        mark = override["family_mark"]
        run = runs_by_mark.get(mark)
        if run is None:
            run = {
                "mark": mark,
                "role": override["role"],
                "target_segment": seg_id,
                "span_text": "",
                "segment_ids": [],
                "span_groups": [],
            }
            family_runs.append(run)
            runs_by_mark[mark] = run
        found = False
        for g in run["span_groups"]:
            if g.get("label") == override["assigned_mark"]:
                if seg_id not in g["segment_ids"]:
                    g["segment_ids"].append(seg_id)
                found = True
                break
        if not found:
            run["span_groups"].append({"label": override["assigned_mark"], "segment_ids": [seg_id]})
        run["segment_ids"] = [sid for g in run["span_groups"] for sid in g["segment_ids"]]


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    beam_json = out_path(cfg, "beam_centerline_result.json")
    text_json = out_path(cfg, "beam_texts_result.json")
    result_json = out_path(cfg, "beam_span_rule_rebuild_result.json")

    segments = load_segments(cfg)
    columns = load_columns(cfg)
    text_data = json.loads(text_json.read_text(encoding="utf-8"))
    mark_items = load_mark_items(cfg)
    manual_overrides = get_manual_overrides(cfg, "segment_assignments")
    load_insitu_sections(cfg)
    load_width_to_height(mark_items)
    load_mark_sections(mark_items)

    # Build family-level concentrated section lookup so repeated marks without section inherit it
    # (16G101-1 §4.2.1, page_043.png: KL1(4) annotated once, reused on other axes without section)
    family_section_fallback: dict[str, list[int]] = {}
    family_span_fallback: dict[str, str] = {}
    for item in mark_items:
        mk = item.get("mark") or ""
        if mk and item.get("section") and mk not in family_section_fallback:
            family_section_fallback[mk] = [int(item["section"][0]), int(item["section"][1])]
        if mk and item.get("span_text") and mk not in family_span_fallback:
            family_span_fallback[mk] = str(item["span_text"])

    blocked: set[str] = set()
    claimed_by_mark: dict[str, set[str]] = {}
    assigned_ids: set[str] = set()
    marked_targets: set[str] = {
        (item.get("leader_target") or {}).get("segment_id")
        for item in mark_items
        if (item.get("leader_target") or {}).get("segment_id")
    }
    main_segment_ids: set[str] = set()
    assignments: dict[str, dict] = {}
    family_runs: list[dict] = []

    def item_priority(item: dict) -> tuple[int, float, float]:
        mark = item.get("mark") or ""
        role_rank = 0 if classify_beam_role(mark) == "main" else 1
        section = item.get("section") or family_section_fallback.get(mark) or []
        width = float(section[0]) if len(section) >= 1 else 0.0
        normal, cantilever = parse_span_descriptor(item.get("span_text") or family_span_fallback.get(mark, ""))
        return (role_rank, -width, -(normal + cantilever))

    for item in sorted(mark_items, key=item_priority):
        mark = item["mark"]
        target_seg_id = (item.get("leader_target") or {}).get("segment_id")
        role = classify_beam_role(mark)
        duplicate_mark_count = sum(1 for run in family_runs if run.get("mark") == mark)
        if target_seg_id not in segments:
            continue
        if role == "main" and target_seg_id in blocked:
            continue
        if role != "main" and target_seg_id in main_segment_ids:
            continue
        # a segment belongs to exactly one run: never re-collect what another mark already took
        if target_seg_id in assigned_ids:
            continue
        section = item.get("section") or family_section_fallback.get(mark) or []
        span_text = item.get("span_text") or family_span_fallback.get(mark, "")
        width = float(section[0]) if len(section) >= 1 else segments[target_seg_id].width
        angle_deg = segments[target_seg_id].angle_deg
        current_main = [segments[sid] for sid in main_segment_ids if sid in segments]
        ordered_ids = family_segments(
            target_seg_id,
            role,
            width,
            angle_deg,
            segments,
            columns,
            (blocked if role == "main" else set(main_segment_ids)) | assigned_ids,
            current_main,
            angle_tol_override=10.0 if role != "main" and not item.get("leader") else None,
            marked_targets=marked_targets,
        )
        if not ordered_ids:
            continue
        normal, cantilever = parse_span_descriptor(span_text)
        expected_groups = max(1, normal + cantilever)
        run_h = float(section[1]) if len(section) >= 2 and section[1] else None
        if run_h is None:
            probe = depth_of(segments[target_seg_id])
            run_h = probe
        # one physical beam line per run -- parallel copies of the same mark stay separate
        lines = cluster_collinear_lines(ordered_ids, segments, angle_deg)
        anchor_line = next((i for i, line in enumerate(lines) if target_seg_id in line), 0)
        for line_idx, line_ids in enumerate(lines):
            anchor_id = target_seg_id if line_idx == anchor_line else line_ids[0]
            is_duplicate = duplicate_mark_count > 0 or line_idx != anchor_line
            # a second mark item of the same name must not rebuild a line already claimed
            line_ids = [sid for sid in line_ids if sid not in claimed_by_mark.get(mark, set())]
            if not line_ids:
                continue
            if anchor_id not in line_ids:
                anchor_id = line_ids[0]
            span_groups = split_same_span_groups(line_ids, segments, role, columns, current_main, run_h)
            if role != "main":
                # only the weakest joints may be merged back, and only down to the declared (n)
                span_groups = merge_weak_joints_to_expected(
                    span_groups, segments, columns, set(main_segment_ids), run_h, expected_groups
                )
                if len(span_groups) > expected_groups:
                    # a 折线连续梁 piece (drawn at an angle to the run axis) is a real beam
                    # segment beyond the declared (n): it may never be dropped by trimming.
                    # Trim only the straight part, then keep every bent group on top.
                    bent_idx = {
                        i for i, g in enumerate(span_groups)
                        if g and angle_gap_deg(segments[g[0]].angle_deg, angle_deg) > 10.0
                        and any(
                            (j >= 0 and share_bent_continuous(segments[span_groups[j][-1]], segments[g[0]]))
                            or (j < len(span_groups) and share_bent_continuous(segments[g[-1]], segments[span_groups[j][0]]))
                            for j in (i - 1, i + 1)
                            if 0 <= j < len(span_groups) and span_groups[j]
                        )
                    }
                    plain = [g for i, g in enumerate(span_groups) if i not in bent_idx]
                    if len(plain) > expected_groups:
                        plain_anchor = anchor_id if any(anchor_id in g for g in plain) else plain[0][0]
                        if is_duplicate:
                            if not item.get("section"):
                                plain = trim_span_groups_tail(plain, expected_groups)
                            else:
                                plain = trim_span_groups_anchor_forward(plain, plain_anchor, expected_groups)
                        else:
                            plain = trim_span_groups_around_anchor(plain, plain_anchor, expected_groups, False)
                        keep = {sid for g in plain for sid in g}
                        span_groups = [g for i, g in enumerate(span_groups)
                                       if i in bent_idx or any(sid in keep for sid in g)]
            line_ordered = [sid for g in span_groups for sid in g]
            labels = label_sequence(mark, span_text, len(span_groups))
            claimed_by_mark.setdefault(mark, set()).update(line_ordered)
            assigned_ids.update(line_ordered)
            for group, label in zip(span_groups, labels):
                sec_ov = choose_original_section(group, segments, text_data.get("items", []))
                final_sec = sec_ov or (list(section) if section else [int(round(width)), 0])
                for sid in group:
                    assignments[sid] = {
                        "assigned_mark": label,
                        "family_mark": mark,
                        "role": role,
                        "section": final_sec,
                        "source_segment": anchor_id,
                        "span_text": span_text,
                    }
                    if role == "main":
                        blocked.add(sid)
                        main_segment_ids.add(sid)
            family_runs.append(
                {
                    "mark": mark,
                    "role": role,
                    "target_segment": anchor_id,
                    "span_text": span_text,
                    "segment_ids": line_ordered,
                    "span_groups": [{"label": labels[i], "segment_ids": g} for i, g in enumerate(span_groups)],
                    "duplicate": is_duplicate,
                }
            )

    attach_unassigned_segments_to_runs(family_runs, segments, columns, main_segment_ids, marked_targets)

    # (Na)/(Nb) declares cantilever end(s): attach the free segment(s) outside the run first,
    # then number a1 / 1..n / b1 around them.
    cantilever_added = 0
    for run in family_runs:
        cantilever_added += len(attach_cantilever_segments(run, segments, columns))

    assignments = {}
    for run in family_runs:
        relabel_run_groups(run, segments)
        fix_cantilever_labels(run, segments, columns)
        section = family_section_fallback.get(run["mark"])
        span_text = run.get("span_text") or family_span_fallback.get(run["mark"], "")
        for g in run["span_groups"]:
            sec_ov = choose_original_section(g["segment_ids"], segments, text_data.get("items", []))
            final_sec = sec_ov or (list(section) if section else [int(round(segments[g["segment_ids"][0]].width)), 0])
            for sid in g["segment_ids"]:
                assignments[sid] = {
                    "assigned_mark": g["label"],
                    "family_mark": run["mark"],
                    "role": run["role"],
                    "section": final_sec,
                    "source_segment": run["target_segment"],
                    "span_text": span_text,
                }

    for sid, seg in segments.items():
        if sid not in assignments:
            assignments[sid] = {
                "assigned_mark": sid,
                "family_mark": "",
                "role": "",
                "section": [int(round(seg.width)), 0],
                "source_segment": "",
                "span_text": "",
            }

    apply_manual_segment_assignments(family_runs, assignments, segments, manual_overrides)

    result = {
        "document": json.loads(beam_json.read_text(encoding="utf-8")).get("document", ""),
        "total_segment_count": len(segments),
        "formal_segment_count": sum(1 for v in assignments.values() if structural_mark(v["family_mark"])),
        "runs": family_runs,
        "segments": [{"segment_id": sid, **assignments[sid]} for sid in sorted(assignments)],
    }
    result_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("cantilever_segments_attached:", cantilever_added)
    print("total_segment_count:", result["total_segment_count"])
    print("formal_segment_count:", result["formal_segment_count"])
    print("json:", result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
