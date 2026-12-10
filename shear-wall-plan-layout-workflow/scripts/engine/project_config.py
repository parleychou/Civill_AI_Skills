# -*- coding: utf-8 -*-
"""Portable multi-project configuration loader for shear-wall-plan-layout-workflow."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from floor_naming import normalize_floor_prefix
from load_assignment import DEFAULT_LOAD_CONFIG, normalize_load_config

ENGINE_DIR = Path(__file__).resolve().parent
SKILL_ROOT = ENGINE_DIR.parents[1]

# Defaults cover both THAPE residential shear-wall CAD standards (18#楼) and common Chinese CAD standards.
DEFAULT_LAYER_CONFIG: dict[str, list[str]] = {
    "axis": ["0-AD-AXIS-AXIS", "AD-AXIS-AXIS", "AD-ARCH-AXIS", "通-轴网-轴线", "AXIS"],
    "shear_wall": ["0-S_WALL", "S_WALL", "AI-剪力墙", "剪力墙", "砼墙"],
    "column": ["S_COLU", "AI-柱", "建-结构-钢砼", "COL"],
    "look_lines": ["FrameLine_Room", "AE-ELEV-4", "建-看线-平剖面", "建-看线1"],
    "roof_look_lines": ["建-看线3", "AE-ROOF-RIDG"],
    "opening": ["AE-HOLE", "S_HOLE", "W-HOLE", "电井留洞", "建-看线-楼板开洞"],
    "stair": ["0-AE-STAR-LT", "楼梯间轮廓线", "AE-STAR-LT"],
    "infill_wall": ["0-AE-WALL", "AE-WALL", "建-结构-砌体", "建-结构-气体"],
    "door_window": ["0-AE-DOOR-INSD", "0-AE-WIND", "AE-DOOR-INSD", "AE-WIND", "建-饰材-平面门窗"],
    "room_text": ["0-AD-NAME-ROOM", "AD-NAME-ROOM"],
}

DEFAULT_SHEAR_WALL_PARAMS: dict[str, Any] = {
    "min_thickness_mm": 120.0,
    "max_thickness_mm": 450.0,
    "min_wall_length_mm": 350.0,
    "junction_extend_tol_mm": 260.0,
    "column_min_dim_mm": 150.0,
    "column_max_aspect_ratio": 4.0,
    "column_max_dim_mm": 2000.0,
    "promote_short_thick_limb_as_column": True,
    "short_thick_limb_max_len_mm": 1000.0,
    "short_thick_limb_min_thk_mm": 400.0,
    "short_thick_limb_max_ratio": 2.0,
    "joint_merge_col_factor": 2.0,
    "joint_merge_max_mm": 1200.0,
    "column_node_unify_tol_mm": 300.0,
    "loop_closure_gap_tol_mm": 350.0,
    "loop_closure_recovery_gap_tol_mm": 600.0,
    "min_slab_area_coverage_ratio": 0.85,
    "min_frame_loop_closure_ratio": 0.80,
    "axis_parallel_hard_tol_deg": 5.0,
    "min_beam_wall_clearance_mm": 350.0,
    "min_beam_beam_clearance_mm": 350.0,
    "link_beam_min_span_mm": 400.0,
    "link_beam_max_span_mm": 3800.0,
    "link_beam_lateral_tol_mm": 120.0,
    "main_beam_min_span_mm": 800.0,
    "main_beam_max_span_mm": 9000.0,
    "cantilever_min_span_mm": 700.0,
    "cantilever_max_span_mm": 3500.0,
    "prune_unclosed_cantilevers": True,
    "edge_beam_min_length_mm": 600.0,
    "edge_beam_long_boundary_mm": 3500.0,
    "opening_min_area_mm2": 180000.0,
    "stair_cluster_gap_mm": 700.0,
}

DEFAULT_SLAB_BEAM_LAYOUT: dict[str, Any] = {
    "mode": "auto",
    "direction": "short_span",
    "trigger_span_mm": 5400.0,
    "target_slab_span_mm": 3900.0,
    "min_beam_length_mm": 1500.0,
    "min_beam_spacing_mm": 900.0,
    "aspect_ratio_one_way": 1.5,
    "double_count": 2,
    "grid_counts": [2, 2],
    "hole_skip_coverage": 0.85,
    "stair_skip_coverage": 0.85,
    "apply_to_roof": True,
}

AUTOCAD_PROGID_FALLBACKS = (
    "AutoCAD.Application",
    "AutoCAD.Application.25",
    "AutoCAD.Application.24.3",
    "AutoCAD.Application.24.2",
    "AutoCAD.Application.24.1",
    "AutoCAD.Application.24",
    "AutoCAD.Application.23.1",
    "AutoCAD.Application.23",
)


def connect_autocad(visible: bool = True, create_fallback: bool = False):
    """Connect to a running AutoCAD instance via COM with multi-version ProgID fallback."""
    import time
    import comtypes.client
    from pyautocad import Autocad

    acad = Autocad(create_if_not_exists=False, visible=visible)
    preferred_exc = None
    last_exc = None
    for progid in AUTOCAD_PROGID_FALLBACKS:
        try:
            app = comtypes.client.GetActiveObject(progid, dynamic=True)
            _ = app.ActiveDocument
            acad._app = app
            return acad
        except Exception as exc:
            last_exc = exc
            if preferred_exc is None and "-2147221021" in str(exc):
                preferred_exc = exc
            continue
    if create_fallback:
        for progid in ("AutoCAD.Application.24.3", "AutoCAD.Application.24.2", "AutoCAD.Application"):
            try:
                app = comtypes.client.CreateObject(progid, dynamic=True)
                time.sleep(2.0)
                acad._app = app
                return acad
            except Exception as exc:
                last_exc = exc
                continue
    final_exc = preferred_exc or last_exc
    raise final_exc if final_exc is not None else RuntimeError("No running AutoCAD COM instance found.")


def strip_layer_prefix(layer_name: str) -> str:
    text = str(layer_name or "").strip()
    if "$0$" in text:
        text = text.rsplit("$0$", 1)[-1]
    if "|" in text:
        text = text.rsplit("|", 1)[-1]
    return text.strip()


def _as_layer_list(value: Any, fallback: list[str]) -> list[str]:
    if value is None:
        return list(fallback)
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
        return items or list(fallback)
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return list(fallback)


def normalize_layer_config(raw: dict[str, Any] | None = None) -> dict[str, list[str]]:
    raw = raw or {}
    merged: dict[str, list[str]] = {}
    for key, default_val in DEFAULT_LAYER_CONFIG.items():
        if key in raw and raw[key] is not None:
            merged[key] = _as_layer_list(raw[key], default_val)
        elif key == "infill_wall" and "wall" in raw and raw["wall"] is not None:
            merged[key] = _as_layer_list(raw["wall"], default_val)
        else:
            merged[key] = list(default_val)
    return merged


def parse_csv_items(text: str | None) -> list[str]:
    if not text:
        return []
    return [part.strip() for part in str(text).split(",") if part.strip()]


def parse_heights_arg(height_arg: str | int | None, floor_count: int, default_height: int = 3000) -> list[int]:
    if height_arg is None:
        return [int(default_height)] * floor_count
    text = str(height_arg).strip()
    if not text:
        return [int(default_height)] * floor_count
    values = [int(round(float(part.strip()))) for part in text.split(",") if part.strip()]
    if len(values) == 1:
        return values * floor_count
    if len(values) != floor_count:
        raise ValueError(f"--height got {len(values)} values, expected 1 or {floor_count}")
    return values


def normalize_floor_specs(
    raw_floors: list[Any],
    dwg_dir: Path,
    default_height: int = 3000,
    roof_floors: set[str] | None = None,
) -> list[dict[str, Any]]:
    roof_set = {normalize_floor_prefix(item) for item in (roof_floors or set())}
    specs: list[dict[str, Any]] = []
    for index, entry in enumerate(raw_floors, start=1):
        if isinstance(entry, str):
            name = normalize_floor_prefix(entry)
            dwg_rel = entry if entry.lower().endswith((".dwg", ".dxf")) else f"{entry}.dwg"
            height = int(default_height)
            std_flr = name
            is_roof = name in roof_set
            floor_no = index
            bbox = None
        elif isinstance(entry, dict):
            raw_name = entry.get("name") or entry.get("floor") or f"{index}F"
            name = normalize_floor_prefix(raw_name)
            dwg_rel = str(entry.get("dwg") or entry.get("dxf") or entry.get("file") or f"{raw_name}.dwg")
            height = int(round(float(entry.get("height", default_height))))
            std_flr = str(entry.get("std_flr") or entry.get("std_floor") or name).strip()
            is_roof = bool(entry.get("is_roof", False)) or (name in roof_set)
            floor_no = int(entry.get("floor_no", index))
            bbox = list(entry["region_bbox"]) if entry.get("region_bbox") else None
        else:
            raise ValueError(f"Unsupported floor entry: {entry!r}")

        dwg_path = Path(dwg_rel)
        if not dwg_path.is_absolute():
            dwg_path = (dwg_dir / dwg_path).resolve()

        specs.append(
            {
                "name": name,
                "raw_name": str(entry if isinstance(entry, str) else entry.get("name", name)),
                "dwg": str(dwg_path),
                "dwg_name": dwg_path.name,
                "height": height,
                "std_flr": std_flr,
                "is_roof": is_roof,
                "floor_no": floor_no,
                "region_bbox": bbox,
            }
        )
    return specs


def load_project_config(
    config_path: str | Path | None = None,
    project_dir: str | Path | None = None,
    dwg_dir: str | Path | None = None,
    output_dir: str | Path | None = None,
    floors_arg: str | list[str] | None = None,
    targets_arg: str | list[str] | None = None,
    height_arg: str | int | None = None,
    roof_floor: str | None = None,
    layers_override: dict[str, Any] | None = None,
    slab_beam_override: dict[str, Any] | None = None,
    shear_params_override: dict[str, Any] | None = None,
    loads_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_cfg: dict[str, Any] = {}
    cfg_file: Path | None = None
    if config_path:
        cfg_file = Path(config_path).expanduser().resolve()
        if not cfg_file.exists():
            raise FileNotFoundError(f"Project config file not found: {cfg_file}")
        raw_cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))

    if project_dir:
        resolved_project_dir = Path(project_dir).expanduser().resolve()
    elif raw_cfg.get("project_dir"):
        p = Path(raw_cfg["project_dir"])
        resolved_project_dir = p.resolve() if p.is_absolute() else ((cfg_file.parent if cfg_file else Path.cwd()) / p).resolve()
    elif cfg_file:
        resolved_project_dir = cfg_file.parent.resolve()
    else:
        resolved_project_dir = Path.cwd().resolve()

    if dwg_dir:
        resolved_dwg_dir = Path(dwg_dir).expanduser().resolve()
    elif raw_cfg.get("dwg_dir"):
        p = Path(raw_cfg["dwg_dir"])
        resolved_dwg_dir = p.resolve() if p.is_absolute() else (resolved_project_dir / p).resolve()
    else:
        resolved_dwg_dir = resolved_project_dir

    if output_dir:
        resolved_output_dir = Path(output_dir).expanduser().resolve()
    elif raw_cfg.get("output_dir"):
        p = Path(raw_cfg["output_dir"])
        resolved_output_dir = p.resolve() if p.is_absolute() else (resolved_project_dir / p).resolve()
    else:
        resolved_output_dir = resolved_project_dir / "outputs"

    merged_raw_layers = dict(raw_cfg.get("layers") or {})
    if layers_override:
        merged_raw_layers.update(layers_override)
    layers = normalize_layer_config(merged_raw_layers)

    default_height = int(round(float(raw_cfg.get("default_height_mm", 3000))))
    base_elevation = float(raw_cfg.get("base_elevation_mm", 0.0))

    roof_floors_raw = set(raw_cfg.get("roof_floors") or [])
    if roof_floor:
        roof_floors_raw.update(parse_csv_items(roof_floor))

    if floors_arg is not None:
        raw_floors = parse_csv_items(floors_arg) if isinstance(floors_arg, str) else list(floors_arg)
    elif raw_cfg.get("floors"):
        raw_floors = list(raw_cfg["floors"])
    else:
        raw_floors = []

    floor_specs = normalize_floor_specs(raw_floors, dwg_dir=resolved_dwg_dir, default_height=default_height, roof_floors=roof_floors_raw)
    if height_arg is not None and floor_specs:
        for spec, h in zip(floor_specs, parse_heights_arg(height_arg, len(floor_specs), default_height=default_height)):
            spec["height"] = h

    if targets_arg is not None:
        targets = [normalize_floor_prefix(item) for item in (parse_csv_items(targets_arg) if isinstance(targets_arg, str) else list(targets_arg))]
    elif raw_cfg.get("targets"):
        targets = [normalize_floor_prefix(item) for item in raw_cfg["targets"]]
    else:
        targets = [spec["name"] for spec in floor_specs]

    slab_beam_cfg = dict(DEFAULT_SLAB_BEAM_LAYOUT)
    slab_beam_cfg.update(raw_cfg.get("slab_beam_layout") or {})
    if slab_beam_override:
        for k, v in slab_beam_override.items():
            if v is not None:
                slab_beam_cfg[k] = v

    shear_params = dict(DEFAULT_SHEAR_WALL_PARAMS)
    shear_params.update(raw_cfg.get("shear_wall_params") or {})
    if shear_params_override:
        for k, v in shear_params_override.items():
            if v is not None:
                shear_params[k] = v

    loads_cfg = normalize_load_config(raw_cfg.get("loads"))
    if loads_override:
        loads_cfg = normalize_load_config({**loads_cfg, **{k: v for k, v in loads_override.items() if v is not None}})

    return {
        "config_path": str(cfg_file) if cfg_file else None,
        "project_name": raw_cfg.get("project_name") or resolved_project_dir.name,
        "structural_system": "shear_wall",
        "project_dir": resolved_project_dir,
        "dwg_dir": resolved_dwg_dir,
        "output_dir": resolved_output_dir,
        "layers": layers,
        "floors": floor_specs,
        "targets": targets,
        "default_height_mm": default_height,
        "base_elevation_mm": base_elevation,
        "slab_beam_layout": slab_beam_cfg,
        "shear_wall_params": shear_params,
        "loads": loads_cfg,
    }
