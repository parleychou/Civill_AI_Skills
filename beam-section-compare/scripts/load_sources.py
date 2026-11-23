"""Load and normalize the two sides of a beam-section comparison."""
from __future__ import annotations

import json
import math
from pathlib import Path


def _seg(x1, y1, x2, y2):
    L = math.hypot(x2 - x1, y2 - y1) or 1e-9
    return (x2 - x1) / L, (y2 - y1) / L, L


def load_drawing_json(segments_path: str, members_path: str, name: str = "") -> dict:
    """Output of dwg-floor-to-gama-model: 04_beam_segments.json + 03_members.json."""
    seg = json.loads(Path(segments_path).read_text(encoding="utf-8"))
    mem = json.loads(Path(members_path).read_text(encoding="utf-8"))
    beams = []
    for s in seg["segments"]:
        ux, uy, L = _seg(*s["start"], *s["end"])
        beams.append({
            "id": s["id"], "mark": s.get("mark", ""),
            "section": s.get("section"), "source": s.get("section_source", ""),
            "start": s["start"], "end": s["end"],
            "angle_deg": math.degrees(math.atan2(uy, ux)) % 180.0,
            "width": s.get("width", s.get("draw_width")),
            "orig_candidates": s.get("orig_candidates", []),
        })
    return {
        "name": name or seg.get("document", "drawing"),
        "beams": beams,
        "columns": [{"center": c["center"], "b": c["b"], "h": c["h"]} for c in mem["columns"]],
    }


def load_gama_dump(beams_path: str, columns_path: str, name: str = "") -> dict:
    """Lines printed by assets/gama_dump_floor.cs: B|idx|x1|y1|x2|y2|b|h and C|idx|x|y|b|h."""
    def rows(path, tags):
        if isinstance(tags, str):
            tags = (tags,)
        out = []
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            parts = line.strip().split("|")
            if len(parts) >= 3 and parts[0] in tags:
                out.append([float(v) for v in parts[2:]])
        return out

    beams = []
    for i, r in enumerate(rows(beams_path, ("B", "Y"))):
        x1, y1, x2, y2, b, h = r[:6]
        ux, uy, L = _seg(x1, y1, x2, y2)
        beams.append({
            "id": f"Y{i}", "mark": "", "section": [b, h], "source": "model",
            "start": [x1, y1], "end": [x2, y2],
            "angle_deg": math.degrees(math.atan2(uy, ux)) % 180.0,
            "width": b, "orig_candidates": [],
        })
    columns = [{"center": [r[0], r[1]], "b": r[2], "h": r[3]}
               for r in rows(columns_path, "C")]
    return {"name": name or "YJK standard floor", "beams": beams, "columns": columns}


def load_beams_json(path: str, name: str = "") -> dict:
    """Generic list: [{id, mark, section:[b,h], start:[x,y], end:[x,y]}] (+ optional columns)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("beams", data) if isinstance(data, dict) else data
    beams = []
    for i, s in enumerate(items):
        ux, uy, L = _seg(*s["start"], *s["end"])
        beams.append({
            "id": s.get("id", f"B{i}"), "mark": s.get("mark", ""),
            "section": s.get("section"), "source": s.get("source", s.get("section_source", "")),
            "start": [float(s["start"][0]), float(s["start"][1])],
            "end": [float(s["end"][0]), float(s["end"][1])],
            "angle_deg": s.get("angle_deg", math.degrees(math.atan2(uy, ux)) % 180.0),
            "width": s.get("width"), "orig_candidates": s.get("orig_candidates", []),
        })
    columns = data.get("columns", []) if isinstance(data, dict) else []
    columns = [{"center": c["center"], "b": c["b"], "h": c["h"]} for c in columns]
    return {"name": name or str(path), "beams": beams, "columns": columns}


def load_side(spec: dict) -> dict:
    kind = spec.get("kind", "drawing_json")
    name = spec.get("name", "")
    if kind == "drawing_json":
        return load_drawing_json(spec["segments"], spec["members"], name)
    if kind == "gama_dump":
        return load_gama_dump(spec["beams"], spec["columns"], name)
    if kind == "beams_json":
        return load_beams_json(spec["path"], name)
    raise ValueError(f"unknown source kind: {kind}")
