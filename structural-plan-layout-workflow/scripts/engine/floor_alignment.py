# -*- coding: utf-8 -*-
import math
import statistics


def _midpoint(start, end):
    return [
        (float(start[0]) + float(end[0])) / 2.0,
        (float(start[1]) + float(end[1])) / 2.0,
    ]


def _round_point(point):
    return [round(float(point[0]), 3), round(float(point[1]), 3)]


def _consensus_offset(ref_vals, tgt_vals, tol=25.0):
    if not ref_vals or not tgt_vals:
        return 0.0, 0
    def _uniq(vals):
        out = []
        for v in sorted(vals):
            if not out or abs(v - out[-1]) > 10.0:
                out.append(v)
        return out
    r_u, t_u = _uniq(ref_vals), _uniq(tgt_vals)
    buckets = {}
    for rv in r_u:
        for tv in t_u:
            diff = rv - tv
            buckets.setdefault(int(round(diff / 5.0)), []).append(diff)
    best_count, best_off = 0, 0.0
    for vals in buckets.values():
        cand = statistics.median(vals)
        matched = []
        for tv in t_u:
            shifted = tv + cand
            nearest = min(r_u, key=lambda rv: abs(rv - shifted))
            if abs(nearest - shifted) <= tol:
                matched.append(nearest - tv)
        if len(matched) > best_count or (len(matched) == best_count and abs(cand) < abs(best_off)):
            best_count = len(matched)
            best_off = float(statistics.median(matched)) if matched else cand
    return round(best_off, 3), best_count


def compute_axis_alignment_translation(reference_axes, target_axes):
    if not reference_axes or not target_axes:
        raise ValueError("no axes found for floor alignment")

    def _split_vh(axes):
        vx, hy = [], []
        for a in axes:
            s, e = a["start"], a["end"]
            ang = math.degrees(math.atan2(float(e[1]) - float(s[1]), float(e[0]) - float(s[0]))) % 180.0
            m = _midpoint(s, e)
            if abs(ang - 90.0) <= 2.0:
                vx.append(m[0])
            elif ang <= 2.0 or ang >= 178.0:
                hy.append(m[1])
        return vx, hy

    ref_vx, ref_hy = _split_vh(reference_axes)
    tgt_vx, tgt_hy = _split_vh(target_axes)
    dx_c, vx_m = _consensus_offset(ref_vx, tgt_vx, tol=25.0)
    dy_c, hy_m = _consensus_offset(ref_hy, tgt_hy, tol=25.0)
    if vx_m >= 2 and hy_m >= 2:
        return {"dx": dx_c, "dy": dy_c, "matched_axes": vx_m + hy_m}

    reference_midpoints = [_midpoint(axis["start"], axis["end"]) for axis in reference_axes]
    target_midpoints = [_midpoint(axis["start"], axis["end"]) for axis in target_axes]
    reference_x = [point[0] for point in reference_midpoints]
    reference_y = [point[1] for point in reference_midpoints]
    target_x = [point[0] for point in target_midpoints]
    target_y = [point[1] for point in target_midpoints]
    dx = statistics.median(reference_x) - statistics.median(target_x)
    dy = statistics.median(reference_y) - statistics.median(target_y)
    return {"dx": round(dx, 3), "dy": round(dy, 3), "matched_axes": min(len(reference_axes), len(target_axes))}


def translate_point(point, transform):
    return _round_point([float(point[0]) + float(transform["dx"]), float(point[1]) + float(transform["dy"])])


def _translate_beam(beam, transform):
    translated = dict(beam)
    translated["start"] = translate_point(beam["start"], transform)
    translated["end"] = translate_point(beam["end"], transform)
    translated["centerline"] = [translated["start"], translated["end"]]
    return translated


def _translate_axis(axis, transform):
    translated = dict(axis)
    translated["start"] = translate_point(axis["start"], transform)
    translated["end"] = translate_point(axis["end"], transform)
    return translated


def _translate_column(column, transform):
    translated = dict(column)
    translated["center"] = translate_point(column["center"], transform)
    if column.get("outline"):
        translated["outline"] = [translate_point(point, transform) for point in column["outline"]]
    return translated


def _translate_polygon_payload(payload, transform, polygon_key="polygon", center_key="center"):
    translated = dict(payload)
    translated[polygon_key] = [translate_point(point, transform) for point in payload.get(polygon_key, [])]
    if payload.get(center_key):
        translated[center_key] = translate_point(payload[center_key], transform)
    return translated


def translate_floor_layout(layout, transform):
    translated = dict(layout)
    translated["alignment_transform"] = dict(transform)
    translated["axes"] = [_translate_axis(axis, transform) for axis in layout.get("axes", [])]
    translated["columns"] = [_translate_column(column, transform) for column in layout.get("columns", [])]
    translated["boundary_polygon"] = [translate_point(point, transform) for point in layout.get("boundary_polygon", [])]
    translated["main_beams"] = [_translate_beam(beam, transform) for beam in layout.get("main_beams", [])]
    translated["validation_beams"] = [_translate_beam(beam, transform) for beam in layout.get("validation_beams", [])]
    translated["cantilever_beams"] = [_translate_beam(beam, transform) for beam in layout.get("cantilever_beams", [])]
    translated["edge_beams"] = [_translate_beam(beam, transform) for beam in layout.get("edge_beams", [])]
    translated["secondary_beams"] = [_translate_beam(beam, transform) for beam in layout.get("secondary_beams", [])]
    translated["beams"] = [_translate_beam(beam, transform) for beam in layout.get("beams", [])]
    translated["broken_beam_segments"] = [_translate_beam(segment, transform) for segment in layout.get("broken_beam_segments", [])]
    translated["slabs"] = [_translate_polygon_payload(slab, transform) for slab in layout.get("slabs", [])]
    translated["walls"] = [_translate_polygon_payload(wall, transform, polygon_key="polygon", center_key="center") for wall in layout.get("walls", [])]
    translated["wall_centerlines"] = [_translate_beam(wall, transform) for wall in layout.get("wall_centerlines", [])]
    return translated
