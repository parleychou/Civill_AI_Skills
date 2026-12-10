# -*- coding: utf-8 -*-
"""Unified single-floor and multi-floor shear-wall structural plan layout CLI (AutoCAD COM + offline DXF)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from floor_alignment import compute_axis_alignment_translation, translate_floor_layout
from floor_naming import resolve_floor_prefix
from floor_propagation import project_lower_secondary_beams_to_roof, propagate_columns_and_check_walls_upward
from load_assignment import export_beam_loads_csv
from project_config import connect_autocad, load_project_config
from shear_layout_pipeline import build_shear_floor_layout, validate_shear_layout
from shear_wall_extractor import retrieve_shear_walls_and_columns


def _stage_to_draw_set(stage: str) -> set[str]:
    if stage == "shear-walls":
        return {"shear-walls"}
    if stage == "primary-beams":
        return {"shear-walls", "primary-beams"}
    if stage == "infill-walls":
        return {"infill-walls"}
    if stage == "sub-beams":
        return {"sub-beams", "slabs"}
    return {"shear-walls", "primary-beams", "infill-walls", "sub-beams", "slabs"}


def _preflight(cfg: dict, dwg_override: str | None) -> dict:
    checks = {
        "project_name": cfg["project_name"],
        "structural_system": "shear_wall",
        "project_dir": str(cfg["project_dir"]),
        "layers": cfg["layers"],
        "autocad_running": False,
        "errors": [],
        "warnings": [],
    }
    try:
        acad = connect_autocad(visible=True, create_fallback=False)
        checks["autocad_running"] = True
        checks["active_document"] = getattr(acad.doc, "Name", "")
    except Exception as exc:
        err = str(exc)
        if "-2147221021" in err or "Operation unavailable" in err:
            err += " (Use --dxf <file.dxf> offline or run from an interactive WinSta0\\Default terminal)"
        checks["errors"].append(f"AutoCAD COM unavailable: {err}")
    checks["ok"] = len(checks["errors"]) == 0
    return checks


def _run_dxf(args, cfg: dict, region_bbox):
    from dxf_cad_io import extract_shear_geometry_from_dxf, write_shear_layout_to_dxf

    def resolve_dxf(raw_path: str) -> Path:
        p = Path(raw_path).expanduser()
        if not p.is_absolute() and (cfg["dwg_dir"] / p).exists():
            return (cfg["dwg_dir"] / p).resolve()
        return p.resolve()

    default_dxf = resolve_dxf(args.dxf)
    if not default_dxf.exists():
        raise SystemExit(f"STATUS: FAILED — DXF file not found: {default_dxf}")

    # Support either single floor (default) or multi-floor stack when multiple targets/floors with DXF/region_bbox exist
    target_set = set(cfg.get("targets") or [])
    unique_specs = []
    seen_floor_keys = set()
    for spec in cfg.get("floors") or []:
        if target_set and spec["name"] not in target_set:
            continue
        std_key = spec.get("std_flr") or spec["name"]
        bbox_key = tuple(spec.get("region_bbox") or [])
        floor_key = (spec["name"], std_key, bbox_key)
        if floor_key in seen_floor_keys:
            continue
        seen_floor_keys.add(floor_key)
        spec_path = Path(spec["dwg"])
        dxf_for_floor = spec_path if (spec_path.suffix.lower() == ".dxf" and spec_path.exists()) else default_dxf
        unique_specs.append(
            {
                "name": spec["name"],
                "std_flr": std_key,
                "height": spec.get("height", cfg["default_height_mm"]),
                "is_roof": bool(spec.get("is_roof")),
                "dxf_path": dxf_for_floor,
                "region_bbox": region_bbox or spec.get("region_bbox"),
            }
        )
    if not unique_specs:
        fname = cfg["targets"][0] if cfg.get("targets") else resolve_floor_prefix(doc_name=default_dxf.name)
        unique_specs.append(
            {
                "name": fname,
                "std_flr": fname,
                "height": cfg["default_height_mm"],
                "is_roof": False,
                "dxf_path": default_dxf,
                "region_bbox": region_bbox,
            }
        )

    # Extract geometry + Stage 1 shear walls/columns for all floors (low -> high)
    extracted_items = []
    for sp in unique_specs:
        geom = extract_shear_geometry_from_dxf(
            sp["dxf_path"],
            layer_config=cfg["layers"],
            is_roof=sp["is_roof"],
            region_bbox=sp["region_bbox"],
            shear_params=cfg["shear_wall_params"],
        )
        sw_stage = retrieve_shear_walls_and_columns(geom, floor_prefix=sp["name"], params=cfg["shear_wall_params"])
        extracted_items.append({"spec": sp, "geom": geom, "sw_stage": sw_stage})

    # Cross-floor column propagation & shear-wall vertical continuity check when >1 floor
    continuity_by_floor = {}
    if len(extracted_items) > 1:
        prop = propagate_columns_and_check_walls_upward(
            [
                {
                    "floor_name": it["spec"]["name"],
                    "axes": it["geom"]["axes"],
                    "columns": it["sw_stage"]["columns"],
                    "shear_walls": it["sw_stage"]["shear_walls"],
                    "is_roof": it["spec"]["is_roof"],
                }
                for it in extracted_items
            ]
        )
        for it, pstate in zip(extracted_items, prop):
            it["geom"]["columns"] = pstate["columns"]
            continuity_by_floor[it["spec"]["name"]] = {
                "inherited_columns": pstate["inherited_columns"],
                "wall_continuity_ratio": pstate["wall_continuity_ratio"],
                "discontinued_lower_walls": pstate["discontinued_lower_walls"],
            }

    floors_report = {}
    exported = []
    all_passed = True
    prev_layout = None
    for idx, it in enumerate(extracted_items):
        sp = it["spec"]
        geom = it["geom"]
        fname = sp["name"]
        layout = build_shear_floor_layout(
            geom,
            floor_prefix=fname,
            doc_name=sp["dxf_path"].name,
            lower_layout=prev_layout,
            is_top_floor=sp["is_roof"],
            slab_beam_config=cfg["slab_beam_layout"],
            shear_params=cfg["shear_wall_params"],
            story_height_mm=sp["height"],
            load_config=cfg["loads"],
        )
        if sp["is_roof"] and prev_layout is not None and not layout["secondary_beams"]:
            proj = project_lower_secondary_beams_to_roof(layout, prev_layout, opening_regions=layout.get("effective_openings"))
            if proj:
                layout["secondary_beams"] = proj
                layout["beams"] = (
                    layout["link_beams"]
                    + layout["main_beams"]
                    + layout["validation_beams"]
                    + layout["cantilever_beams"]
                    + layout["edge_beams"]
                    + layout["secondary_beams"]
                )
        prev_layout = layout
        val = validate_shear_layout(layout, geom, load_config=cfg["loads"])
        if not val["passed"]:
            all_passed = False

        out_dxf_path = (
            Path(args.out_dxf).expanduser().resolve()
            if (args.out_dxf and len(extracted_items) == 1)
            else (cfg["output_dir"] / f"{sp['dxf_path'].stem}_{fname}_shear_layout.dxf").resolve()
        )
        drawn = {}
        if args.stage != "validate":
            drawn = write_shear_layout_to_dxf(sp["dxf_path"], out_dxf_path, layout)

        from collections import Counter

        asm_shapes = dict(Counter(a.get("shape_type", "I") for a in (layout.get("shear_wall_assemblies") or [])))
        floors_report[fname] = {
            "doc": sp["dxf_path"].name,
            "output_dxf": str(out_dxf_path) if drawn else None,
            "axes": len(layout["axes"]),
            "architectural_axes": len(layout.get("architectural_axes") or []),
            "shear_wall_axes": len(layout.get("shear_wall_axes") or []),
            "shear_walls": len(layout["shear_walls"]),
            "wall_assembly_shapes": asm_shapes,
            "columns": len(layout["columns"]),
            "end_columns": sum(1 for c in layout["columns"] if c.get("is_end_column")),
            "link_beams": len(layout["link_beams"]),
            "main_beams": len(layout["main_beams"]),
            "validation_beams": len(layout["validation_beams"]),
            "cantilever_beams": len(layout["cantilever_beams"]),
            "edge_beams": len(layout["edge_beams"]),
            "infill_walls": len(layout["infill_wall_centerlines"]),
            "infill_walls_replaced_by_beam": len(layout.get("replaced_infill_wall_centerlines") or []),
            "secondary_beams": len(layout["secondary_beams"]),
            "slabs": len(layout["slabs"]),
            "hole_slabs": sum(1 for s in layout["slabs"] if s.get("room_is_hole")),
            "stair_slabs": sum(1 for s in layout["slabs"] if s.get("is_stair")),
            "load_summary": layout.get("load_summary") or {},
            "detected_core_shafts": len(layout.get("core_shaft_openings") or []),
            "detected_opening_regions": len(layout.get("effective_openings") or []),
            "detected_stair_regions": len(geom["stair_regions"]),
            **continuity_by_floor.get(fname, {}),
            "drawn": drawn,
            **val,
        }
        exported.append(
            {
                "floor_name": fname,
                "std_flr": sp["std_flr"],
                "height": sp["height"],
                "doc_name": sp["dxf_path"].name,
                "layout": layout,
            }
        )

    report = {"stage": args.stage, "backend": "ezdxf", "ok": all_passed, "floors": floors_report}
    return report, exported


def _run_com(args, cfg: dict, region_bbox):
    from cad_com_io import clear_auto_layers, draw_shear_layout_to_com, extract_shear_geometry_from_com, retry_com

    if args.stage == "preflight":
        return _preflight(cfg, args.dwg), None

    acad = connect_autocad(visible=True, create_fallback=bool(args.create_cad_fallback))
    doc = acad.doc
    if args.dwg:
        p = Path(args.dwg).expanduser()
        if not p.is_absolute() and (cfg["dwg_dir"] / p).exists():
            p = (cfg["dwg_dir"] / p).resolve()
        if p.exists():
            doc = retry_com(lambda: acad.app.Documents.Open(str(p)), f"open {p.name}")

    doc_name = str(getattr(doc, "Name", "") or "")
    floor_name = cfg["targets"][0] if cfg.get("targets") else resolve_floor_prefix(doc_name=doc_name)

    if args.stage == "clear-all":
        removed = retry_com(lambda: clear_auto_layers(doc), "clear auto layers")
        if not args.no_save:
            retry_com(lambda: doc.Save(), "save doc")
        return {"stage": "clear-all", "ok": True, "floors": {floor_name: {"doc": doc_name, "removed": removed}}}, None

    geom = extract_shear_geometry_from_com(
        doc,
        layer_config=cfg["layers"],
        region_bbox=region_bbox,
        shear_params=cfg["shear_wall_params"],
    )
    layout = build_shear_floor_layout(
        geom,
        floor_prefix=floor_name,
        doc_name=doc_name,
        slab_beam_config=cfg["slab_beam_layout"],
        shear_params=cfg["shear_wall_params"],
        story_height_mm=cfg["default_height_mm"],
        load_config=cfg["loads"],
    )
    val = validate_shear_layout(layout, geom, load_config=cfg["loads"])
    drawn = {}
    if args.stage != "validate":
        if args.stage in ("all", "shear-walls", "primary-beams"):
            retry_com(lambda: clear_auto_layers(doc), "clear auto layers")
        drawn = retry_com(lambda: draw_shear_layout_to_com(doc, layout, stages=_stage_to_draw_set(args.stage)), "draw layout")
        try:
            doc.Regen(1)
        except Exception:
            pass
        if not args.no_save:
            retry_com(lambda: doc.Save(), "save doc")

    report = {
        "stage": args.stage,
        "backend": "autocad_com",
        "ok": bool(val["passed"]),
        "floors": {
            floor_name: {
                "doc": doc_name,
                "shear_walls": len(layout["shear_walls"]),
                "columns": len(layout["columns"]),
                "link_beams": len(layout["link_beams"]),
                "main_beams": len(layout["main_beams"]),
                "cantilever_beams": len(layout["cantilever_beams"]),
                "edge_beams": len(layout["edge_beams"]),
                "secondary_beams": len(layout["secondary_beams"]),
                "slabs": len(layout["slabs"]),
                "drawn": drawn,
                **val,
            }
        },
    }
    exported = [
        {
            "floor_name": floor_name,
            "std_flr": floor_name,
            "height": cfg["default_height_mm"],
            "doc_name": doc_name,
            "layout": layout,
        }
    ]
    return report, exported


def main():
    parser = argparse.ArgumentParser(description="Run shear-wall structural floor plan layout workflow.")
    parser.add_argument("--config", help="Path to shear_layout_config.json.")
    parser.add_argument("--project-dir", help="Project folder (e.g., 剪力墙结构).")
    parser.add_argument("--dwg-dir", help="Directory containing floor DWGs/DXFs.")
    parser.add_argument("--dwg", help="Target DWG filename or path for AutoCAD COM mode.")
    parser.add_argument("--dxf", help="Offline DXF file path (ezdxf backend, no AutoCAD COM required).")
    parser.add_argument("--out-dxf", help="Output DXF path when using --dxf.")
    parser.add_argument("--region-bbox", help="Optional crop box 'xmin,ymin,xmax,ymax' for a single floor on a combined sheet.")
    parser.add_argument("--floors", help="Comma-separated floor names (low to high).")
    parser.add_argument("--targets", help="Comma-separated target floor names.")
    parser.add_argument("--roof-floor", help="Comma-separated roof floor name(s).")
    parser.add_argument("--slab-beam-mode", help="auto | one_way | double | one_way_multi | cross | grid | none.")
    parser.add_argument("--slab-beam-direction", help="short_span | long_span | x | y.")
    parser.add_argument("--slab-trigger-span", type=float, help="Span threshold in mm to add open-slab beams.")
    parser.add_argument("--slab-target-span", type=float, help="Target sub-slab span in mm.")
    parser.add_argument("--slab-grid", help="Grid counts for grid mode, e.g. '2x2'.")
    parser.add_argument("--export-json", help="Save aligned shear-wall layout JSON for build_nsmodel.py.")
    parser.add_argument("--export-beam-loads-csv", help="Save beam partition line loads CSV for YJK import (E5).")
    parser.add_argument(
        "--stage",
        choices=["preflight", "shear-walls", "primary-beams", "infill-walls", "sub-beams", "all", "validate", "clear-all"],
        default="all",
    )
    parser.add_argument("--create-cad-fallback", action="store_true", help="Allow spawning hidden AutoCAD COM server if GetActiveObject fails.")
    parser.add_argument("--no-save", action="store_true", help="Do not call doc.Save() in AutoCAD COM mode.")
    args = parser.parse_args()

    slab_override = {}
    if args.slab_beam_mode: slab_override["mode"] = args.slab_beam_mode
    if args.slab_beam_direction: slab_override["direction"] = args.slab_beam_direction
    if args.slab_trigger_span is not None: slab_override["trigger_span_mm"] = args.slab_trigger_span
    if args.slab_target_span is not None: slab_override["target_slab_span_mm"] = args.slab_target_span
    if args.slab_grid: slab_override["grid_counts"] = args.slab_grid

    cfg = load_project_config(
        config_path=args.config,
        project_dir=args.project_dir,
        dwg_dir=args.dwg_dir,
        floors_arg=args.floors,
        targets_arg=args.targets,
        roof_floor=args.roof_floor,
        slab_beam_override=slab_override or None,
    )
    region_bbox = None
    if args.region_bbox:
        parts = [float(p.strip()) for p in args.region_bbox.split(",") if p.strip()]
        if len(parts) != 4:
            raise SystemExit("STATUS: FAILED — --region-bbox requires 4 numbers: xmin,ymin,xmax,ymax")
        region_bbox = parts

    if args.dxf:
        report, exported = _run_dxf(args, cfg, region_bbox)
    else:
        report, exported = _run_com(args, cfg, region_bbox)

    if args.export_json and exported:
        ref_axes = exported[0]["layout"].get("axes", [])
        aligned = []
        for idx, entry in enumerate(exported):
            lay = entry["layout"]
            if idx == 0 or not ref_axes or not lay.get("axes"):
                tf = {"dx": 0.0, "dy": 0.0, "matched_axes": len(lay.get("axes", []))}
                tr = lay
            else:
                tf = compute_axis_alignment_translation(ref_axes, lay["axes"])
                tr = translate_floor_layout(lay, tf)
            aligned.append(
                {
                    "floor_name": entry["floor_name"],
                    "std_flr": entry["std_flr"],
                    "height": entry["height"],
                    "doc_name": entry["doc_name"],
                    "transform": tf,
                    "axes": tr.get("axes", []),
                    "shear_wall_axes": tr.get("shear_wall_axes", []),
                    "shear_walls": tr.get("shear_walls", []),
                    "shear_wall_assemblies": tr.get("shear_wall_assemblies", []),
                    "columns": tr.get("columns", []),
                    "link_beams": tr.get("link_beams", []),
                    "main_beams": tr.get("main_beams", []),
                    "validation_beams": tr.get("validation_beams", []),
                    "cantilever_beams": tr.get("cantilever_beams", []),
                    "edge_beams": tr.get("edge_beams", []),
                    "secondary_beams": tr.get("secondary_beams", []),
                    "beams": tr.get("beams", []),
                    "infill_wall_centerlines": tr.get("infill_wall_centerlines", []),
                    "replaced_infill_wall_centerlines": tr.get("replaced_infill_wall_centerlines", []),
                    "slabs": tr.get("slabs", []),
                    "partition_loads": tr.get("partition_loads", []),
                    "load_summary": tr.get("load_summary", {}),
                    "engineering_checks": tr.get("engineering_checks", {}),
                    "roof_reference_audit": tr.get("roof_reference_audit", {}),
                    "slab_decision_trace": tr.get("slab_decision_trace", []),
                }
            )
        out_json = Path(args.export_json)
        if not out_json.is_absolute():
            out_json = (cfg["project_dir"] / out_json).resolve()
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(
            json.dumps(
                {
                    "project_name": cfg["project_name"],
                    "structural_system": "shear_wall",
                    "base_elevation_mm": cfg["base_elevation_mm"],
                    "slab_beam_layout": cfg["slab_beam_layout"],
                    "loads": cfg["loads"],
                    "floors": aligned,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        report["exported_layout_json"] = str(out_json)

    if args.export_beam_loads_csv and exported:
        all_rows = []
        for entry in exported:
            all_rows.extend(entry["layout"].get("partition_loads") or [])
        csv_path = Path(args.export_beam_loads_csv)
        if not csv_path.is_absolute():
            csv_path = (cfg["project_dir"] / csv_path).resolve()
        written_csv = export_beam_loads_csv(all_rows, csv_path)
        report["exported_beam_loads_csv"] = str(written_csv)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"STATUS: {'OK' if report.get('ok') else 'FAILED'}")
    if not report.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
