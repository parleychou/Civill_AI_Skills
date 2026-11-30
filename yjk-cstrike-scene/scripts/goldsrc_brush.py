"""GoldSrc mapversion 220 brushes for VHLT.

Plane normal is Cross(p0 - p1, p2 - p1) and must point outward.
Axial faces use the winding that hlcsg v34 accepted. Do not hand-write faces.
"""

from __future__ import annotations

import json
import math
import sys
from typing import Iterable, Sequence

Point = tuple[int, int, int]
Vec = tuple[float, float, float]


def units_from_mm(mm: float) -> int:
    return int(round(mm / 25.4))


def _cross(a: Vec, b: Vec) -> Vec:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a: Sequence[float], b: Sequence[float]) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(v: Vec) -> float:
    return math.sqrt(_dot(v, v))


def face_normal(p0: Point, p1: Point, p2: Point) -> Vec:
    return _cross(_sub(p0, p1), _sub(p2, p1))


def texture_axes(normal: Vec) -> tuple[Point, Point]:
    ax, ay, az = abs(normal[0]), abs(normal[1]), abs(normal[2])
    if ax >= ay and ax >= az:
        return (0, 1, 0), (0, 0, -1)
    if ay >= ax and ay >= az:
        return (1, 0, 0), (0, 0, -1)
    return (1, 0, 0), (0, -1, 0)


def _fmt_point(p: Point) -> str:
    return "( %d %d %d )" % p


def _fmt_scale(scale: float) -> str:
    if scale <= 0:
        raise ValueError("texture scale must be positive")
    if scale == int(scale):
        return "%d" % int(scale)
    return "%g" % scale


def format_face(p0: Point, p1: Point, p2: Point, texture: str, tex_scale: float = 1.0) -> str:
    if not texture.isascii() or not texture:
        raise ValueError("texture name must be non-empty ASCII")
    normal = face_normal(p0, p1, p2)
    if _norm(normal) < 1e-6:
        raise ValueError("degenerate face %s %s %s" % (p0, p1, p2))
    u, v = texture_axes(normal)
    scale = _fmt_scale(float(tex_scale))
    return (
        "%s %s %s %s [ %d %d %d 0 ] [ %d %d %d 0 ] 0 %s %s"
        % (_fmt_point(p0), _fmt_point(p1), _fmt_point(p2), texture, *u, *v, scale, scale)
    )


def brush(faces: Iterable[tuple[Point, Point, Point]], texture: str, tex_scale: float = 1.0) -> str:
    lines = [format_face(a, b, c, texture, tex_scale) for a, b, c in faces]
    if len(lines) < 4:
        raise ValueError("a brush needs at least 4 faces")
    return "{\n" + "\n".join(lines) + "\n}"


def axial_box(
    x0: int, y0: int, z0: int, x1: int, y1: int, z1: int, texture: str, tex_scale: float = 1.0
) -> str:
    """One convex box. Coordinates are GoldSrc units, any min/max order."""
    xa, xb = sorted((int(x0), int(x1)))
    ya, yb = sorted((int(y0), int(y1)))
    za, zb = sorted((int(z0), int(z1)))
    if xa == xb or ya == yb or za == zb:
        raise ValueError("axial box has zero thickness")
    faces = (
        ((xa, ya, za), (xb, ya, za), (xb, yb, za)),  # -Z
        ((xa, ya, zb), (xa, yb, zb), (xb, yb, zb)),  # +Z
        ((xa, ya, za), (xa, yb, za), (xa, yb, zb)),  # -X
        ((xb, ya, za), (xb, ya, zb), (xb, yb, zb)),  # +X
        ((xa, ya, za), (xa, ya, zb), (xb, ya, zb)),  # -Y
        ((xa, yb, za), (xb, yb, za), (xb, yb, zb)),  # +Y
    )
    return brush(faces, texture, tex_scale)


def _iround(p: Vec) -> Point:
    return (int(round(p[0])), int(round(p[1])), int(round(p[2])))


def member_box(
    start: Sequence[float],
    end: Sequence[float],
    half_u: float,
    half_v: float,
    texture: str,
    tex_scale: float = 1.0,
) -> str:
    """Rectangular member from start to end, inclusive of the end caps.

    half_u / half_v are the cross-section half-sizes in GoldSrc units.
    Axis-aligned members use axial_box so the verified face order is kept.
    """
    a = (float(start[0]), float(start[1]), float(start[2]))
    b = (float(end[0]), float(end[1]), float(end[2]))
    axis = _sub(b, a)
    length = _norm(axis)
    if length < 1.0:
        raise ValueError("member is shorter than 1 unit")
    if half_u <= 0 or half_v <= 0:
        raise ValueError("member cross-section must be positive")
    axis_n = (axis[0] / length, axis[1] / length, axis[2] / length)
    if abs(axis_n[0]) < 1e-6 and abs(axis_n[1]) < 1e-6:
        return axial_box(
            a[0] - half_u, a[1] - half_v, min(a[2], b[2]),
            a[0] + half_u, a[1] + half_v, max(a[2], b[2]),
            texture,
            tex_scale,
        )
    if abs(axis_n[1]) < 1e-6 and abs(axis_n[2]) < 1e-6:
        return axial_box(
            min(a[0], b[0]), a[1] - half_u, a[2] - half_v,
            max(a[0], b[0]), a[1] + half_u, a[2] + half_v,
            texture,
            tex_scale,
        )
    if abs(axis_n[0]) < 1e-6 and abs(axis_n[2]) < 1e-6:
        return axial_box(
            a[0] - half_u, min(a[1], b[1]), a[2] - half_v,
            a[0] + half_u, max(a[1], b[1]), a[2] + half_v,
            texture,
            tex_scale,
        )
    helper = (0.0, 0.0, 1.0) if abs(axis_n[2]) < 0.9 else (1.0, 0.0, 0.0)
    u_raw = _cross(axis_n, helper)
    u_len = _norm(u_raw)
    u = (u_raw[0] / u_len, u_raw[1] / u_len, u_raw[2] / u_len)
    v_raw = _cross(axis_n, u)
    v_len = _norm(v_raw)
    v = (v_raw[0] / v_len, v_raw[1] / v_len, v_raw[2] / v_len)

    off_u = tuple(int(round(half_u * c)) for c in u)
    off_v = tuple(int(round(half_v * c)) for c in v)
    if _norm(off_u) < 1 or _norm(off_v) < 1 or _norm(_cross(off_u, off_v)) < 1:
        raise ValueError("member cross-section rounded away")
    ends_i = (_iround(a), _iround(b))
    if ends_i[0] == ends_i[1]:
        raise ValueError("member is shorter than 1 unit")

    def corner(end_pt: Point, su: float, sv: float) -> Point:
        s_u = 1 if su > 0 else -1
        s_v = 1 if sv > 0 else -1
        return (
            end_pt[0] + s_u * off_u[0] + s_v * off_v[0],
            end_pt[1] + s_u * off_u[1] + s_v * off_v[1],
            end_pt[2] + s_u * off_u[2] + s_v * off_v[2],
        )

    ends = []
    for end_pt in ends_i:
        ring = {}
        for su in (-1.0, 1.0):
            for sv in (-1.0, 1.0):
                ring[(su, sv)] = corner(end_pt, su, sv)
        ends.append(ring)
    near, far = ends
    faces = [
        (near[(-1, -1)], near[(1, -1)], near[(1, 1)]),
        (far[(-1, -1)], far[(-1, 1)], far[(1, 1)]),
        (near[(-1, -1)], near[(-1, 1)], far[(-1, 1)]),
        (near[(1, -1)], far[(1, -1)], far[(1, 1)]),
        (near[(-1, -1)], far[(-1, -1)], far[(1, -1)]),
        (near[(-1, 1)], near[(1, 1)], far[(1, 1)]),
    ]
    center = (
        (ends_i[0][0] + ends_i[1][0]) / 2,
        (ends_i[0][1] + ends_i[1][1]) / 2,
        (ends_i[0][2] + ends_i[1][2]) / 2,
    )
    for p0, p1, p2 in faces:
        normal = face_normal(p0, p1, p2)
        midpoint = (
            (p0[0] + p1[0] + p2[0]) / 3,
            (p0[1] + p1[1] + p2[1]) / 3,
            (p0[2] + p1[2] + p2[2]) / 3,
        )
        if _dot(normal, _sub(midpoint, center)) <= 0:
            raise ValueError("member face normal is not outward after rounding")
    return brush(faces, texture, tex_scale)


def worldspawn(brushes: Sequence[str], wad: str, sky: str = "dust") -> str:
    if not wad.isascii():
        raise ValueError("wad path must be ASCII; copy halflife.wad to a temp path")
    body = "\n".join(brushes)
    return (
        '{\n'
        '"mapversion" "220"\n'
        '"classname" "worldspawn"\n'
        '"skyname" "%s"\n'
        '"sounds" "1"\n'
        '"MaxRange" "4096"\n'
        '"wad" "%s"\n'
        '%s\n'
        '}'
    ) % (sky, wad.replace("\\", "/"), body)


def entity(classname: str, props: dict[str, str]) -> str:
    lines = ['"classname" "%s"' % classname]
    for key, value in props.items():
        if not str(key).isascii() or not str(value).isascii():
            raise ValueError("entity keys and values must be ASCII")
        lines.append('"%s" "%s"' % (key, value))
    return "{\n" + "\n".join(lines) + "\n}"


def write_map(path: str, wad: str, brushes: Sequence[str], entities: Sequence[str], sky: str = "dust") -> None:
    text = worldspawn(brushes, wad, sky) + "\n" + "\n".join(entities) + "\n"
    text.encode("ascii")
    with open(path, "w", encoding="ascii", newline="\n") as handle:
        handle.write(text)


def _expect_outward_axial() -> None:
    x0, y0, z0, x1, y1, z1 = 0, 0, 0, 64, 32, 16
    expected = {
        ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0)): (0, 0, -1),
        ((x0, y0, z1), (x0, y1, z1), (x1, y1, z1)): (0, 0, 1),
        ((x0, y0, z0), (x0, y1, z0), (x0, y1, z1)): (-1, 0, 0),
        ((x1, y0, z0), (x1, y0, z1), (x1, y1, z1)): (1, 0, 0),
        ((x0, y0, z0), (x0, y0, z1), (x1, y0, z1)): (0, -1, 0),
        ((x0, y1, z0), (x1, y1, z0), (x1, y1, z1)): (0, 1, 0),
    }
    for pts, want in expected.items():
        got = face_normal(*pts)
        if _dot(got, want) <= 0:
            raise SystemExit("axial winding failed: %s -> %s" % (pts, got))
    text = axial_box(x0, y0, z0, x1, y1, z1, "C1A0_W1")
    if "[" not in text or "mapversion" in text or "0 1 1" not in text:
        raise SystemExit("axial face format drifted")
    scaled = axial_box(x0, y0, z0, x1, y1, z1, "C1A0_W1", tex_scale=2)
    if "0 2 2" not in scaled:
        raise SystemExit("texture scale was not written")
    member_box((0, 0, 0), (0, 0, 128), 8, 8, "C1A0_W1")
    member_box((0, 0, 64), (200, 0, 64), 6, 10, "C1A1_W1")
    member_box((0, 0, 0), (80, 40, 60), 4, 5, "LAB1_W1")


def main(argv: Sequence[str]) -> int:
    if argv[1:] == ["selftest"]:
        _expect_outward_axial()
        print("selftest ok")
        return 0
    if argv[1:] == ["--self-check"] or not argv[1:]:
        _expect_outward_axial()
        print(json.dumps({"status": "ok", "self_check": True, "script": "goldsrc_brush.py"}))
        return 0
    print("usage: goldsrc_brush.py [selftest|--self-check]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
