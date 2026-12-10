from __future__ import annotations

"""Weak-model-friendly structural draft & project inspector.

Scans a project folder for structural DWGs, calculation DWGs, and YDB models,
optionally inspects the currently open AutoCAD DWG layers/blocks/Pingfa text samples,
and generates a ready-to-confirm starter pingfa_config.json.
"""

import argparse
import io
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ENGINE_DIR = Path(__file__).resolve().parent / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from pingfa_config import DEFAULT_CONFIG, _deep_merge, strip_layer_prefix  # noqa: E402
from pingfa_parser import classify_draft_text  # noqa: E402

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


def inspect_ydb_file(ydb_path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"path": str(ydb_path), "name": ydb_path.name, "std_floors": [], "error": None}
    try:
        conn = sqlite3.connect(str(ydb_path))
        cur = conn.cursor()
        cur.execute("SELECT ID, No_, Height FROM tblStdFlr ORDER BY No_")
        floors = cur.fetchall()
        for fid, fno, fh in floors:
            def _cnt(tbl: str) -> int:
                try:
                    cur.execute(f"SELECT COUNT(*) FROM {tbl} WHERE StdFlrID=?", (fid,))
                    return int(cur.fetchone()[0])
                except Exception:
                    return 0

            info["std_floors"].append(
                {
                    "stdflr_id": int(fid),
                    "floor_no": int(fno),
                    "height_mm": float(fh or 0.0),
                    "columns": _cnt("tblColSeg"),
                    "beams": _cnt("tblBeamSeg"),
                    "walls": _cnt("tblWallSeg"),
                    "slabs": _cnt("tblSlab"),
                }
            )
        conn.close()
    except Exception as exc:
        info["error"] = str(exc)
    return info


def classify_dwg_filename(name: str) -> str:
    low = name.lower()
    if "beam" in low and ("calc" in low or "5f" in low or "配筋" in low):
        return "beam_calc_candidate"
    if "slab" in low and ("calc" in low or "5f" in low or "配筋" in low):
        return "slab_calc_candidate"
    if any(k in low for k in ("s20", "s30", "s40", "s50", "结构平面", "梁平法", "板配筋", "平面实施", "柱平法")):
        return "structural_plan_candidate"
    if any(k in low for k in ("a10", "建筑")):
        return "architectural_plan"
    return "other_dwg"


def scan_project_dir(project_dir: Path) -> dict[str, Any]:
    dwgs = []
    ydbs = []
    for p in sorted(project_dir.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        rel = str(p.relative_to(project_dir))
        if ext == ".dwg":
            dwgs.append({"name": p.name, "relative_path": rel, "path": str(p), "role": classify_dwg_filename(p.name), "size_kb": round(p.stat().st_size / 1024.0, 1)})
        elif ext == ".ydb":
            ydbs.append(inspect_ydb_file(p))
    return {
        "project_dir": str(project_dir.resolve()),
        "dwg_count": len(dwgs),
        "ydb_count": len(ydbs),
        "dwgs": dwgs,
        "ydbs": ydbs,
    }


def inspect_live_autocad(max_entities: int = 25000) -> dict[str, Any]:
    try:
        from pyautocad import Autocad
        from pingfa_config import entity_text_string, iter_space_entities
    except Exception as exc:
        return {"connected": False, "error": f"pyautocad unavailable: {exc}"}

    try:
        acad = Autocad(create_if_not_exists=False)
        doc = acad.doc
        open_docs = []
        for d in acad.app.Documents:
            try:
                open_docs.append(str(d.Name))
            except Exception:
                continue
    except Exception as exc:
        return {"connected": False, "error": f"AutoCAD not reachable: {exc}"}

    layer_counts: Counter = Counter()
    norm_layer_counts: Counter = Counter()
    block_counts: Counter = Counter()
    pingfa_samples: dict[str, list[dict]] = defaultdict(list)
    layer_pingfa_hits: dict[str, Counter] = defaultdict(Counter)

    scanned = 0
    for obj, layer, _tf, stack in iter_space_entities(doc, max_depth=4):
        scanned += 1
        if scanned > max_entities:
            break
        layer_counts[layer] += 1
        norm = strip_layer_prefix(layer)
        norm_layer_counts[norm] += 1
        if stack:
            block_counts[stack[0]] += 1
        obj_name = getattr(obj, "ObjectName", "")
        if obj_name in {"AcDbText", "AcDbMText"}:
            txt = entity_text_string(obj).strip()
            if not txt:
                continue
            cls = classify_draft_text(txt)
            if cls != "other":
                layer_pingfa_hits[norm][cls] += 1
                if len(pingfa_samples[cls]) < 8:
                    pingfa_samples[cls].append({"layer": layer, "norm_layer": norm, "block": stack[0] if stack else "", "text": txt[:80]})

    return {
        "connected": True,
        "active_document": doc.Name,
        "open_documents": open_docs,
        "entities_scanned": scanned,
        "top_blocks": block_counts.most_common(20),
        "top_normalized_layers": norm_layer_counts.most_common(40),
        "pingfa_layer_summary": {k: dict(v) for k, v in sorted(layer_pingfa_hits.items())},
        "pingfa_text_samples": dict(pingfa_samples),
    }


def build_starter_config(scan: dict[str, Any], cad_info: dict[str, Any] | None) -> dict[str, Any]:
    cfg = _deep_merge(DEFAULT_CONFIG, {})
    proj_dir = Path(scan["project_dir"])
    cfg["project_name"] = proj_dir.name
    cfg["work_dir"] = "."
    cfg["output_dir"] = "./pingfa_out"

    # Pick default main DWG candidate
    struct_dwgs = [d for d in scan["dwgs"] if d["role"] == "structural_plan_candidate"]
    if struct_dwgs:
        cfg["main_dwg"] = struct_dwgs[0]["name"]
        cfg["main_dwg_match"] = Path(struct_dwgs[0]["name"]).stem
    elif cad_info and cad_info.get("connected"):
        cfg["main_dwg"] = cad_info["active_document"]
        cfg["main_dwg_match"] = Path(cad_info["active_document"]).stem

    beam_calc = [d for d in scan["dwgs"] if d["role"] == "beam_calc_candidate"]
    if beam_calc:
        cfg["beam_calc_dwg"] = beam_calc[0]["name"]
    slab_calc = [d for d in scan["dwgs"] if d["role"] == "slab_calc_candidate"]
    if slab_calc:
        cfg["slab_calc_dwg"] = slab_calc[0]["name"]

    if scan["ydbs"]:
        ydb = scan["ydbs"][0]
        cfg["ydb_path"] = str(Path(ydb["path"]).relative_to(proj_dir)) if Path(ydb["path"]).is_relative_to(proj_dir) else ydb["path"]
        if ydb["std_floors"]:
            best_flr = max(ydb["std_floors"], key=lambda f: f["beams"] + f["columns"])
            cfg["ydb_floor_no"] = best_flr["floor_no"]
            cfg["ydb_stdflr_id"] = best_flr["stdflr_id"]

    # Refine layer hints from live CAD if available
    if cad_info and cad_info.get("connected"):
        hits = cad_info.get("pingfa_layer_summary") or {}
        beam_txt_layers = [l for l, c in hits.items() if any(k.startswith("beam:") for k in c)]
        slab_txt_layers = [l for l, c in hits.items() if any(k.startswith("slab") for k in c)]
        col_txt_layers = [l for l, c in hits.items() if any(k.startswith("column_mark:") for k in c)]
        if beam_txt_layers:
            cfg["layers"]["beam_text"] = sorted(set(beam_txt_layers))
        if slab_txt_layers:
            cfg["layers"]["slab_text"] = sorted(set(slab_txt_layers))
        if col_txt_layers:
            cfg["layers"]["column_text"] = sorted(set(col_txt_layers))

    return cfg


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect a structural project folder and/or live AutoCAD draft for Pingfa recognition.")
    parser.add_argument("--project-dir", default=".", help="Project folder containing structural DWGs and optional YDB/calc DWGs.")
    parser.add_argument("--inspect-cad", action="store_true", help="Connect to active AutoCAD session to inspect layers, blocks, and Pingfa text samples.")
    parser.add_argument("--init-config", default="", help="Write a starter pingfa_config.json to this path.")
    args = parser.parse_args()

    proj_dir = Path(args.project_dir).resolve()
    if not proj_dir.is_dir():
        print(json.dumps({"status": "FAILED", "error": f"project_dir does not exist: {proj_dir}"}, ensure_ascii=False, indent=2))
        print("STATUS: FAILED")
        return 1

    scan = scan_project_dir(proj_dir)
    cad_info = inspect_live_autocad() if args.inspect_cad else None

    out: dict[str, Any] = {"status": "OK", "project_scan": scan}
    if cad_info is not None:
        out["live_autocad"] = cad_info

    if args.init_config:
        cfg_path = Path(args.init_config)
        if not cfg_path.is_absolute():
            cfg_path = (proj_dir / cfg_path).resolve()
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        starter = build_starter_config(scan, cad_info)
        cfg_path.write_text(json.dumps(starter, ensure_ascii=False, indent=2), encoding="utf-8")
        out["generated_config"] = str(cfg_path)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    print("STATUS: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
