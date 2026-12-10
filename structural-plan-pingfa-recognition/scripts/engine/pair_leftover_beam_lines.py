from __future__ import annotations

"""beam-leftover — pair the beam edge lines that the first pairing pass left over.

`beam-centerlines` pairs parallel double lines; whatever it cannot pair is parked on
`beam_unpaired_auto`. A leftover line is usually half of a real beam (its partner sat on
another layer prefix, was shorter, or crossed a detail block), so dropping it silently
loses whole beams -- and a lost beam also loses its beam number.

This stage re-pairs those leftovers with a looser but still geometric rule:

  * angle difference <= 2 degrees (parallel);
  * perpendicular offset inside [beam_width_min, beam_width_max];
  * longitudinal overlap >= 45 % of the shorter line.

Paired pairs are appended to `beam_centerline_result.json` with fresh ids so the normal
downstream stages (beam-spans / beam-runs / beam-labels) pick them up unchanged.
"""

import io
import json
import math
import sys

from pingfa_config import load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

UNPAIRED_LAYER = "beam_unpaired_auto"


def angle_of(p1, p2) -> float:
    return math.degrees(math.atan2(p2[1] - p1[1], p2[0] - p1[0])) % 180.0


def angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def project(point, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 0:
        return math.hypot(point[0] - ax, point[1] - ay), 0.0
    t = ((point[0] - ax) * dx + (point[1] - ay) * dy) / l2
    u = max(0.0, min(1.0, t))
    return math.hypot(point[0] - (ax + u * dx), point[1] - (ay + u * dy)), t


def read_leftovers(doc):
    """Return (geometric rows, source objects) for the leftover edge lines."""
    rows = []
    objects = []
    for obj in doc.ModelSpace:
        try:
            if str(getattr(obj, "Layer", "")) != UNPAIRED_LAYER:
                continue
        except Exception:
            continue
        name = getattr(obj, "ObjectName", "")
        try:
            if name == "AcDbLine":
                a, b = obj.StartPoint, obj.EndPoint
                p1, p2 = [float(a[0]), float(a[1])], [float(b[0]), float(b[1])]
            else:
                coords = list(obj.Coordinates)
                p1, p2 = [float(coords[0]), float(coords[1])], [float(coords[-2]), float(coords[-1])]
        except Exception:
            continue
        length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if length < 300:
            continue
        rows.append({"p1": p1, "p2": p2, "len": length, "angle": angle_of(p1, p2)})
        objects.append(obj)
    return rows, objects


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    tol = cfg.get("tolerances") or {}
    w_min = float(tol.get("beam_width_min", 120.0))
    w_max = float(tol.get("beam_width_max", 1200.0))
    min_overlap = float(tol.get("beam_leftover_overlap", 0.45))

    from pyautocad import Autocad
    acad = Autocad(create_if_not_exists=False)
    doc = acad.doc

    leftovers, leftover_objects = read_leftovers(doc)
    print("document:", doc.Name)
    print("leftover_lines:", len(leftovers))
    if not leftovers:
        print("paired: 0 (nothing to do)")
        return 0

    used: set[int] = set()
    pairs = []
    for i, a in enumerate(leftovers):
        if i in used:
            continue
        best = None
        for j, b in enumerate(leftovers):
            if j == i or j in used:
                continue
            if angle_diff(a["angle"], b["angle"]) > 2.0:
                continue
            d1, u1 = project(b["p1"], a["p1"], a["p2"])
            d2, u2 = project(b["p2"], a["p1"], a["p2"])
            if abs(d1 - d2) > 150.0:
                continue
            offset = (d1 + d2) / 2.0
            if not (w_min <= offset <= w_max):
                continue
            lo, hi = max(0.0, min(u1, u2)), min(1.0, max(u1, u2))
            if hi - lo < min_overlap:
                continue
            score = abs(offset - 0.5 * (w_min + w_max))
            if best is None or score < best[0]:
                best = (score, j, offset, lo, hi)
        if best is None:
            continue
        _, j, offset, lo, hi = best
        b = leftovers[j]
        used.add(i)
        used.add(j)

        def lerp(pa1, pa2, pb1, pb2, t):
            pa = [pa1[0] + (pa2[0] - pa1[0]) * t, pa1[1] + (pa2[1] - pa1[1]) * t]
            pb = [pb1[0] + (pb2[0] - pb1[0]) * t, pb1[1] + (pb2[1] - pb1[1]) * t]
            return [(pa[0] + pb[0]) / 2.0, (pa[1] + pb[1]) / 2.0]

        pairs.append({
            "start": lerp(a["p1"], a["p2"], b["p1"], b["p2"], lo),
            "end": lerp(a["p1"], a["p2"], b["p1"], b["p2"], hi),
            "width": round(offset / 50.0) * 50,
        })

    cl_path = out_path(cfg, "beam_centerline_result.json")
    cl = json.loads(cl_path.read_text(encoding="utf-8"))
    existing = cl.get("centerlines", [])
    next_id = max((int(str(c["id"])[1:]) for c in existing if str(c.get("id", "")).startswith("B")), default=0)

    for pair in pairs:
        next_id += 1
        s, e = pair["start"], pair["end"]
        length = math.hypot(e[0] - s[0], e[1] - s[1])
        angle = angle_of(s, e)
        existing.append({
            "id": f"B{next_id:03d}",
            "orientation": "vertical" if 45.0 < angle < 135.0 else "horizontal",
            "angle_deg": round(angle, 2),
            "width": float(pair["width"]),
            "start": [round(s[0], 2), round(s[1], 2)],
            "end": [round(e[0], 2), round(e[1], 2)],
            "length": round(length, 1),
            "source_indices": [],
            "added_by_leftover_pairing": True,
        })

    cl["centerlines"] = existing
    cl["centerline_count"] = len(existing)
    cl_path.write_text(json.dumps(cl, ensure_ascii=False, indent=1), encoding="utf-8")

    consumed = set(used)
    for i, obj in enumerate(leftover_objects):
        if i in consumed:
            try:
                obj.Delete()
            except Exception:
                pass
    print("paired:", len(pairs), "unresolved_lines:", len(leftovers) - len(used))
    print("centerline_count:", len(existing))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
