from __future__ import annotations

"""beam-anchor — put every beam axis on its support WITHOUT rotating it.

Axis rules (16G101-1 modelling convention):

  * **Primary beam (KL/WKL/...)** — the axis must pass through the **column centre**.
    The column centre is usually a little off the drawn midline (梁偏心), so the axis is
    **translated** sideways by that offset and never rotated: a pure translation keeps the
    axis parallel to the two edge lines, which is the invariant the drawing guarantees.
  * **Secondary beam (L/LL/...)** — the endpoint goes to the **centreline of the beam that
    supports it**, preferring a primary beam, then the wider beam (上一级次梁).
  * **Cantilever / free end** — the endpoint keeps its raw geometric position.

Axis direction always comes from the drawn double-line centreline
(`source_centerline_start → source_centerline_end`), which is parallel to the edge lines by
construction. Endpoints may move along that axis, plus the single lateral translation above.
A beam is never "snapped" to a raw column centre one end at a time -- that tilts X-direction
secondary beams by up to half a column width.
"""

import io
import json
import math
import sys

from pingfa_config import load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

MAIN_PREFIXES = ("KL", "WKL", "KBL", "KZL", "TZL", "JZL")


def is_main_mark(mark: str) -> bool:
    text = str(mark or "").strip().upper()
    return any(text.startswith(p) for p in MAIN_PREFIXES)


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    tol = cfg.get("tolerances") or {}
    opts = cfg.get("options") or {}
    radius = float(tol.get("anchor_search_radius", 1800.0))
    back = float(tol.get("anchor_back_tolerance", 900.0))
    perp_tol = float(tol.get("anchor_perp_tol", 460.0))
    shift_primary = bool(opts.get("anchor_primary_to_column_centre", True))

    run_json = out_path(cfg, "beam_run_rebuild_result.json")
    data = json.loads(run_json.read_text(encoding="utf-8"))
    items = data.get("items", [])
    columns = json.loads(out_path(cfg, "column_recognition_result.json").read_text(encoding="utf-8")).get("columns", [])

    primary_shifted = secondary_ends = free_ends = collapsed = 0
    max_shift = 0.0
    max_angle_dev = 0.0

    for item in items:
        src_a = item.get("source_centerline_start") or item.get("start")
        src_b = item.get("source_centerline_end") or item.get("end")
        if not src_a or not src_b:
            continue
        ax, ay = float(src_a[0]), float(src_a[1])
        bx, by = float(src_b[0]), float(src_b[1])
        length = math.hypot(bx - ax, by - ay)
        if length < 500.0:
            continue
        ux, uy = (bx - ax) / length, (by - ay) / length
        nx, ny = -uy, ux
        is_main = is_main_mark(item.get("assigned_mark", ""))

        def along(pt, ox, oy):
            return (float(pt[0]) - ox) * ux + (float(pt[1]) - oy) * uy

        def lateral(pt):
            return (float(pt[0]) - ax) * nx + (float(pt[1]) - ay) * ny

        # ---------- supports at each end ----------
        col_hit: dict[str, tuple[float, float]] = {}      # side -> (axial, lateral)
        beam_hit: dict[str, float] = {}                   # side -> axial
        for side in ("start", "end"):
            pt = item[side]
            s_now = along(pt, ax, ay)
            lo, hi = (s_now - back, s_now + radius) if side == "start" else (s_now - radius, s_now + back)

            best = None
            for col in columns:
                cx, cy = col["center"]
                lat = lateral((cx, cy))
                if abs(lat) > perp_tol:
                    continue
                sa = along((cx, cy), ax, ay)
                if not (lo <= sa <= hi):
                    continue
                score = abs(sa - s_now) + abs(lat) * 2.0
                if best is None or score < best[0]:
                    best = (score, sa, lat)
            if best:
                col_hit[side] = (best[1], best[2])

            best_beam = None
            for other in items:
                if other is item:
                    continue
                oa, ob = other["start"], other["end"]
                dx, dy = float(ob[0]) - float(oa[0]), float(ob[1]) - float(oa[1])
                olen = math.hypot(dx, dy)
                if olen <= 0 or abs(ux * dx + uy * dy) / olen > 0.92:
                    continue
                den = ux * dy - uy * dx
                if abs(den) < 1e-9:
                    continue
                t = ((float(oa[0]) - ax) * dy - (float(oa[1]) - ay) * dx) / den
                ix, iy = ax + t * ux, ay + t * uy
                uu = ((ix - float(oa[0])) * dx + (iy - float(oa[1])) * dy) / (olen * olen)
                if not (-0.05 <= uu <= 1.05) or not (lo <= t <= hi):
                    continue
                key = (0 if is_main_mark(other.get("assigned_mark", "")) else 1,
                       -float(other.get("width") or 0.0), abs(t - s_now))
                if best_beam is None or key < best_beam[0]:
                    best_beam = (key, t)
            if best_beam:
                beam_hit[side] = best_beam[1]

        # ---------- primary beam: translate the axis onto the column centre(s) ----------
        shift = 0.0
        if is_main and shift_primary and col_hit:
            shift = sum(v[1] for v in col_hit.values()) / len(col_hit)
            if abs(shift) > 1e-6:
                ax, ay = ax + shift * nx, ay + shift * ny
                bx, by = bx + shift * nx, by + shift * ny
                primary_shifted += 1
                max_shift = max(max_shift, abs(shift))

        # axial coordinates are invariant under a perpendicular translation of the origin
        def resolve(side: str, fallback: float) -> float:
            nonlocal secondary_ends, free_ends
            if side in col_hit:
                return col_hit[side][0]
            if side in beam_hit:
                secondary_ends += 1
                return beam_hit[side]
            free_ends += 1
            return fallback

        s_a = resolve("start", 0.0)
        s_b = resolve("end", length)
        if s_a > s_b:
            s_a, s_b = s_b, s_a
        if s_b - s_a < 300.0:
            # both ends landed on the same support (short beam / one wide column): keep the
            # drawn extent rather than collapsing the beam to a point
            s_a, s_b = 0.0, length
            collapsed += 1

        item["start"] = [round(ax + s_a * ux, 2), round(ay + s_a * uy, 2)]
        item["end"] = [round(ax + s_b * ux, 2), round(ay + s_b * uy, 2)]
        item["draw_start"] = item["start"]
        item["draw_end"] = item["end"]

        ang_src = math.degrees(math.atan2(by - ay, bx - ax)) % 180.0
        ang_new = math.degrees(math.atan2(item["end"][1] - item["start"][1],
                                          item["end"][0] - item["start"][0])) % 180.0
        d = abs(ang_src - ang_new) % 180.0
        max_angle_dev = max(max_angle_dev, min(d, 180.0 - d))

    run_json.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("segments:", len(items))
    print("primary_axis_translated_to_column:", primary_shifted, "max_shift_mm:", round(max_shift, 1))
    print("secondary_ended_on_support_beam:", secondary_ends, "free_ends:", free_ends)
    print("collapsed_guarded:", collapsed)
    print("max_axis_angle_deviation_deg:", round(max_angle_dev, 4), "(0 = axis parallel to edge lines)")

    if opts.get("redraw_after_anchor", True):
        try:
            from pyautocad import APoint, Autocad
            acad = Autocad(create_if_not_exists=False)
            doc = acad.doc
            for layer in ("beam_centerline_auto", "beam_run_auto"):
                for obj in [o for o in doc.ModelSpace if str(getattr(o, "Layer", "")) == layer]:
                    obj.Delete()
            drawn = 0
            for item in items:
                s_pt, e_pt = item["start"], item["end"]
                for layer in ("beam_centerline_auto", "beam_run_auto"):
                    line = doc.ModelSpace.AddLine(APoint(s_pt[0], s_pt[1], 0), APoint(e_pt[0], e_pt[1], 0))
                    line.Layer = layer
                drawn += 1
            print("redrawn:", drawn)
        except Exception as exc:
            print("redraw_skipped:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
