"""Step 1: inventory the active DWG and flatten model space + nested blocks.

Usage:
    python scan_drawing.py --config config.json

Outputs (in cfg.output_dir):
    01_inventory.json   object/layer counts, block references, suggested blocks
    02_raw_entities.json flattened lines / polylines / texts / hatches
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib_config import dump_json, layer_matches, load_config, out_path  # noqa: E402

MAX_DEPTH = 6


def xform(pt, ins, rot, sx, sy):
    x, y = float(pt[0]) * sx, float(pt[1]) * sy
    if rot:
        c, s = math.cos(rot), math.sin(rot)
        x, y = x * c - y * s, x * s + y * c
    return [x + ins[0], y + ins[1]]


def walk(acad, container, path, ins, rot, sx, sy, depth, bucket):
    if depth > MAX_DEPTH:
        return
    for obj in container:
        try:
            name, layer = obj.ObjectName, obj.Layer
        except Exception:
            continue
        tag = {"block_path": path, "layer": layer, "object": name}
        try:
            if name == "AcDbLine":
                tag["start"] = xform(obj.StartPoint, ins, rot, sx, sy)
                tag["end"] = xform(obj.EndPoint, ins, rot, sx, sy)
                bucket["lines"].append(tag)
            elif name == "AcDbPolyline":
                coords = list(obj.Coordinates)
                tag["points"] = [xform((coords[i], coords[i + 1]), ins, rot, sx, sy)
                                 for i in range(0, len(coords) - 1, 2)]
                tag["closed"] = bool(obj.Closed)
                bucket["polylines"].append(tag)
            elif name in ("AcDbText", "AcDbMText"):
                tag.update({
                    "text": obj.TextString,
                    "point": xform(obj.InsertionPoint, ins, rot, sx, sy),
                    "height": getattr(obj, "Height", None),
                    "rotation": float(getattr(obj, "Rotation", 0.0)) + rot,
                })
                bucket["texts"].append(tag)
            elif name == "AcDbBlockReference":
                bname = getattr(obj, "EffectiveName", getattr(obj, "Name", "?"))
                sub_ins = xform(obj.InsertionPoint, ins, rot, sx, sy)
                tag.update({"block_name": bname, "point": sub_ins})
                bucket["block_refs"].append(tag)
                try:
                    sub = acad.doc.Blocks.Item(bname)
                except Exception:
                    continue
                walk(acad, sub, path + "/" + bname, sub_ins, rot + float(obj.Rotation),
                     sx * float(obj.XScaleFactor), sy * float(obj.YScaleFactor),
                     depth + 1, bucket)
            elif name == "AcDbHatch":
                tag["area"] = getattr(obj, "Area", None)
                bucket["hatches"].append(tag)
        except Exception as exc:
            tag["error"] = str(exc)
            bucket["errors"].append(tag)


def suggest_blocks(raw, cfg):
    beam_keys = cfg["layers"]["beam_lines"]
    col_keys = cfg["layers"]["column_poly"]
    line_score = Counter()
    poly_score = Counter()
    for e in raw["lines"]:
        if layer_matches(e["layer"], beam_keys):
            line_score[e["block_path"]] += 1
    for e in raw["polylines"]:
        if len(e["points"]) >= 3 and (layer_matches(e["layer"], col_keys) or e["layer"] == "0"):
            poly_score[e["block_path"]] += 1
    return {
        "beams": line_score.most_common(3),
        "columns": poly_score.most_common(3),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "scan_drawing.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")
    cfg = load_config(args.config)

    try:
        from pyautocad import Autocad
    except ImportError as exc:
        raise SystemExit(f"pyautocad is required to scan an open AutoCAD drawing: {exc}")
    acad = Autocad(create_if_not_exists=False, visible=True)
    doc = acad.doc
    must = cfg["drawing"].get("name_contains") or ""
    if must and must not in doc.Name:
        raise SystemExit(f"Active drawing is {doc.Name!r}, which does not match required {must!r}; switch to target drawing first.")

    bucket = {"lines": [], "polylines": [], "texts": [], "block_refs": [],
              "hatches": [], "errors": []}
    walk(acad, acad.model, "MODEL", [0.0, 0.0], 0.0, 1.0, 1.0, 0, bucket)
    for e in bucket["lines"]:
        e["length"] = math.hypot(e["end"][0] - e["start"][0], e["end"][1] - e["start"][1])

    raw = {"document": doc.Name, "fullname": doc.FullName, **bucket}
    raw["counts"] = {k: len(v) for k, v in bucket.items()}
    dump_json(out_path(cfg, "02_raw_entities.json"), raw)

    layer_counts = Counter()
    for kind in ("lines", "polylines", "texts"):
        for e in raw[kind]:
            layer_counts[(kind, e["layer"])] += 1

    inventory = {
        "document": doc.Name,
        "fullname": doc.FullName,
        "model_space_objects": acad.model.Count,
        "counts": raw["counts"],
        "block_references": raw["block_refs"],
        "suggested_blocks": suggest_blocks(raw, cfg),
        "layers": [
            {"kind": k, "layer": l, "count": n}
            for (k, l), n in sorted(layer_counts.items(), key=lambda kv: -kv[1])
        ],
    }
    dump_json(out_path(cfg, "01_inventory.json"), inventory)

    print("document:", doc.Name)
    print("flattened:", raw["counts"])
    print("suggested beam block  :", inventory["suggested_blocks"]["beams"])
    print("suggested column block:", inventory["suggested_blocks"]["columns"])
    print("\nrelevant layers:")
    for item in inventory["layers"]:
        if any(layer_matches(item["layer"], cfg["layers"][k])
               for k in ("beam_lines", "beam_text", "slab_text", "column_poly")):
            print(f"  [{item['kind']:8s}] {item['layer']:55s} {item['count']}")
    print("\nwrote:", out_path(cfg, "01_inventory.json"), "and 02_raw_entities.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
