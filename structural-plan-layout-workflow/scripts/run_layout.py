# -*- coding: utf-8 -*-
"""Unified single-floor and multi-floor AutoCAD structural plan layout CLI."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from cad_axes_columns import build_axis_boundary_polygon
from floor_column_propagation import propagate_columns_upward
from floor_layout_pipeline import build_floor_layout
from floor_naming import resolve_floor_prefix
from load_assignment import export_beam_loads_csv, validate_floor_loads
from project_config import load_project_config, parse_csv_items
from slab_closure_review import (
    audit_frame_axis_parallel_alignment,
    audit_frame_column_node_unification,
    evaluate_frame_slab_area_coverage,
)


WALL_LAYERS = {
    "wall_centerline": {"name": "wall_centerline_auto", "color": 6},
    "wall_id": {"name": "wall_id_auto", "color": 6},
}

SLAB_LAYERS = {
    "outline": {"name": "slab_outline_auto", "color": 141},
    "id": {"name": "slab_id_auto", "color": 141},
    "thickness": {"name": "slab_thickness_auto", "color": 2},
}


def _activate_layer(doc, layer_name, color):
    from tools.draw_axes_and_columns import ensure_layer

    layer = ensure_layer(doc, layer_name, color)
    for attr, value in (("LayerOn", True), ("Freeze", False), ("Lock", False)):
        try:
            setattr(layer, attr, value)
        except Exception:
            pass
    return layer


def _ensure_all_layers(doc):
    from tools.draw_axes_and_columns import OUTPUT_LAYERS as AXIS_LAYERS
    from tools.draw_main_beams import OUTPUT_LAYERS as BEAM_LAYERS

    for cfg in AXIS_LAYERS.values():
        _activate_layer(doc, cfg["name"], cfg["color"])
    for cfg in BEAM_LAYERS.values():
        _activate_layer(doc, cfg["name"], cfg["color"])
    for cfg in WALL_LAYERS.values():
        _activate_layer(doc, cfg["name"], cfg["color"])
    for cfg in SLAB_LAYERS.values():
        _activate_layer(doc, cfg["name"], cfg["color"])


def _clear_all_auto_layers(doc):
    from tools.draw_axes_and_columns import OUTPUT_LAYERS as AXIS_LAYERS
    from tools.draw_main_beams import LEGACY_CLEAR_LAYERS, OUTPUT_LAYERS as BEAM_LAYERS, clear_layers

    names = [cfg["name"] for cfg in AXIS_LAYERS.values()]
    names.extend(cfg["name"] for cfg in BEAM_LAYERS.values())
    names.extend(cfg["name"] for cfg in WALL_LAYERS.values())
    names.extend(cfg["name"] for cfg in SLAB_LAYERS.values())
    names.extend(LEGACY_CLEAR_LAYERS)
    names.append("wall_outline_auto")
    return clear_layers(doc, names)


def _draw_walls(doc, wall_centerlines):
    from pyautocad import APoint
    from tools.draw_axes_and_columns import add_lwpolyline

    model = doc.ModelSpace
    line_count = 0
    id_count = 0
    for index, line in enumerate(wall_centerlines, start=1):
        cl = add_lwpolyline(model, [line["start"], line["end"]], closed=False)
        cl.Layer = WALL_LAYERS["wall_centerline"]["name"]
        try:
            cl.ConstantWidth = 120.0
        except Exception:
            pass
        line_count += 1
        cx = round((float(line["start"][0]) + float(line["end"][0])) / 2.0, 3)
        cy = round((float(line["start"][1]) + float(line["end"][1])) / 2.0, 3)
        txt = model.AddText(f"WALL-{index:03d}", APoint(cx, cy, 0.0), 300.0)
        txt.Layer = WALL_LAYERS["wall_id"]["name"]
        id_count += 1
    return line_count, id_count


def _draw_slabs(doc, slabs, opening_regions):
    from pyautocad import APoint
    from tools.draw_axes_and_columns import add_lwpolyline
    from tools.export_plan_to_ydb import annotate_slabs

    model = doc.ModelSpace
    annotated = annotate_slabs(slabs, opening_regions)
    outline_count = 0
    id_count = 0
    thickness_count = 0
    for slab in annotated:
        outline = add_lwpolyline(model, slab["polygon"], closed=True)
        outline.Layer = SLAB_LAYERS["outline"]["name"]
        try:
            outline.ConstantWidth = 30.0
        except Exception:
            pass
        outline_count += 1
        center = slab["center"]
        t_id = model.AddText(slab["id"], APoint(float(center[0]), float(center[1]), 0.0), 220.0)
        t_id.Layer = SLAB_LAYERS["id"]["name"]
        id_count += 1
        t_thk = model.AddText(
            f"h={slab['thickness']}",
            APoint(float(center[0]), float(center[1]) - 260.0, 0.0),
            200.0,
        )
        t_thk.Layer = SLAB_LAYERS["thickness"]["name"]
        thickness_count += 1
    return outline_count, id_count, thickness_count


def _validate_layout(layout, geometry, load_config=None):
    from tools.validate_secondary_beams import segment_intersects_polygon, wall_aligned

    axes = layout.get("axes", [])
    columns = layout.get("columns", [])
    main_beams = layout.get("main_beams", [])
    slabs = layout.get("slabs", [])
    secondary_beams = layout["secondary_beams"]
    # E6: Check wall_centerline & roof_wall_below_reference secondary beams against active, replaced, and lower-reference walls
    wall_centerlines = (
        list(layout.get("wall_centerlines") or [])
        + list(layout.get("replaced_wall_centerlines") or [])
        + list(layout.get("roof_reference_walls") or [])
    )
    source_counter = Counter(beam.get("generation_source", "unknown") for beam in secondary_beams)
    misaligned = [
        beam["id"]
        for beam in secondary_beams
        if beam.get("generation_source") in ("wall_centerline", "roof_wall_below_reference") and not wall_aligned(beam, wall_centerlines)
    ]
    stair_hits = [
        beam["id"]
        for beam in secondary_beams
        if any(
            segment_intersects_polygon((beam["start"], beam["end"]), region["polygon"])
            for region in geometry.get("stair_regions", [])
        )
    ]
    opening_hits = [
        beam["id"]
        for beam in secondary_beams
        if any(
            segment_intersects_polygon((beam["start"], beam["end"]), region["polygon"])
            for region in geometry.get("opening_regions", [])
        )
    ]
    missing_sections = [
        beam.get("id", "?")
        for beam in layout.get("beams", [])
        if not (beam.get("section") and beam["section"].get("label"))
    ]
    load_val = validate_floor_loads(slabs, load_config=load_config)
    load_sum = layout.get("load_summary") or {}
    all_beams = layout.get("beams", [])
    slab_cov = layout.get("slab_area_coverage") or (
        evaluate_frame_slab_area_coverage(slabs, all_beams)
        if all_beams and all("start" in b and "end" in b for b in all_beams)
        else {
            "slab_area_m2": round(sum(float(s.get("area") or 0.0) for s in slabs) / 1e6, 2),
            "reference_enclosed_area_m2": round(sum(float(s.get("area") or 0.0) for s in slabs) / 1e6, 2),
            "slab_area_coverage_ratio": 1.0 if slabs else 0.0,
            "closed_frame_length_ratio": 1.0 if slabs else 0.0,
            "remaining_disconnected_joints_count": 0,
            "slab_coverage_errors": [],
            "slab_coverage_passed": True,
        }
    )
    loop_rep = layout.get("loop_closure_repairs") or {}
    col_unify_hits = audit_frame_column_node_unification(columns, all_beams)
    axis_parallel_hits = audit_frame_axis_parallel_alignment(all_beams, axes)
    validation_errors = []
    if len(axes) == 0:
        validation_errors.append("No axes found (axes == 0); check layer mapping or ensure axis entities exist in region_bbox.")
    elif len(axes) < 2:
        validation_errors.append(f"Too few axes ({len(axes)} < 2) to form a structural grid.")
    if len(columns) < 1:
        validation_errors.append("No columns detected (columns == 0); check column layer mapping or column size thresholds.")
    if len(main_beams) < 1:
        validation_errors.append("No main beams generated (main_beams == 0); check axes/columns alignment and opening layer mapping.")
    if len(slabs) < 1:
        validation_errors.append("No closed slabs formed (slabs == 0); check perimeter framing or opening layer mapping.")
    if col_unify_hits:
        validation_errors.append(f"Detected {len(col_unify_hits)} un-unified beam endpoint(s) within 300mm of a column node.")
    if axis_parallel_hits:
        validation_errors.append(
            f"HARD RULE: {len(axis_parallel_hits)} beam(s) sit between 0.05 and 5.0 deg off building axes: "
            f"{[h['member_id'] for h in axis_parallel_hits[:8]]}"
        )
    validation_errors.extend(slab_cov.get("slab_coverage_errors") or [])
    validation_errors.extend(load_val.get("load_validation_errors") or [])

    return {
        "secondary_sources": dict(source_counter),
        "slab_area_m2": float(slab_cov.get("slab_area_m2", 0.0)),
        "reference_enclosed_area_m2": float(slab_cov.get("reference_enclosed_area_m2", 0.0)),
        "slab_area_coverage_ratio": float(slab_cov.get("slab_area_coverage_ratio", 1.0)),
        "closed_frame_length_ratio": float(slab_cov.get("closed_frame_length_ratio", 1.0)),
        "closed_loop_repairs_count": int(loop_rep.get("repairs_count", 0)),
        "remaining_disconnected_joints_count": int(slab_cov.get("remaining_disconnected_joints_count", 0)),
        "column_node_unification_violations": len(col_unify_hits),
        "axis_parallel_violations": len(axis_parallel_hits),
        "slab_coverage_passed": bool(slab_cov.get("slab_coverage_passed", True)),
        "wall_aligned_failures": len(misaligned),
        "stair_intersections": len(stair_hits),
        "opening_intersections": len(opening_hits),
        "beams_missing_section": len(missing_sections),
        "slabs_missing_loads": int(load_val["slabs_missing_loads"]),
        "stair_live_mismatches": int(load_val["stair_live_mismatches"]),
        "loaded_slab_area_ratio": float(load_val["loaded_slab_area_ratio"]),
        "partition_walls_replaced_by_beam": int(load_sum.get("partition_walls_replaced_by_beam", 0)),
        "beam_load_count": int(load_sum.get("beam_load_count", 0)),
        "beam_load_total_kn": float(load_sum.get("beam_load_total_kn", 0.0)),
        "loads_passed": bool(load_val["loads_passed"]),
        "engineering_checks": layout.get("engineering_checks") or {},
        "validation_errors": validation_errors,
        "passed": (
            len(validation_errors) == 0
            and len(misaligned) == 0
            and len(stair_hits) == 0
            and len(opening_hits) == 0
            and len(missing_sections) == 0
            and len(col_unify_hits) == 0
            and len(axis_parallel_hits) == 0
            and bool(slab_cov.get("slab_coverage_passed", True))
            and bool(load_val["loads_passed"])
        ),
    }


def _preflight(cfg: dict, dwg_override: str | None) -> dict:
    checks = {
        "project_name": cfg["project_name"],
        "structural_system": cfg["structural_system"],
        "project_dir": str(cfg["project_dir"]),
        "dwg_dir": str(cfg["dwg_dir"]),
        "layers": cfg["layers"],
        "floors": [],
        "autocad_running": False,
        "warnings": [],
        "errors": [],
    }
    if cfg["structural_system"] == "shear_wall":
        checks["warnings"].append(
            "structural_system is 'shear_wall': automated beam layout assumes column-supported frame axes; "
            "verify shear-wall coupling beams and wall segments before YDB export."
        )

    if dwg_override:
        p = Path(dwg_override)
        if not p.is_absolute():
            p = (cfg["dwg_dir"] / p).resolve()
        checks["floors"].append({"name": resolve_floor_prefix(doc_name=p.name), "dwg": str(p), "exists": p.exists()})
    else:
        for spec in cfg["floors"]:
            exists = Path(spec["dwg"]).exists()
            checks["floors"].append(
                {
                    "name": spec["name"],
                    "dwg": spec["dwg"],
                    "height": spec["height"],
                    "std_flr": spec["std_flr"],
                    "is_roof": spec["is_roof"],
                    "exists": exists,
                }
            )
            if not exists:
                checks["warnings"].append(f"DWG file not found on disk (must already be open in AutoCAD): {spec['dwg']}")

    try:
        from project_config import connect_autocad

        acad = connect_autocad(visible=True)
        active_name = getattr(acad.doc, "Name", "")
        checks["autocad_running"] = True
        checks["active_document"] = active_name
    except Exception as exc:
        checks["autocad_running"] = False
        err = str(exc)
        if "-2147221021" in err or "Operation unavailable" in err:
            err += " (Check that AutoCAD and Python share the same desktop/privilege, or use --dxf <file.dxf>)"
        checks["errors"].append(f"AutoCAD COM connection failed: {err}")

    checks["ok"] = len(checks["errors"]) == 0
    return checks


def _resolve_doc_list(acad, cfg, dwg_override=None):
    from tools.draw_axes_and_columns import resolve_target_document
    from tools.run_multi_floor_layout import activate_document, resolve_or_open_document, retry_com

    items = []
    if dwg_override:
        p = Path(dwg_override)
        if not p.is_absolute() and (cfg["dwg_dir"] / p).exists():
            p = (cfg["dwg_dir"] / p).resolve()
        if p.exists():
            doc = retry_com(
                lambda: acad.best_interface(
                    resolve_or_open_document(acad, p.stem, dwg_dir=p.parent, dwg_path=str(p))
                ),
                f"resolve {p.name}",
            )
        else:
            doc = retry_com(lambda: acad.best_interface(resolve_target_document(acad, dwg_override)), f"resolve {dwg_override}")
        activate_document(doc, getattr(doc, "Name", ""))
        fname = resolve_floor_prefix(doc_name=getattr(doc, "Name", ""))
        items.append({"name": fname, "doc": doc, "is_roof": None, "target": True})
        return items

    if not cfg["floors"]:
        doc = retry_com(lambda: acad.best_interface(acad.doc), "get active AutoCAD document")
        fname = resolve_floor_prefix(doc_name=getattr(doc, "Name", ""))
        items.append({"name": fname, "doc": doc, "is_roof": None, "target": True})
        return items

    target_set = set(cfg["targets"])
    seen_std = set()
    for spec in cfg["floors"]:
        std_key = spec.get("std_flr") or spec["name"]
        if std_key in seen_std:
            continue
        seen_std.add(std_key)
        doc = retry_com(
            lambda s=spec: acad.best_interface(
                resolve_or_open_document(
                    acad,
                    s.get("raw_name") or s["name"],
                    dwg_dir=cfg["dwg_dir"],
                    dwg_path=s.get("dwg"),
                )
            ),
            f"resolve {spec['name']}",
        )
        items.append(
            {
                "name": spec["name"],
                "std_flr": spec.get("std_flr") or spec["name"],
                "height": spec.get("height", cfg["default_height_mm"]),
                "doc": doc,
                "is_roof": spec.get("is_roof"),
                "region_bbox": spec.get("region_bbox"),
                "target": spec["name"] in target_set,
            }
        )
    return items


def run_stage(stage: str, cfg: dict, dwg_override: str | None = None, save: bool = True) -> dict:
    if stage == "preflight":
        return _preflight(cfg, dwg_override)

    from project_config import connect_autocad
    from tools.clear_secondary_beams import clear_secondary_beam_entities
    from tools.draw_axes_and_columns import (
        draw_axes,
        draw_boundary,
        draw_columns,
        extract_layout_geometry,
    )
    from tools.draw_main_beams import OUTPUT_LAYERS as BEAM_LAYERS, draw_beam, draw_floor_layout, draw_text
    from tools.draw_wall_centerlines import build_wall_centerline_set
    from tools.run_multi_floor_layout import activate_document, retry_com
    from secondary_beam_layout import beam_number_label as secondary_beam_number_label

    acad = connect_autocad(visible=True)
    doc_items = _resolve_doc_list(acad, cfg, dwg_override=dwg_override)
    layer_cfg = cfg["layers"]

    if stage == "clear-all":
        results = {}
        for item in doc_items:
            if not item["target"]:
                continue
            doc = item["doc"]
            activate_document(doc, item["name"])
            removed = retry_com(lambda d=doc: _clear_all_auto_layers(d), f"clear all auto layers for {item['name']}")
            if save:
                retry_com(lambda d=doc: d.Save(), f"save {item['name']}")
            results[item["name"]] = {"doc": getattr(doc, "Name", ""), "removed": removed}
        return {"stage": stage, "ok": True, "floors": results}

    if stage == "clear-secondary":
        results = {}
        for item in doc_items:
            if not item["target"]:
                continue
            doc = item["doc"]
            activate_document(doc, item["name"])
            removed = retry_com(lambda d=doc: clear_secondary_beam_entities(d), f"clear secondary for {item['name']}")
            if save:
                retry_com(lambda d=doc: d.Save(), f"save {item['name']}")
            results[item["name"]] = {"doc": getattr(doc, "Name", ""), "removed": removed}
        return {"stage": stage, "ok": True, "floors": results}

    # Read geometry for all floors in order (low to high)
    for item in doc_items:
        doc = item["doc"]
        activate_document(doc, item["name"])
        item["geometry"] = retry_com(
            lambda d=doc, r=item["is_roof"], b=item.get("region_bbox"): extract_layout_geometry(
                d, layer_config=layer_cfg, is_roof=r, region_bbox=b
            ),
            f"extract layout geometry for {item['name']}",
        )

    # Propagate columns upward when multiple floors are processed
    if len(doc_items) > 1:
        propagated = propagate_columns_upward(
            [
                {"floor_name": it["name"], "axes": it["geometry"]["axes"], "columns": it["geometry"]["columns"]}
                for it in doc_items
            ]
        )
        prop_map = {p["floor_name"]: p for p in propagated}
        for it in doc_items:
            state = prop_map[it["name"]]
            geom = dict(it["geometry"])
            geom["columns"] = state["columns"]
            it["geometry"] = geom
            it["inherited_columns"] = int(state.get("inherited_count", 0))
    else:
        for it in doc_items:
            it["inherited_columns"] = 0

    results = {}
    all_passed = True
    previous_layout = None
    slab_beam_cfg = cfg.get("slab_beam_layout")
    exported_floors = []
    for idx, item in enumerate(doc_items):
        doc = item["doc"]
        geometry = item["geometry"]
        is_top = bool(item["is_roof"]) if item["is_roof"] is not None else (len(doc_items) > 1 and idx == len(doc_items) - 1)
        layout = build_floor_layout(
            geometry,
            floor_prefix=item["name"],
            doc_name=getattr(doc, "Name", ""),
            lower_layout=previous_layout,
            is_top_floor=is_top,
            layer_config=layer_cfg,
            slab_beam_config=slab_beam_cfg,
            story_height_mm=item.get("height", cfg["default_height_mm"]),
            load_config=cfg.get("loads"),
        )
        previous_layout = layout
        exported_floors.append(
            {
                "floor_name": item["name"],
                "std_flr": item.get("std_flr") or item["name"],
                "height": item.get("height", cfg["default_height_mm"]),
                "doc_name": getattr(doc, "Name", ""),
                "layout": layout,
                "opening_regions": geometry.get("opening_regions", []),
            }
        )
        if not item["target"]:
            continue

        activate_document(doc, item["name"])
        if stage == "validate":
            val = _validate_layout(layout, geometry, load_config=cfg.get("loads"))
            results[item["name"]] = {"doc": getattr(doc, "Name", ""), **val}
            if not val["passed"]:
                all_passed = False
            continue

        retry_com(lambda d=doc: _ensure_all_layers(d), f"ensure layers for {item['name']}")

        if stage == "axes-columns":
            from tools.draw_axes_and_columns import OUTPUT_LAYERS as AXIS_LAYERS
            from tools.draw_main_beams import clear_layers

            removed = retry_com(
                lambda d=doc: clear_layers(d, [c["name"] for c in AXIS_LAYERS.values()]),
                f"clear axis/col layers for {item['name']}",
            )
            b_cnt = draw_boundary(doc, build_axis_boundary_polygon(layout["axes"], offset=2000.0))
            a_cnt, at_cnt = draw_axes(doc, layout["axes"])
            c_cnt, cm_cnt, ct_cnt = draw_columns(doc, layout["columns"])
            results[item["name"]] = {
                "doc": getattr(doc, "Name", ""),
                "removed": removed,
                "boundary": b_cnt,
                "axes": a_cnt,
                "axis_texts": at_cnt,
                "columns": c_cnt,
                "column_marks": cm_cnt,
                "column_texts": ct_cnt,
                "inherited_columns": item["inherited_columns"],
            }
        elif stage == "walls":
            from tools.draw_main_beams import clear_layers

            removed = retry_com(
                lambda d=doc: clear_layers(d, [c["name"] for c in WALL_LAYERS.values()]),
                f"clear wall layers for {item['name']}",
            )
            filtered_walls = build_wall_centerline_set(geometry)["wall_centerlines"]
            w_cnt, wt_cnt = _draw_walls(doc, filtered_walls)
            results[item["name"]] = {"doc": getattr(doc, "Name", ""), "removed": removed, "walls": w_cnt, "wall_ids": wt_cnt}
        elif stage == "secondary-beams":
            removed = retry_com(lambda d=doc: clear_secondary_beam_entities(d), f"clear secondary for {item['name']}")
            model = doc.ModelSpace
            s_cnt = 0
            s_size = 0
            s_id = 0
            for beam in layout["secondary_beams"]:
                draw_beam(model, beam, BEAM_LAYERS["secondary_beam"]["name"], BEAM_LAYERS["secondary_beam"]["width"])
                s_cnt += 1
                lbl = beam.get("section", {}).get("label", "")
                if lbl:
                    draw_text(model, beam, lbl, BEAM_LAYERS["beam_size"]["name"], 250.0, offset_y=0.0)
                    s_size += 1
                bid = secondary_beam_number_label(beam)
                if bid:
                    draw_text(model, beam, bid, BEAM_LAYERS["secondary_beam_id"]["name"], 220.0, offset_y=-260.0)
                    s_id += 1
            val = _validate_layout(layout, geometry, load_config=cfg.get("loads"))
            if not val["passed"]:
                all_passed = False
            results[item["name"]] = {
                "doc": getattr(doc, "Name", ""),
                "removed": removed,
                "secondary_beams": s_cnt,
                "secondary_sizes": s_size,
                "secondary_ids": s_id,
                **val,
            }
        elif stage in {"primary-beams", "all"}:
            removed = retry_com(lambda d=doc: _clear_all_auto_layers(d), f"clear auto layers for {item['name']}")
            b_cnt = draw_boundary(doc, build_axis_boundary_polygon(layout["axes"], offset=2000.0))
            a_cnt, at_cnt = draw_axes(doc, layout["axes"])
            c_cnt, cm_cnt, ct_cnt = draw_columns(doc, layout["columns"])
            draw_payload = dict(layout)
            if stage == "primary-beams":
                draw_payload["secondary_beams"] = []
            beam_counts = draw_floor_layout(doc, draw_payload)
            floor_rep = {
                "doc": getattr(doc, "Name", ""),
                "removed": removed,
                "boundary": b_cnt,
                "axes": a_cnt,
                "columns": c_cnt,
                "inherited_columns": item["inherited_columns"],
                **beam_counts,
            }
            if stage == "all":
                filtered_walls = build_wall_centerline_set(geometry)["wall_centerlines"]
                w_cnt, wt_cnt = _draw_walls(doc, filtered_walls)
                sl_cnt, slid_cnt, slt_cnt = _draw_slabs(doc, layout["slabs"], geometry.get("opening_regions", []))
                val = _validate_layout(layout, geometry, load_config=cfg.get("loads"))
                if not val["passed"]:
                    all_passed = False
                floor_rep.update(
                    {
                        "walls": w_cnt,
                        "wall_ids": wt_cnt,
                        "slabs": sl_cnt,
                        "slab_ids": slid_cnt,
                        "slab_thickness_labels": slt_cnt,
                        **val,
                    }
                )
            results[item["name"]] = floor_rep

        try:
            doc.Regen(1)
        except Exception:
            pass
        if save:
            retry_com(lambda d=doc: d.Save(), f"save {item['name']}")

    return {"stage": stage, "ok": all_passed, "floors": results, "_exported_floors": exported_floors}


def main():
    parser = argparse.ArgumentParser(
        description="Run single-floor or multi-floor AutoCAD structural plan layout workflow."
    )
    parser.add_argument("--config", help="Path to layout_config.json (recommended).")
    parser.add_argument("--project-dir", help="Project folder (e.g., 框架结构).")
    parser.add_argument("--dwg-dir", help="Directory containing floor DWGs (defaults to project-dir).")
    parser.add_argument("--dwg", help="Run on a single specific DWG filename or path.")
    parser.add_argument("--dxf", help="Run offline on a DXF file via ezdxf (no AutoCAD COM needed; writes *_layout.dxf).")
    parser.add_argument("--out-dxf", help="Output DXF path when using --dxf (defaults to <output_dir>/<stem>_structural_layout.dxf).")
    parser.add_argument("--region-bbox", help="Optional crop box 'xmin,ymin,xmax,ymax' for a single floor inside a combined multi-floor sheet.")
    parser.add_argument("--floors", help="Comma-separated floor names in low-to-high order (overrides config).")
    parser.add_argument("--targets", help="Comma-separated target floor names to redraw (overrides config).")
    parser.add_argument("--roof-floor", help="Comma-separated roof floor name(s) (overrides config).")
    parser.add_argument(
        "--slab-beam-mode",
        help="Open-slab secondary beam pattern: auto | one_way (单向次梁) | double (双梁) | one_way_multi (单向多次梁) | cross (十字梁) | grid (井字梁) | none.",
    )
    parser.add_argument("--slab-beam-direction", help="One-way/double beam span direction: short_span | long_span | x | y.")
    parser.add_argument("--slab-trigger-span", type=float, help="Span threshold in mm to add slab beams (default 6000).")
    parser.add_argument("--slab-target-span", type=float, help="Target sub-slab span in mm for auto/multi modes (default 4000).")
    parser.add_argument("--slab-grid", help="Grid beam counts for grid (井字梁) mode, e.g. '2x2' or '2,1'.")
    parser.add_argument("--export-json", help="Save aligned multi-floor layout payload JSON for build_nsmodel.py.")
    parser.add_argument("--export-beam-loads-csv", help="Save beam partition line loads CSV for YJK import (E5).")
    parser.add_argument(
        "--stage",
        choices=[
            "preflight",
            "axes-columns",
            "primary-beams",
            "walls",
            "secondary-beams",
            "all",
            "validate",
            "clear-secondary",
            "clear-all",
        ],
        default="all",
        help="Workflow stage to execute.",
    )
    parser.add_argument("--no-save", action="store_true", help="Do not call doc.Save() after drawing.")
    args = parser.parse_args()

    slab_override = {}
    if args.slab_beam_mode:
        slab_override["mode"] = args.slab_beam_mode
    if args.slab_beam_direction:
        slab_override["direction"] = args.slab_beam_direction
    if args.slab_trigger_span is not None:
        slab_override["trigger_span_mm"] = args.slab_trigger_span
    if args.slab_target_span is not None:
        slab_override["target_slab_span_mm"] = args.slab_target_span
    if args.slab_grid:
        slab_override["grid_counts"] = args.slab_grid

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
        from dxf_cad_io import extract_layout_geometry_from_dxf, write_layout_to_dxf

        dxf_path = Path(args.dxf).expanduser()
        if not dxf_path.is_absolute() and (cfg["dwg_dir"] / dxf_path).exists():
            dxf_path = (cfg["dwg_dir"] / dxf_path).resolve()
        else:
            dxf_path = dxf_path.resolve()
        if not dxf_path.exists():
            raise SystemExit(f"STATUS: FAILED — DXF file not found: {dxf_path}")
        floor_name = (
            cfg["targets"][0]
            if cfg.get("targets")
            else resolve_floor_prefix(doc_name=dxf_path.name)
        )
        floor_spec = next((f for f in cfg.get("floors", []) if f["name"] == floor_name), None)
        is_roof = floor_spec.get("is_roof") if floor_spec else None
        bbox = region_bbox or (floor_spec.get("region_bbox") if floor_spec else None)
        geom = extract_layout_geometry_from_dxf(dxf_path, layer_config=cfg["layers"], is_roof=is_roof, region_bbox=bbox)
        layout = build_floor_layout(
            geom,
            floor_prefix=floor_name,
            doc_name=dxf_path.name,
            is_top_floor=bool(is_roof),
            layer_config=cfg["layers"],
            slab_beam_config=cfg.get("slab_beam_layout"),
            story_height_mm=(floor_spec.get("height") if floor_spec else cfg["default_height_mm"]),
            load_config=cfg.get("loads"),
        )
        val = _validate_layout(layout, geom, load_config=cfg.get("loads"))
        out_dxf_path = (
            Path(args.out_dxf).expanduser().resolve()
            if args.out_dxf
            else (cfg["output_dir"] / f"{dxf_path.stem}_{floor_name}_structural_layout.dxf").resolve()
        )
        drawn_counts = {}
        if args.stage != "validate":
            drawn_counts = write_layout_to_dxf(dxf_path, out_dxf_path, layout, opening_regions=geom.get("opening_regions", []))
        report = {
            "stage": args.stage,
            "backend": "ezdxf",
            "ok": bool(val["passed"]),
            "floors": {
                floor_name: {
                    "doc": dxf_path.name,
                    "output_dxf": str(out_dxf_path) if drawn_counts else None,
                    "axes": len(layout["axes"]),
                    "columns": len(layout["columns"]),
                    "main_beams": len(layout["main_beams"]),
                    "validation_beams": len(layout["validation_beams"]),
                    "cantilever_beams": len(layout["cantilever_beams"]),
                    "edge_beams": len(layout["edge_beams"]),
                    "secondary_beams": len(layout["secondary_beams"]),
                    "walls": len(layout["wall_centerlines"]),
                    "slabs": len(layout["slabs"]),
                    "drawn": drawn_counts,
                    **val,
                }
            },
        }
        exported = [
            {
                "floor_name": floor_name,
                "std_flr": (floor_spec.get("std_flr") if floor_spec else floor_name),
                "height": (floor_spec.get("height") if floor_spec else cfg["default_height_mm"]),
                "doc_name": dxf_path.name,
                "layout": layout,
                "opening_regions": geom.get("opening_regions", []),
            }
        ]
    else:
        report = run_stage(args.stage, cfg, dwg_override=args.dwg, save=not args.no_save)
        exported = report.pop("_exported_floors", None)
    if args.export_json and exported:
        from floor_alignment import compute_axis_alignment_translation, translate_floor_layout
        from tools.export_plan_to_ydb import annotate_slabs

        ref_axes = exported[0]["layout"].get("axes", [])
        aligned_payload = []
        for idx_f, entry in enumerate(exported):
            lay = entry["layout"]
            if idx_f == 0 or not ref_axes or not lay.get("axes"):
                transform = {"dx": 0.0, "dy": 0.0, "matched_axes": len(lay.get("axes", []))}
                translated = lay
            else:
                transform = compute_axis_alignment_translation(ref_axes, lay["axes"])
                translated = translate_floor_layout(lay, transform)
            slabs = translated.get("slabs", [])
            if slabs and "dead" not in slabs[0]:
                slabs = annotate_slabs(slabs, entry.get("opening_regions", []))
            aligned_payload.append(
                {
                    "floor_name": entry["floor_name"],
                    "std_flr": entry["std_flr"],
                    "height": entry["height"],
                    "doc_name": entry["doc_name"],
                    "transform": transform,
                    "columns": translated.get("columns", []),
                    "beams": translated.get("beams", []),
                    "wall_centerlines": translated.get("wall_centerlines", []),
                    "replaced_wall_centerlines": translated.get("replaced_wall_centerlines", []),
                    "slabs": slabs,
                    "partition_loads": translated.get("partition_loads", []),
                    "load_summary": translated.get("load_summary", {}),
                    "engineering_checks": translated.get("engineering_checks", {}),
                    "roof_reference_audit": translated.get("roof_reference_audit", {}),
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
                    "base_elevation_mm": cfg["base_elevation_mm"],
                    "slab_beam_layout": cfg.get("slab_beam_layout"),
                    "loads": cfg.get("loads"),
                    "floors": aligned_payload,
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
    status = "OK" if report.get("ok") else "FAILED"
    print(f"STATUS: {status}")
    if not report.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
