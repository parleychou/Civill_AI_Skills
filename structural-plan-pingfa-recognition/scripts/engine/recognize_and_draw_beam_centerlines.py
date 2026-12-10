from __future__ import annotations

import io
import json
import math
import sys

from pyautocad import ACAD, APoint, Autocad

from beam_recognition import BeamCenterline, BeamLine, pair_beam_lines
from pingfa_config import (
    activate_main_doc,
    affine_apply,
    clear_layer,
    ensure_layer,
    entity_polyline_points,
    iter_space_entities,
    layer_matches,
    load_config,
    out_path,
)

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

CENTER_LAYER = "beam_centerline_auto"
ID_LAYER = "beam_id_auto"
UNPAIRED_LAYER = "beam_unpaired_auto"
LAYER_COLORS = {
    CENTER_LAYER: 1,
    ID_LAYER: 1,
    UNPAIRED_LAYER: 6,
}
TEXT_HEIGHT = 180.0


def extract_beam_lines(doc, cfg: dict) -> list[BeamLine]:
    inc = cfg["layers"].get("beam_line", ["S-BEAM", "BEAM-I", "BEAM-LINE", "BEAM"])
    exc = cfg["layers"].get("beam_line_exclude", ["TEXT", "DIM", "REBAR", "RBAR", "LABEL", "AUTO", "AXIS"])
    allowed_blocks = cfg.get("blocks", {}).get("beam") or None
    max_depth = int(cfg.get("options", {}).get("max_block_depth", 6))

    raw: list[BeamLine] = []
    seen: set[tuple[int, int, int, int]] = set()
    for obj, layer, tf, _stack in iter_space_entities(doc, allowed_blocks=allowed_blocks, max_depth=max_depth):
        if not layer_matches(layer, inc, exc):
            continue
        obj_name = getattr(obj, "ObjectName", "")
        segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
        if obj_name == "AcDbLine":
            try:
                p1 = affine_apply(tf, (float(obj.StartPoint[0]), float(obj.StartPoint[1])))
                p2 = affine_apply(tf, (float(obj.EndPoint[0]), float(obj.EndPoint[1])))
                segs.append((p1, p2))
            except Exception:
                continue
        elif obj_name in {"AcDbPolyline", "AcDb2dPolyline"}:
            try:
                pts = [affine_apply(tf, pt) for pt in entity_polyline_points(obj)]
            except Exception:
                continue
            for a, b in zip(pts, pts[1:]):
                segs.append((a, b))
        for p1, p2 in segs:
            if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < 150.0:
                continue
            a, b = sorted((p1, p2))
            key = (round(a[0] / 5.0), round(a[1] / 5.0), round(b[0] / 5.0), round(b[1] / 5.0))
            if key in seen:
                continue
            seen.add(key)
            raw.append(BeamLine(p1, p2))
    return raw


def draw_centerline(model, beam: BeamCenterline, label: str) -> None:
    line = model.AddLine(
        APoint(beam.start[0], beam.start[1], 0),
        APoint(beam.end[0], beam.end[1], 0),
    )
    line.Layer = CENTER_LAYER
    mx = (beam.start[0] + beam.end[0]) / 2.0
    my = (beam.start[1] + beam.end[1]) / 2.0
    text = model.AddText(label, APoint(mx, my, 0), TEXT_HEIGHT)
    text.Layer = ID_LAYER
    text.Alignment = ACAD.acAlignmentMiddleCenter
    text.TextAlignmentPoint = APoint(mx, my, 0)
    angle_deg = beam.angle_deg
    if angle_deg > 90.0:
        angle_deg -= 180.0
    text.Rotation = math.radians(angle_deg)


def draw_unpaired(model, line: BeamLine) -> None:
    entity = model.AddLine(
        APoint(line.start[0], line.start[1], 0),
        APoint(line.end[0], line.end[1], 0),
    )
    entity.Layer = UNPAIRED_LAYER


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)
    result_json = out_path(cfg, "beam_centerline_result.json")

    for layer_name in (CENTER_LAYER, ID_LAYER, UNPAIRED_LAYER):
        ensure_layer(doc, layer_name, LAYER_COLORS[layer_name])
        clear_layer(doc, layer_name)

    raw_lines = extract_beam_lines(doc, cfg)
    tols = cfg.get("tolerances", {})
    w_min = float(tols.get("beam_width_min", 120.0))
    w_max = float(tols.get("beam_width_max", 1200.0))

    beams = pair_beam_lines(
        raw_lines,
        width_min=w_min,
        width_max=w_max,
        tol_len=120.0,
        tol_angle=2.0,
    )
    beams.sort(
        key=lambda b: (
            0 if b.orientation == "horizontal" else 1 if b.orientation == "vertical" else 2,
            round(-(b.start[1] + b.end[1]) / 2.0, 2),
            round((b.start[0] + b.end[0]) / 2.0, 2),
        )
    )

    used_indices = {idx for beam in beams for idx in beam.source_indices}
    unpaired = [line for idx, line in enumerate(raw_lines) if idx not in used_indices]

    records = []
    for idx, beam in enumerate(beams, start=1):
        bid = f"B{idx:03d}"
        draw_centerline(doc.ModelSpace, beam, bid)
        records.append(
            {
                "id": bid,
                "orientation": beam.orientation,
                "angle_deg": round(beam.angle_deg, 2),
                "width": round(beam.width, 2),
                "start": [round(beam.start[0], 2), round(beam.start[1], 2)],
                "end": [round(beam.end[0], 2), round(beam.end[1], 2)],
                "length": round(math.hypot(beam.end[0] - beam.start[0], beam.end[1] - beam.start[1]), 2),
                "source_indices": beam.source_indices,
            }
        )

    for line in unpaired:
        draw_unpaired(doc.ModelSpace, line)

    payload = {
        "document": doc.Name,
        "source_layers": cfg["layers"].get("beam_line", []),
        "source_blocks": cfg.get("blocks", {}).get("beam", []),
        "raw_line_count": len(raw_lines),
        "centerline_count": len(records),
        "unpaired_count": len(unpaired),
        "centerlines": records,
    }
    result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("document:", doc.Name)
    print("raw_line_count:", len(raw_lines))
    print("centerline_count:", len(records))
    print("unpaired_count:", len(unpaired))
    print("json:", result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
