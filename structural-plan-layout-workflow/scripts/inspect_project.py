# -*- coding: utf-8 -*-
"""Inspect a project directory (DWG/IFC/YDB) and/or AutoCAD DWG layers to build layout_config.json."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from floor_naming import normalize_floor_prefix
from project_config import DEFAULT_LAYER_CONFIG, DEFAULT_LOAD_CONFIG


LAYER_HINTS = {
    "axis": ["轴网", "轴线", "axis", "dote", "grid"],
    "column": ["砼柱", "钢砼", "框架柱", "柱", "col", "column"],
    "look_lines": ["看线", "平剖面", "轮廓", "外边线", "板边", "slab", "outline"],
    "roof_look_lines": ["看线3", "屋面", "roof"],
    "opening": ["开洞", "洞口", "板洞", "opening", "hole", "void"],
    "stair": ["楼梯", "梯间", "stair"],
    "wall": ["砌体", "隔墙", "气体", "填充墙", "wall"],
    "door_window": ["门窗", "window", "door", "win"],
    "shear_wall_hint": ["剪力墙", "砼墙", "墙柱", "s-wall", "conc_wall"],
}


def inspect_ifc(ifc_path: Path) -> dict[str, Any]:
    try:
        import ifcopenshell  # type: ignore
    except Exception as exc:
        return {"path": str(ifc_path), "error": f"ifcopenshell unavailable: {exc}"}

    model = ifcopenshell.open(str(ifc_path))
    storeys_raw = []
    for storey in model.by_type("IfcBuildingStorey"):
        elev = getattr(storey, "Elevation", None)
        storeys_raw.append(
            {
                "name": str(getattr(storey, "Name", "") or ""),
                "normalized": normalize_floor_prefix(getattr(storey, "Name", ""), default=""),
                "elevation_mm": round(float(elev), 1) if elev is not None else None,
            }
        )
    storeys_raw.sort(key=lambda item: (item["elevation_mm"] is None, item["elevation_mm"] or 0.0))
    for idx, item in enumerate(storeys_raw):
        if idx + 1 < len(storeys_raw) and item["elevation_mm"] is not None and storeys_raw[idx + 1]["elevation_mm"] is not None:
            diff = round(storeys_raw[idx + 1]["elevation_mm"] - item["elevation_mm"], 1)
            item["height_mm"] = int(round(diff)) if diff > 0 else 3000
        else:
            item["height_mm"] = storeys_raw[idx - 1]["height_mm"] if idx > 0 else 3000

    product_counts = Counter(ent.is_a() for ent in model.by_type("IfcProduct"))
    return {
        "path": str(ifc_path),
        "schema": model.schema,
        "storey_count": len(storeys_raw),
        "storeys": storeys_raw,
        "key_products": {k: product_counts[k] for k in sorted(product_counts) if k in {
            "IfcWall", "IfcColumn", "IfcBeam", "IfcSlab", "IfcDoor", "IfcWindow", "IfcOpeningElement", "IfcStair", "IfcSpace"
        }},
    }


def inspect_ydb(ydb_path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(str(ydb_path))
    conn.text_factory = lambda b: b.decode("gbk", errors="ignore")
    try:
        cur = conn.cursor()
        tables = {row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        key_tables = [
            "tblStdFlr", "tblFloor", "tblJoint", "tblAxis", "tblGrid",
            "tblColSect", "tblColSeg", "tblBeamSect", "tblBeamSeg",
            "tblWallSect", "tblWallSeg", "tblWallHole", "tblSlab", "tblSlabHole",
        ]
        counts = {}
        for tbl in key_tables:
            if tbl in tables:
                counts[tbl] = int(cur.execute(f"SELECT COUNT(*) FROM '{tbl}'").fetchone()[0])

        std_floors = []
        if "tblStdFlr" in tables:
            for row in cur.execute("SELECT ID, No_, Height, Name FROM tblStdFlr ORDER BY No_"):
                std_floors.append({"id": row[0], "no": row[1], "height_mm": row[2], "name": row[3]})

        floors = []
        if "tblFloor" in tables:
            for row in cur.execute("SELECT ID, No_, StdFlrID, Height, LevelB, Name FROM tblFloor ORDER BY No_"):
                floors.append(
                    {
                        "id": row[0],
                        "no": row[1],
                        "std_flr_id": row[2],
                        "height_mm": row[3],
                        "level_b_mm": row[4],
                        "name": row[5],
                    }
                )

        col_count = counts.get("tblColSeg", 0)
        wall_count = counts.get("tblWallSeg", 0)
        inferred_system = "shear_wall" if wall_count > col_count * 2 and wall_count > 20 else "frame"

        return {
            "path": str(ydb_path),
            "table_count": len(tables),
            "counts": counts,
            "inferred_structural_system": inferred_system,
            "std_floors": std_floors,
            "natural_floor_count": len(floors),
            "natural_floors": floors,
        }
    finally:
        conn.close()


def suggest_layer_mapping(layer_stats: dict[str, dict[str, int]]) -> dict[str, list[str]]:
    suggestions: dict[str, list[str]] = {k: [] for k in LAYER_HINTS}
    for layer_name, type_counts in sorted(layer_stats.items()):
        total = sum(type_counts.values())
        if total == 0 or layer_name.endswith("_auto"):
            continue
        lower = layer_name.lower()
        for role, keywords in LAYER_HINTS.items():
            if any(kw in lower for kw in keywords):
                suggestions[role].append(layer_name)
    return suggestions


FLOOR_TITLE_RE = re.compile(
    r"(平面图|首层|一层|二层|三层|四层|五层|六层|七层|八层|九层|十层|标准层|屋面|顶层|地下|夹层|\b[B]?\d+F\b|\bRF\b)",
    re.IGNORECASE,
)


def _clean_mtext(raw: str) -> str:
    text = str(raw or "")
    text = re.sub(r"\{\\[^;]*;", "", text)
    text = text.replace("{", "").replace("}", "")
    text = text.replace("\\P", " ").replace("\\p", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


SKIP_PROXY_OBJECT_NAMES = {
    "AcDbZombieEntity",
    "AcDbProxyEntity",
    "AcDbOle2Frame",
    "AcDbRasterImage",
}


def inspect_cad_layers(
    dwg_arg: str | None = None,
    max_depth: int = 1,
    timeout_sec: float = 60.0,
    compute_bbox: bool = False,
) -> dict[str, Any]:
    import time

    try:
        from comtypes.client import GetBestInterface
    except Exception:
        GetBestInterface = None

    from project_config import connect_autocad
    from tools.draw_axes_and_columns import (
        block_name,
        compose_transform,
        entity_effective_layer,
        resolve_target_document,
        transform_point,
    )
    from tools.run_multi_floor_layout import activate_document, retry_com

    acad = connect_autocad(visible=True)
    if dwg_arg:
        candidate_path = Path(dwg_arg)
        if candidate_path.exists():
            doc = retry_com(
                lambda: resolve_target_document(acad, candidate_path.stem),
                f"resolve {candidate_path.name}",
            )
            if Path(getattr(doc, "Name", "")).stem.lower() != candidate_path.stem.lower():
                doc = retry_com(lambda: acad.app.Documents.Open(str(candidate_path.resolve())), f"open {candidate_path.name}")
        else:
            doc = retry_com(lambda: resolve_target_document(acad, dwg_arg), f"resolve {dwg_arg}")
    else:
        doc = retry_com(lambda: acad.doc, "get active AutoCAD document")

    activate_document(doc, getattr(doc, "Name", ""))
    doc_name = retry_com(lambda: str(getattr(doc, "Name", "") or ""), "read doc name")
    doc_full = retry_com(lambda: str(getattr(doc, "FullName", "") or ""), "read doc fullname")

    extents = None
    try:
        extmin = list(doc.GetVariable("EXTMIN"))
        extmax = list(doc.GetVariable("EXTMAX"))
        extents = [round(float(extmin[0]), 1), round(float(extmin[1]), 1), round(float(extmax[0]), 1), round(float(extmax[1]), 1)]
    except Exception:
        extents = None

    layer_stats: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    floor_titles: list[dict[str, Any]] = []
    top_blocks: list[dict[str, Any]] = []
    declared_layers = []
    try:
        for idx in range(doc.Layers.Count):
            declared_layers.append(str(doc.Layers.Item(idx).Name))
    except Exception:
        pass

    blocks_cache: dict[str, Any] = {}
    identity_tf = {"tx": 0.0, "ty": 0.0, "rotation": 0.0, "sx": 1.0, "sy": 1.0}
    start_ts = time.monotonic()
    stats_counter = {"visited": 0, "skipped_proxies": 0, "timed_out": False}

    def get_block(name: str):
        if name not in blocks_cache:
            try:
                blocks_cache[name] = doc.Blocks.Item(name)
            except Exception:
                blocks_cache[name] = None
        return blocks_cache[name]

    def walk(container, transform, inherited_layer="", depth=0):
        if depth > max_depth or stats_counter["timed_out"]:
            return
        count = getattr(container, "Count", 0)
        for idx in range(count):
            if timeout_sec > 0 and (time.monotonic() - start_ts) > timeout_sec:
                stats_counter["timed_out"] = True
                print(
                    f"[inspect_cad] Timeout ({timeout_sec:.0f}s) reached after {stats_counter['visited']} entities; "
                    "stopping early. For large AEC drawings, export DXF and run --dxf <file.dxf>.",
                    file=sys.stderr,
                    flush=True,
                )
                return
            try:
                ent = container.Item(idx)
            except Exception:
                continue
            stats_counter["visited"] += 1
            if stats_counter["visited"] % 250 == 0:
                print(
                    f"[inspect_cad] scanned {stats_counter['visited']} entities "
                    f"(skipped_proxies={stats_counter['skipped_proxies']}, elapsed={time.monotonic() - start_ts:.1f}s)",
                    file=sys.stderr,
                    flush=True,
                )
            # Read ObjectName BEFORE GetBestInterface to avoid hanging on AEC zombie/proxy objects
            obj_name = str(getattr(ent, "ObjectName", "") or "Unknown")
            if obj_name in SKIP_PROXY_OBJECT_NAMES:
                stats_counter["skipped_proxies"] += 1
                raw_layer = str(getattr(ent, "Layer", "") or "")
                eff_layer = entity_effective_layer(raw_layer, inherited_layer)
                layer_stats[eff_layer][obj_name] += 1
                continue
            if GetBestInterface is not None and obj_name in {"AcDbText", "AcDbMText", "AcDbBlockReference"}:
                try:
                    ent = GetBestInterface(ent)
                except Exception:
                    pass
            raw_layer = str(getattr(ent, "Layer", "") or "")
            eff_layer = entity_effective_layer(raw_layer, inherited_layer)
            layer_stats[eff_layer][obj_name] += 1

            if obj_name in {"AcDbText", "AcDbMText"} and depth <= max_depth:
                try:
                    raw_text = str(getattr(ent, "TextString", "") or "")
                    clean = _clean_mtext(raw_text)
                    if clean and len(clean) <= 60 and FLOOR_TITLE_RE.search(clean):
                        ins = getattr(ent, "InsertionPoint", None)
                        pt = transform_point((float(ins[0]), float(ins[1])), transform) if ins is not None else None
                        height = None
                        try:
                            height = round(float(getattr(ent, "Height", 0.0)), 1)
                        except Exception:
                            height = None
                        floor_titles.append(
                            {
                                "text": clean,
                                "layer": eff_layer,
                                "point": pt,
                                "height": height,
                                "depth": depth,
                            }
                        )
                except Exception:
                    pass

            if obj_name == "AcDbBlockReference":
                bname = block_name(ent)
                if not bname:
                    continue
                try:
                    ins = ent.InsertionPoint
                    insertion = (float(ins[0]), float(ins[1]))
                    rotation = float(getattr(ent, "Rotation", 0.0) or 0.0)
                    sx = float(getattr(ent, "XScaleFactor", 1.0) or 1.0)
                    sy = float(getattr(ent, "YScaleFactor", 1.0) or 1.0)
                except Exception:
                    insertion = (0.0, 0.0)
                    rotation = 0.0
                    sx = 1.0
                    sy = 1.0

                if depth == 0:
                    bbox = None
                    if compute_bbox:
                        try:
                            min_pt, max_pt = ent.GetBoundingBox()
                            bbox = [
                                round(float(min_pt[0]), 1),
                                round(float(min_pt[1]), 1),
                                round(float(max_pt[0]), 1),
                                round(float(max_pt[1]), 1),
                            ]
                        except Exception:
                            bbox = None
                    top_blocks.append(
                        {
                            "name": bname,
                            "layer": eff_layer,
                            "insertion": [round(insertion[0], 1), round(insertion[1], 1)],
                            "scale": [round(sx, 3), round(sy, 3)],
                            "rotation_rad": round(rotation, 4),
                            "bbox": bbox,
                        }
                    )

                if depth < max_depth:
                    blk = get_block(bname)
                    if blk is None:
                        continue
                    next_tf = compose_transform(transform, insertion, rotation, sx, sy)
                    next_inherited = eff_layer if eff_layer != "0" else inherited_layer
                    walk(blk, next_tf, inherited_layer=next_inherited, depth=depth + 1)

    retry_com(lambda: walk(doc.ModelSpace, identity_tf), f"scan layers in {doc_name}")

    sorted_layers = []
    for lname, counts in sorted(layer_stats.items(), key=lambda kv: -sum(kv[1].values())):
        sorted_layers.append(
            {
                "layer": lname,
                "total": sum(counts.values()),
                "types": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
            }
        )

    # Keep large/interesting top-level blocks first (dedup small repeated symbols if > 150)
    def _block_area(item: dict[str, Any]) -> float:
        bb = item.get("bbox")
        if not bb:
            return 0.0
        return abs((bb[2] - bb[0]) * (bb[3] - bb[1]))

    top_blocks_sorted = sorted(top_blocks, key=lambda it: -_block_area(it))

    return {
        "doc_name": doc_name,
        "doc_full_path": doc_full,
        "extents": extents,
        "declared_layer_count": len(declared_layers),
        "active_layer_count": len(sorted_layers),
        "scanned_entities": stats_counter["visited"],
        "skipped_proxies": stats_counter["skipped_proxies"],
        "timed_out": stats_counter["timed_out"],
        "layers": sorted_layers,
        "floor_titles": floor_titles[:200],
        "top_blocks_count": len(top_blocks_sorted),
        "top_blocks": top_blocks_sorted[:100],
        "suggested_mapping": suggest_layer_mapping(layer_stats),
    }


def build_starter_config(project_dir: Path, project_info: dict[str, Any], cad_info: dict[str, Any] | None = None) -> dict[str, Any]:
    unmapped_roles: list[str] = []
    if cad_info and cad_info.get("suggested_mapping"):
        sugg = cad_info["suggested_mapping"]
        layers = {}
        for key in DEFAULT_LAYER_CONFIG:
            matched = list(sugg.get(key) or [])
            layers[key] = matched
            if not matched and key not in {"roof_look_lines"}:
                unmapped_roles.append(key)
    else:
        layers = {key: list(vals) for key, vals in DEFAULT_LAYER_CONFIG.items()}

    floors = []
    structural_system = "frame"
    base_elevation = 0.0

    # Prefer YDB floor table if present (exact structural story heights & std_flr mapping)
    if project_info.get("ydbs"):
        ydb = project_info["ydbs"][0]
        structural_system = ydb.get("inferred_structural_system", "frame")
        nat_floors = ydb.get("natural_floors") or []
        if nat_floors:
            base_elevation = float(nat_floors[0].get("level_b_mm") or 0.0)
            std_name_by_id = {}
            for sf in ydb.get("std_floors") or []:
                std_name_by_id[sf["id"]] = sf.get("name") or f"STD{sf['no']}"
            for idx, flr in enumerate(nat_floors, start=1):
                fname = normalize_floor_prefix(flr.get("name") or f"{flr['no']}F", default=f"{idx}F")
                sf_label = std_name_by_id.get(flr["std_flr_id"], fname)
                floors.append(
                    {
                        "name": fname,
                        "dwg": f"{fname}.dwg",
                        "height": int(round(float(flr.get("height_mm") or 3000))),
                        "std_flr": sf_label,
                        "is_roof": idx == len(nat_floors),
                    }
                )
    elif project_info.get("ifcs"):
        ifc = project_info["ifcs"][0]
        storeys = ifc.get("storeys") or []
        if storeys:
            base_elevation = float(storeys[0].get("elevation_mm") or 0.0)
            for idx, st in enumerate(storeys, start=1):
                fname = st.get("normalized") or f"{idx}F"
                floors.append(
                    {
                        "name": fname,
                        "dwg": f"{fname}.dwg",
                        "height": int(st.get("height_mm") or 3000),
                        "std_flr": fname,
                        "is_roof": idx == len(storeys),
                    }
                )

    return {
        "project_name": project_dir.name,
        "structural_system": structural_system,
        "project_dir": ".",
        "dwg_dir": ".",
        "output_dir": "outputs",
        "base_elevation_mm": base_elevation,
        "default_height_mm": 3000,
        "layers": layers,
        "slab_beam_layout": {
            "mode": "auto",
            "direction": "short_span",
            "trigger_span_mm": 6000,
            "target_slab_span_mm": 4000,
            "min_beam_length_mm": 2000,
            "min_beam_spacing_mm": 1000,
            "double_count": 2,
            "grid_counts": [2, 2],
            "apply_to_roof": True,
        },
        "loads": dict(DEFAULT_LOAD_CONFIG),
        "floors": floors,
        "targets": [f["name"] for f in floors],
        "_unmapped_roles": unmapped_roles,
        "_notes": "Review and confirm every layer name (especially any empty unmapped roles) and per-floor DWG filename before running run_layout.py.",
    }


def main():
    parser = argparse.ArgumentParser(
        description="Inspect a project directory (DWG/IFC/YDB) and/or AutoCAD layers, and optionally write layout_config.json."
    )
    parser.add_argument("--project-dir", default=".", help="Project folder to scan (e.g., 框架结构 or 剪力墙结构).")
    parser.add_argument("--inspect-cad", action="store_true", help="Connect to running AutoCAD and scan actual DWG layers.")
    parser.add_argument("--dwg", help="Optional DWG filename or path for --inspect-cad (defaults to active AutoCAD doc).")
    parser.add_argument("--deep", action="store_true", help="Recursively expand nested blocks up to depth 6 in --inspect-cad (slower on AEC drawings).")
    parser.add_argument("--max-depth", type=int, default=None, help="Block recursion depth for --inspect-cad (default: 1, or 6 with --deep).")
    parser.add_argument("--timeout", type=float, default=60.0, help="Timeout in seconds for --inspect-cad before returning partial scan with --dxf hint.")
    parser.add_argument("--dxf", help="Inspect a DXF file offline via ezdxf (no AutoCAD COM needed; detects layers and floor titles).")
    parser.add_argument("--init-config", help="Write a starter layout_config.json to this path.")
    parser.add_argument("--out-json", help="Write full inspection JSON directly to this UTF-8 file (avoids PowerShell encoding issues).")
    parser.add_argument("--ignore-ifc", action="store_true", help="Skip scanning .ifc files in the project directory.")
    parser.add_argument("--json", action="store_true", help="Print full JSON output.")
    args = parser.parse_args()

    project_dir = Path(args.project_dir).expanduser().resolve()
    if not project_dir.exists():
        raise SystemExit(f"STATUS: FAILED — project directory not found: {project_dir}")

    dwgs = sorted(p.name for p in project_dir.glob("*.dwg"))
    dxfs = sorted(p.name for p in project_dir.glob("*.dxf"))
    ifcs = [] if args.ignore_ifc else [inspect_ifc(p) for p in sorted(project_dir.glob("*.ifc"))]
    ydbs = [inspect_ydb(p) for p in sorted(project_dir.glob("*.ydb"))]
    existing_configs = sorted(p.name for p in project_dir.glob("*config*.json"))

    project_info = {
        "project_dir": str(project_dir),
        "dwgs": dwgs,
        "dxfs": dxfs,
        "ifcs": ifcs,
        "ydbs": ydbs,
        "existing_configs": existing_configs,
    }

    cad_info = None
    if args.dxf:
        from dxf_cad_io import inspect_dxf_layers

        dxf_path = Path(args.dxf).expanduser()
        if not dxf_path.is_absolute():
            dxf_path = (project_dir / dxf_path).resolve()
        cad_info = inspect_dxf_layers(dxf_path)
        cad_info["suggested_mapping"] = suggest_layer_mapping({it["layer"]: it["types"] for it in cad_info["layers"]})
    elif args.inspect_cad:
        scan_depth = args.max_depth if args.max_depth is not None else (6 if args.deep else 1)
        try:
            cad_info = inspect_cad_layers(args.dwg, max_depth=scan_depth, timeout_sec=args.timeout)
        except Exception as exc:
            err_msg = str(exc)
            if "-2147221021" in err_msg or "Operation unavailable" in err_msg:
                err_msg += (
                    " | HINT: AutoCAD COM ROT is unreachable from this shell (privilege mismatch: Admin AutoCAD vs non-Admin CLI, "
                    "isolated CLI desktop, or AutoCAD modal dialog). Fix privilege match OR export .dxf in AutoCAD and pass --dxf <file.dxf>."
                )
            project_info["cad_error"] = err_msg

    result = {"project": project_info, "cad": cad_info}

    if args.init_config:
        cfg_path = Path(args.init_config).expanduser()
        if not cfg_path.is_absolute():
            cfg_path = (project_dir / cfg_path).resolve()
        starter = build_starter_config(project_dir, project_info, cad_info)
        unmapped = starter.pop("_unmapped_roles", [])
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(starter, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["config_written"] = str(cfg_path)
        if unmapped:
            result["unmapped_roles"] = unmapped
            print(
                f"WARNING: Unmapped layer roles left empty in {cfg_path.name}: {unmapped}. "
                "Fill them from the CAD layer list before running run_layout.py.",
                file=sys.stderr,
            )
        if starter.get("structural_system") == "shear_wall":
            print(
                "ADVISORY: Detected mixed columns + shear walls (frame-shear-wall / shear_wall system). "
                "Use sibling skill `shear-wall-plan-layout-workflow` so shear walls, columns, and wall-column beams are laid out together.",
                file=sys.stderr,
            )

    if args.out_json:
        out_path = Path(args.out_json).expanduser()
        if not out_path.is_absolute():
            out_path = (Path.cwd() / out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["inspect_json_written"] = str(out_path)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"PROJECT_DIR: {project_dir}")
        print(f"DWG_FILES ({len(dwgs)}): {dwgs}")
        print(f"EXISTING_CONFIGS: {existing_configs}")
        for ifc in ifcs:
            if "error" in ifc:
                print(f"IFC: {Path(ifc['path']).name} -> ERROR: {ifc['error']}")
            else:
                st_summary = [(s["name"], s["elevation_mm"], s["height_mm"]) for s in ifc["storeys"]]
                print(f"IFC: {Path(ifc['path']).name} ({ifc['schema']}, {ifc['storey_count']} storeys)")
                print(f"  STOREYS (name, elev_mm, height_mm): {st_summary}")
                print(f"  PRODUCTS: {ifc['key_products']}")
        for ydb in ydbs:
            print(f"YDB: {Path(ydb['path']).name} (system={ydb['inferred_structural_system']}, std_flrs={len(ydb['std_floors'])}, nat_flrs={ydb['natural_floor_count']})")
            print(f"  COUNTS: {ydb['counts']}")
            print(f"  STD_FLOORS: {[(s['no'], s['id'], s['height_mm']) for s in ydb['std_floors']]}")
        if cad_info:
            print(f"CAD_DOC: {cad_info['doc_name']} (active_layers={cad_info['active_layer_count']})")
            for item in cad_info["layers"][:30]:
                print(f"  LAYER: {item['layer']} | total={item['total']} | {item['types']}")
            print("SUGGESTED_MAPPING:")
            for role, names in cad_info["suggested_mapping"].items():
                if names:
                    print(f"  {role}: {names}")
            if cad_info.get("floor_titles"):
                print(f"FLOOR_TITLES ({len(cad_info['floor_titles'])}):")
                for ft in cad_info["floor_titles"][:20]:
                    print(f"  {ft['text']} @ {ft['point']} (layer={ft['layer']})")
            if cad_info.get("top_blocks"):
                print(f"TOP_BLOCKS ({cad_info.get('top_blocks_count', len(cad_info['top_blocks']))}, showing largest 10):")
                for tb in cad_info["top_blocks"][:10]:
                    print(f"  {tb['name']} | layer={tb['layer']} | bbox={tb['bbox']}")
        elif "cad_error" in project_info:
            print(f"CAD_ERROR: {project_info['cad_error']}")
        if "config_written" in result:
            print(f"CONFIG_WRITTEN: {result['config_written']}")
        if "inspect_json_written" in result:
            print(f"INSPECT_JSON_WRITTEN: {result['inspect_json_written']}")
        print("STATUS: OK" if "cad_error" not in project_info else "STATUS: PARTIAL")


if __name__ == "__main__":
    main()
