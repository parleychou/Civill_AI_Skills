from __future__ import annotations

from dataclasses import asdict, dataclass
import math


@dataclass
class AxisRef:
    label: str
    coord: float
    offset: float


@dataclass
class Column:
    id: str
    center: tuple[float, float]
    size: tuple[float, float]
    rotation_deg: float
    bbox: tuple[float, float, float, float]
    axis_x: AxisRef
    axis_y: AxisRef

    def to_dict(self) -> dict:
        data = asdict(self)
        return data


def nearest_axis(coord: float, axes: list[tuple[str, float]]) -> AxisRef:
    label, axis_coord = min(axes, key=lambda item: abs(item[1] - coord))
    return AxisRef(label=label, coord=axis_coord, offset=coord - axis_coord)


def edge_lengths(points: list[tuple[float, float]]) -> list[float]:
    values = []
    for i in range(len(points)):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % len(points)]
        values.append(math.hypot(x2 - x1, y2 - y1))
    return values


def normalize_angle(angle: float) -> float:
    while angle < 0:
        angle += 180.0
    while angle >= 180.0:
        angle -= 180.0
    if angle >= 90.0:
        angle -= 90.0
    return angle


def infer_column_geometry(points: list[tuple[float, float]]) -> tuple[tuple[float, float], float]:
    lens = sorted(edge_lengths(points))
    width = lens[0]
    height = lens[-1]
    x1, y1 = points[0]
    x2, y2 = points[1]
    angle = normalize_angle(math.degrees(math.atan2(y2 - y1, x2 - x1)))
    a = round(min(width, height), 2)
    b = round(max(width, height), 2)
    return (a, b), round(angle, 2)


def sort_columns_for_numbering(columns: list[dict]) -> list[dict]:
    return sorted(columns, key=lambda c: (-c["center"][1], c["center"][0]))
