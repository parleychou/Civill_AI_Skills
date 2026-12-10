from __future__ import annotations

from dataclasses import asdict, dataclass
import math


@dataclass
class BeamLine:
    start: tuple[float, float]
    end: tuple[float, float]

    def ordered(self) -> "BeamLine":
        if (self.start[0], self.start[1]) <= (self.end[0], self.end[1]):
            return self
        return BeamLine(self.end, self.start)

    @property
    def dx(self) -> float:
        return self.end[0] - self.start[0]

    @property
    def dy(self) -> float:
        return self.end[1] - self.start[1]

    @property
    def length(self) -> float:
        return math.hypot(self.dx, self.dy)

    @property
    def angle_deg(self) -> float:
        ang = math.degrees(math.atan2(self.dy, self.dx))
        while ang < 0:
            ang += 180.0
        while ang >= 180.0:
            ang -= 180.0
        return ang


@dataclass
class BeamCenterline:
    start: tuple[float, float]
    end: tuple[float, float]
    width: float
    orientation: str
    angle_deg: float
    source_indices: list[int]

    def to_dict(self) -> dict:
        return asdict(self)


def classify_orientation(line: BeamLine, tol_angle: float = 2.0) -> str | None:
    angle = line.angle_deg
    if abs(angle - 0.0) <= tol_angle or abs(angle - 180.0) <= tol_angle:
        return "horizontal"
    if abs(angle - 90.0) <= tol_angle:
        return "vertical"
    return None


def overlap_1d(a1: float, a2: float, b1: float, b2: float) -> float:
    lo = max(min(a1, a2), min(b1, b2))
    hi = min(max(a1, a2), max(b1, b2))
    return max(0.0, hi - lo)


@dataclass
class _PreparedLine:
    index: int
    line: BeamLine
    angle_key: float
    normal_coord: float
    tangent_min: float
    tangent_max: float
    tangent_len: float


def _normalize_angle(angle: float) -> float:
    while angle < 0.0:
        angle += 180.0
    while angle >= 180.0:
        angle -= 180.0
    if abs(angle - 180.0) <= 1e-6 or abs(angle) <= 1e-6:
        return 0.0
    return angle


def _angle_delta(a: float, b: float) -> float:
    diff = abs(_normalize_angle(a) - _normalize_angle(b))
    return min(diff, 180.0 - diff)


def _unit_vectors_for_angle(angle_deg: float) -> tuple[tuple[float, float], tuple[float, float]]:
    theta = math.radians(angle_deg)
    ux = math.cos(theta)
    uy = math.sin(theta)
    nx = -uy
    ny = ux
    return (ux, uy), (nx, ny)


def _prepare_line(index: int, line: BeamLine, angle_key: float) -> _PreparedLine:
    (ux, uy), (nx, ny) = _unit_vectors_for_angle(angle_key)
    p1_t = line.start[0] * ux + line.start[1] * uy
    p2_t = line.end[0] * ux + line.end[1] * uy
    m1_n = line.start[0] * nx + line.start[1] * ny
    m2_n = line.end[0] * nx + line.end[1] * ny
    return _PreparedLine(
        index=index,
        line=line,
        angle_key=angle_key,
        normal_coord=(m1_n + m2_n) / 2.0,
        tangent_min=min(p1_t, p2_t),
        tangent_max=max(p1_t, p2_t),
        tangent_len=abs(p2_t - p1_t),
    )


def _cluster_angles(lines: list[BeamLine], tol_angle: float) -> list[tuple[float, list[int]]]:
    indexed = sorted(((idx, _normalize_angle(line.angle_deg)) for idx, line in enumerate(lines)), key=lambda item: item[1])
    clusters: list[tuple[float, list[int]]] = []
    current_members: list[int] = []
    current_angles: list[float] = []
    for idx, angle in indexed:
        if not current_members:
            current_members = [idx]
            current_angles = [angle]
            continue
        if abs(angle - current_angles[-1]) <= tol_angle:
            current_members.append(idx)
            current_angles.append(angle)
            continue
        clusters.append((sum(current_angles) / len(current_angles), current_members))
        current_members = [idx]
        current_angles = [angle]
    if current_members:
        clusters.append((sum(current_angles) / len(current_angles), current_members))
    return clusters


def pair_beam_lines(
    raw_lines: list[BeamLine],
    width_min: float = 150.0,
    width_max: float = 1200.0,
    tol_len: float = 600.0,
    tol_angle: float = 2.0,
    min_overlap_ratio: float = 0.5,
) -> list[BeamCenterline]:
    results: list[BeamCenterline] = []
    for angle_key, members in _cluster_angles(raw_lines, tol_angle=tol_angle):
        prepared = [_prepare_line(index, raw_lines[index], angle_key) for index in members]
        used: set[int] = set()
        for i, a in enumerate(prepared):
            if a.index in used:
                continue
            best_j = None
            best_score = None
            for j in range(i + 1, len(prepared)):
                b = prepared[j]
                if b.index in used:
                    continue
                spacing = abs(a.normal_coord - b.normal_coord)
                ov = overlap_1d(a.tangent_min, a.tangent_max, b.tangent_min, b.tangent_max)
                shorter = min(a.tangent_len, b.tangent_len)
                if spacing < width_min or spacing > width_max:
                    continue
                if ov <= 0:
                    continue
                if ov < shorter * min_overlap_ratio:
                    continue
                if abs(a.line.length - b.line.length) > tol_len:
                    continue
                score = (spacing, -ov)
                if best_score is None or score < best_score:
                    best_score = score
                    best_j = j
            if best_j is None:
                continue
            b = prepared[best_j]
            used.add(a.index)
            used.add(b.index)
            (ux, uy), (nx, ny) = _unit_vectors_for_angle(angle_key)
            tangent_min = max(a.tangent_min, b.tangent_min)
            tangent_max = min(a.tangent_max, b.tangent_max)
            center_normal = (a.normal_coord + b.normal_coord) / 2.0
            width = abs(a.normal_coord - b.normal_coord)
            start = (
                ux * tangent_min + nx * center_normal,
                uy * tangent_min + ny * center_normal,
            )
            end = (
                ux * tangent_max + nx * center_normal,
                uy * tangent_max + ny * center_normal,
            )
            orientation = classify_orientation(BeamLine(start, end)) or "angled"
            results.append(
                BeamCenterline(
                    start=start,
                    end=end,
                    width=width,
                    orientation=orientation,
                    angle_deg=angle_key,
                    source_indices=[a.index, b.index],
                )
            )

        # Second pass: tolerate edge-line segmentation and endpoint mismatch.
        # One long edge line may correspond to multiple shorter opposite lines.
        remaining = [item for item in prepared if item.index not in used]
        emitted_keys: set[tuple[int, int, int, int]] = set()
        for a in remaining:
            for b in remaining:
                if a.index == b.index:
                    continue
                spacing = abs(a.normal_coord - b.normal_coord)
                ov = overlap_1d(a.tangent_min, a.tangent_max, b.tangent_min, b.tangent_max)
                shorter = min(a.tangent_len, b.tangent_len)
                longer = max(a.tangent_len, b.tangent_len)
                if spacing < width_min or spacing > width_max:
                    continue
                if ov <= 0:
                    continue
                if ov < shorter * 0.4:
                    continue
                if abs(a.line.length - b.line.length) > max(tol_len * 2.0, 2500.0) and longer < shorter * 1.2:
                    continue
                if _angle_delta(a.line.angle_deg, b.line.angle_deg) > max(tol_angle, 3.0):
                    continue

                # At least one side should behave like a carrier line spanning multiple shorter segments.
                if longer < shorter * 1.2:
                    continue

                (ux, uy), (nx, ny) = _unit_vectors_for_angle(angle_key)
                tangent_min = max(a.tangent_min, b.tangent_min)
                tangent_max = min(a.tangent_max, b.tangent_max)
                center_normal = (a.normal_coord + b.normal_coord) / 2.0
                width = abs(a.normal_coord - b.normal_coord)
                start = (
                    ux * tangent_min + nx * center_normal,
                    uy * tangent_min + ny * center_normal,
                )
                end = (
                    ux * tangent_max + nx * center_normal,
                    uy * tangent_max + ny * center_normal,
                )
                if math.hypot(end[0] - start[0], end[1] - start[1]) < 1200.0:
                    continue
                key = (
                    min(a.index, b.index),
                    max(a.index, b.index),
                    int(round(tangent_min / 10.0)),
                    int(round(tangent_max / 10.0)),
                )
                if key in emitted_keys:
                    continue
                emitted_keys.add(key)
                orientation = classify_orientation(BeamLine(start, end)) or "angled"
                results.append(
                    BeamCenterline(
                        start=start,
                        end=end,
                        width=width,
                        orientation=orientation,
                        angle_deg=angle_key,
                        source_indices=[a.index, b.index],
                    )
                )
    return results


def pair_orthogonal_lines(
    raw_lines: list[BeamLine],
    width_min: float = 150.0,
    width_max: float = 1200.0,
    tol_len: float = 600.0,
) -> list[BeamCenterline]:
    return [
        item
        for item in pair_beam_lines(
            raw_lines,
            width_min=width_min,
            width_max=width_max,
            tol_len=tol_len,
        )
        if item.orientation in {"horizontal", "vertical"}
    ]


def snap_centerline_to_columns(
    centerline: BeamCenterline,
    columns: list[dict],
    axis_tol: float = 250.0,
    endpoint_tol: float = 1200.0,
) -> BeamCenterline:
    start = list(centerline.start)
    end = list(centerline.end)

    def support_point(col: dict) -> tuple[float, float]:
        point = col["beam_support_point"]["point"]
        return float(point[0]), float(point[1])

    for point in (start, end):
        px, py = point
        best = None
        for col in columns:
            sx, sy = support_point(col)
            if centerline.orientation == "horizontal":
                if abs(py - sy) > axis_tol:
                    continue
                dist = min(abs(px - col["bbox"][0]), abs(px - col["bbox"][2]), abs(px - sx))
            else:
                if centerline.orientation == "vertical":
                    if abs(px - sx) > axis_tol:
                        continue
                    dist = min(abs(py - col["bbox"][1]), abs(py - col["bbox"][3]), abs(py - sy))
                else:
                    dist = math.hypot(px - sx, py - sy)
            if dist > endpoint_tol:
                continue
            score = (dist, abs(px - sx) + abs(py - sy))
            if best is None or score < best[0]:
                best = (score, (sx, sy))
        if best is not None:
            sx, sy = best[1]
            # Column support points have higher priority than preserving the
            # previously inferred geometric centerline. When a column axis
            # intersection is available, use its full coordinates directly.
            point[0], point[1] = sx, sy
    return BeamCenterline(
        tuple(start),
        tuple(end),
        centerline.width,
        centerline.orientation,
        centerline.angle_deg,
        centerline.source_indices,
    )
