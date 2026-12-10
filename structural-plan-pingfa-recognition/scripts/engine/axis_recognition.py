from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Iterable


@dataclass
class AxisLine:
    orientation: str
    coord: float
    start: tuple[float, float]
    end: tuple[float, float]
    label: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def cluster_sorted(values: Iterable[float], tol: float = 50.0) -> list[float]:
    vals = sorted(float(v) for v in values)
    if not vals:
        return []
    groups: list[list[float]] = [[vals[0]]]
    for v in vals[1:]:
        if abs(v - groups[-1][-1]) <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [sum(g) / len(g) for g in groups]


def alpha_label(index: int) -> str:
    if index < 0:
        raise ValueError("index must be non-negative")
    label = ""
    i = index
    while True:
        label = chr(ord("A") + (i % 26)) + label
        i = i // 26 - 1
        if i < 0:
            break
    return label


def build_axes(
    raw_lines: Iterable[tuple[tuple[float, float], tuple[float, float]]],
    tol: float = 50.0,
) -> tuple[list[AxisLine], list[AxisLine]]:
    vertical = []
    horizontal = []
    for p1, p2 in raw_lines:
        x1, y1 = p1
        x2, y2 = p2
        if abs(x1 - x2) <= tol and abs(y1 - y2) > tol:
            x = (x1 + x2) / 2.0
            start = (x, min(y1, y2))
            end = (x, max(y1, y2))
            vertical.append((x, start, end))
        elif abs(y1 - y2) <= tol and abs(x1 - x2) > tol:
            y = (y1 + y2) / 2.0
            start = (min(x1, x2), y)
            end = (max(x1, x2), y)
            horizontal.append((y, start, end))

    vx = cluster_sorted([v[0] for v in vertical], tol=tol)
    hy = cluster_sorted([h[0] for h in horizontal], tol=tol)

    vertical_axes: list[AxisLine] = []
    for idx, x in enumerate(vx, start=1):
        members = [v for v in vertical if abs(v[0] - x) <= tol]
        start = (x, min(m[1][1] for m in members))
        end = (x, max(m[2][1] for m in members))
        vertical_axes.append(AxisLine("vertical", x, start, end, str(idx)))

    horizontal_axes: list[AxisLine] = []
    for idx, y in enumerate(hy):
        members = [h for h in horizontal if abs(h[0] - y) <= tol]
        start = (min(m[1][0] for m in members), y)
        end = (max(m[2][0] for m in members), y)
        horizontal_axes.append(AxisLine("horizontal", y, start, end, alpha_label(idx)))

    return vertical_axes, horizontal_axes
