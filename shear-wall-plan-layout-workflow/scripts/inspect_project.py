# -*- coding: utf-8 -*-
"""Inspect a shear-wall project directory (DWG/DXF/IFC/YDB) and build shear_layout_config.json."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from floor_naming import normalize_floor_prefix
from project_config import DEFAULT_LAYER_CONFIG, DEFAULT_LOAD_CONFIG, DEFAULT_SHEAR_WALL_PARAMS, DEFAULT_SLAB_BEAM_LAYOUT

LAYER_HINTS = {
    "axis": ["axis", "轴网", "轴线", "dote", "grid"],
    "shear_wall": ["s_wall", "剪力墙", "砼墙", "墙柱", "conc_wall"],
    "column": ["s_colu", "ai-柱", "砼柱", "钢砼", "框架柱", "col", "column"],
    "look_lines": ["ae-flor", "frameline_room", "ae-elev-4", "看线", "平剖面", "轮廓", "外边线", "板边"],
    "roof_look_lines": ["看线3", "roof", "屋面"],
    "opening": ["ae-hole", "s_hole", "w-hole", "开洞", "留洞", "洞口", "板洞", "opening", "hole"],
    "stair": ["star-lt", "楼梯", "梯间", "stair"],
    "infill_wall": ["ae-wall", "砌体", "隔墙", "气体", "填充墙"],
    "door_window": ["door", "wind", "门窗", "window"],
    "room_text": ["name-room", "房间名"],
}


def inspect_ydb(ydb_path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(str(ydb_path))
    conn.text_factory = lambda b: b.decode("gbk", errors="ignore")
    try:
        cur = conn.cursor()
        tables = {row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts = {}
        for tbl in ("tblStdFlr", "tblFloor", "tblJoint", "tblGrid", "tblColSeg", "tblBeamSeg", "tblWallSeg", "tblSlab", "tblSlabHole"):
            if tbl in tables:
                counts[tbl] = int(cur.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
        std_floors = []
        if "tblStdFlr" in tables:
            for row in cur.execute("SELECT ID, No_, Height, Name FROM tblStdFlr ORDER BY No_"):
                std_floors.append({"id": row[0], "no": row[1], "height_mm": row[2], "name": row[3]})
        floors = []
        if "tblFloor" in tables:
            for row in cur.execute("SELECT ID, No_, StdFlrID, Height, LevelB, Name FROM tblFloor ORDER BY No_"):
                floors.append({"id": row[0], "no": row[1], "std_flr_id": row[2], "height_mm": row[3], "level_b_mm": row[4], "name": row[5]})
        return {
            "path": str(ydb_path),
            "counts": counts,
            "inferred_structural_system": "shear_wall" if counts.get("tblWallSeg", 0) > 10 else "frame",
            "std_floors": std_floors,
            "natural_floors": floors,
        }
    finally:
        conn.close()


def _count_compact_columns_on_layers(dxf_path: Path, layer_names: list[str], region_bbox=None) -> int:
    """Count compact <=900mm closed rectangular piers inside shear_wall layers (auto-separated in Stage 1)."""
    if not layer_names:
        return 0
    try:
        from dxf_cad_io import extract_shear_geometry_from_dxf
        from shear_wall_extractor import _is_compact_column_rect
    except Exception:
        return 0
    geom = extract_shear_geometry_from_dxf(
        dxf_path,
        layer_config={"shear_wall": layer_names},
        region_bbox=region_bbox,
    )
    count = 0
    for poly in geom.get("shear_wall_polylines") or []:
        if not poly.get("closed", True):
            continue
        col = _is_compact_column_rect(poly.get("points") or [], max_aspect=4.0, max_dim=2000.0, min_dim=150.0)
        if col is not None and min(col["width"], col["height"]) >= 150.0:
            count += 1
    return count


def suggest_layer_mapping(
    layers_list: list[dict[str, Any]],
    compact_cols_in_shear_wall: int = 0,
) -> dict[str, list[str]]:
    suggestions: dict[str, list[str]] = {k: [] for k in LAYER_HINTS}
    layer_totals = {str(entry["layer"]): int(entry.get("total", 0)) for entry in layers_list}
    for entry in layers_list:
        lname = str(entry["layer"])
        if entry.get("total", 0) == 0 or lname.lower().endswith("_auto"):
            continue
        low = lname.lower()
        for role, kws in LAYER_HINTS.items():
            # Avoid matching hatch/dim/text/road layers for structural geometry roles
            if role in ("shear_wall", "infill_wall", "column", "opening", "axis") and any(
                bad in low for bad in ("hach", "hatch", "dim", "text", "note", "numb", "crcl", "road")
            ):
                continue
            if role == "column" and any(bad in low for bad in ("stel", "steel", "cons")):
                if entry.get("total", 0) < 4:
                    continue
            if any(kw in low for kw in kws):
                suggestions[role].append(lname)
    # If compact RC columns already live inside shear_wall layers (e.g. 0-S_WALL), drop sparse stray
    # column layers (<4 entities) so Stage 1 auto-separates columns cleanly from shear_wall.
    if compact_cols_in_shear_wall > 0 and suggestions["column"]:
        suggestions["column"] = [ln for ln in suggestions["column"] if layer_totals.get(ln, 0) >= 4]
    return suggestions


def build_starter_config(project_dir: Path, project_info: dict[str, Any], cad_info: dict[str, Any] | None = None) -> dict[str, Any]:
    unmapped_roles: list[str] = []
    if cad_info and cad_info.get("suggested_mapping"):
        sugg = cad_info["suggested_mapping"]
        layers = {}
        for k in DEFAULT_LAYER_CONFIG:
            matched = list(sugg.get(k) or [])
            layers[k] = matched
            if not matched and k not in {"roof_look_lines", "column", "room_text"}:
                unmapped_roles.append(k)
    else:
        layers = {k: list(v) for k, v in DEFAULT_LAYER_CONFIG.items()}

    floors = []
    base_elevation = 0.0
    if project_info.get("ydbs"):
        ydb = project_info["ydbs"][0]
        nat = ydb.get("natural_floors") or []
        if nat:
            base_elevation = float(nat[0].get("level_b_mm") or 0.0)
            sf_map = {sf["id"]: (sf.get("name") or f"STD{sf['no']}") for sf in (ydb.get("std_floors") or [])}
            for idx, flr in enumerate(nat, start=1):
                fname = normalize_floor_prefix(flr.get("name") or f"{flr['no']}F", default=f"{idx}F")
                floors.append(
                    {
                        "name": fname,
                        "dwg": f"{fname}.dwg",
                        "height": int(round(float(flr.get("height_mm") or 3000))),
                        "std_flr": sf_map.get(flr["std_flr_id"], fname),
                        "is_roof": idx == len(nat),
                        "region_bbox": None,
                    }
                )

    return {
        "project_name": project_dir.name,
        "structural_system": "shear_wall",
        "project_dir": ".",
        "dwg_dir": ".",
        "output_dir": "outputs",
        "base_elevation_mm": base_elevation,
        "default_height_mm": 3000,
        "layers": layers,
        "shear_wall_params": dict(DEFAULT_SHEAR_WALL_PARAMS),
        "slab_beam_layout": dict(DEFAULT_SLAB_BEAM_LAYOUT),
        "loads": dict(DEFAULT_LOAD_CONFIG),
        "floors": floors,
        "targets": [f["name"] for f in floors[:1]] if floors else [],
        "_unmapped_roles": unmapped_roles,
    }


def main():
    parser = argparse.ArgumentParser(description="Inspect a shear-wall project folder and/or DXF layers.")
    parser.add_argument("--project-dir", required=True, help="Target project directory (e.g., 剪力墙结构).")
    parser.add_argument("--dxf", help="Inspect an offline DXF file via ezdxf.")
    parser.add_argument("--region-bbox", help="Optional crop box 'xmin,ymin,xmax,ymax'.")
    parser.add_argument("--init-config", help="Optional path to write starter shear_layout_config.json.")
    args = parser.parse_args()

    proj_dir = Path(args.project_dir).expanduser().resolve()
    if not proj_dir.exists():
        raise SystemExit(f"STATUS: FAILED — project directory not found: {proj_dir}")

    dwgs = sorted(p.name for p in proj_dir.glob("*.dwg"))
    dxfs = sorted(p.name for p in proj_dir.glob("*.dxf"))
    ydbs = [inspect_ydb(p) for p in sorted(proj_dir.glob("*.ydb"))]
    project_info = {"project_dir": str(proj_dir), "dwgs": dwgs, "dxfs": dxfs, "ydbs": ydbs}

    cad_info = None
    if args.dxf:
        from dxf_cad_io import inspect_dxf_layers

        dxf_path = Path(args.dxf).expanduser()
        if not dxf_path.is_absolute() and (proj_dir / dxf_path).exists():
            dxf_path = (proj_dir / dxf_path).resolve()
        else:
            dxf_path = dxf_path.resolve()
        bbox = [float(x.strip()) for x in args.region_bbox.split(",")] if args.region_bbox else None
        cad_info = inspect_dxf_layers(dxf_path, region_bbox=bbox)
        prelim = suggest_layer_mapping(cad_info["layers"])
        compact_cols = _count_compact_columns_on_layers(dxf_path, prelim.get("shear_wall", []), region_bbox=bbox)
        cad_info["suggested_mapping"] = suggest_layer_mapping(cad_info["layers"], compact_cols_in_shear_wall=compact_cols)
        cad_info["compact_columns_in_shear_wall"] = compact_cols
        if compact_cols > 0:
            cad_info["column_separation_note"] = (
                f"Detected {compact_cols} compact RC columns (<=900mm) inside shear_wall layer(s) "
                f"{cad_info['suggested_mapping'].get('shear_wall', [])}; they will be auto-separated in Stage 1."
            )

    report: dict[str, Any] = {"project": project_info}
    if cad_info is not None:
        report["cad"] = {
            "doc_name": cad_info["doc_name"],
            "active_layer_count": cad_info["active_layer_count"],
            "extents": cad_info["extents"],
            "floor_titles": cad_info["floor_titles"][:30],
            "top_layers": cad_info["layers"][:30],
            "suggested_mapping": cad_info["suggested_mapping"],
            "compact_columns_in_shear_wall": cad_info.get("compact_columns_in_shear_wall", 0),
        }
        if cad_info.get("column_separation_note"):
            report["cad"]["column_separation_note"] = cad_info["column_separation_note"]

    if args.init_config:
        cfg_path = Path(args.init_config)
        if not cfg_path.is_absolute():
            cfg_path = (proj_dir / cfg_path).resolve()
        starter = build_starter_config(proj_dir, project_info, cad_info)
        unmapped = starter.pop("_unmapped_roles", [])
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(starter, ensure_ascii=False, indent=2), encoding="utf-8")
        report["initialized_config"] = str(cfg_path)
        if unmapped:
            report["unmapped_roles"] = unmapped
            print(f"WARNING: Unmapped layer roles left empty in {cfg_path.name}: {unmapped}", file=sys.stderr)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("STATUS: OK")


if __name__ == "__main__":
    main()
