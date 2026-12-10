# -*- coding: utf-8 -*-
"""Portable multi-project configuration loader for structural-plan-layout-workflow."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from floor_naming import normalize_floor_prefix
from load_assignment import DEFAULT_LOAD_CONFIG, normalize_load_config


ENGINE_DIR = Path(__file__).resolve().parent
SKILL_ROOT = ENGINE_DIR.parents[1]  # .../.agents/skills/structural-plan-layout-workflow

DEFAULT_LAYER_CONFIG = {
    "axis": ["通-轴网-轴线"],
    "column": ["建-结构-钢砼"],
    "look_lines": ["建-看线-平剖面", "建-看线1", "建-看线-楼板开洞"],
    "roof_look_lines": ["建-看线3"],
    "opening": ["建-看线-楼板开洞"],
    "stair": ["楼梯间轮廓线"],
    "wall": ["建-结构-气体", "建-结构-砌体"],
    "door_window": ["建-饰材-平面门窗"],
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


def connect_autocad(visible: bool = True):
    """Connect to any running AutoCAD version via pyautocad with multi-version ProgID fallback.

    Fixes [WinError -2147221021] when HKCU/HKCR AutoCAD.Application points to an older installed
    version (e.g. AutoCAD 2023) while a newer version (e.g. AutoCAD 2024 / 24.3) is running.
    """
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
    final_exc = preferred_exc or last_exc
    raise final_exc if final_exc is not None else RuntimeError("No running AutoCAD COM instance found.")


def strip_layer_prefix(layer_name: str) -> str:
    """Strip XREF/bind prefixes like 'FLOOR$0$S-BEAM-I' or 'XREF|AXIS' -> 'S-BEAM-I' / 'AXIS'."""
    text = str(layer_name or "").strip()
    if "$0$" in text:
        text = text.rsplit("$0$", 1)[-1]
    if "|" in text:
        text = text.rsplit("|", 1)[-1]
    return text.strip()


def resolve_ydb_support_dir() -> Path:
    """Locate bundled ydb support scripts inside this skill (with sibling fallback)."""
    candidates = [
        ENGINE_DIR / "ydb",
        SKILL_ROOT.parent / "yjk-database" / "scripts",
    ]
    for candidate in candidates:
        if (candidate / "yjk_db.py").exists():
            return candidate
    return candidates[0]


def ensure_yjk_db_on_path() -> Path:
    """Add bundled ydb scripts directory to sys.path and return its Path."""
    scripts_dir = resolve_ydb_support_dir()
    scripts_str = str(scripts_dir)
    if scripts_str not in sys.path:
        sys.path.insert(0, scripts_str)
    return scripts_dir


def resolve_template_ydb(override: str | Path | None = None) -> Path:
    """Resolve the blank YJK .ydb template path."""
    if override:
        return Path(override).expanduser().resolve()
    candidates = [
        SKILL_ROOT / "assets" / "mini.ydb",
        SKILL_ROOT.parent / "yjk-database" / "ydbs" / "mini.ydb",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _as_layer_list(value: Any, fallback: list[str]) -> list[str]:
    if value is None:
        return list(fallback)
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
        return items or list(fallback)
    if isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value if str(item).strip()]
        return items
    return list(fallback)


def normalize_layer_config(raw: dict[str, Any] | None = None) -> dict[str, list[str]]:
    """Normalize layer mapping dictionary so every key holds a list[str]."""
    raw = raw or {}
    merged = {}
    for key, default_val in DEFAULT_LAYER_CONFIG.items():
        if key in raw and raw[key] is not None:
            merged[key] = _as_layer_list(raw[key], default_val)
        else:
            merged[key] = list(default_val)
    if "look_lines" not in raw:
        for opening_layer in merged["opening"]:
            if opening_layer not in merged["look_lines"]:
                merged["look_lines"].append(opening_layer)
    return merged


def parse_csv_items(text: str | None) -> list[str]:
    if not text:
        return []
    return [part.strip() for part in str(text).split(",") if part.strip()]


def parse_heights_arg(height_arg: str | int | None, floor_count: int, default_height: int = 3000) -> list[int]:
    """Parse either a single integer height or comma-separated per-floor heights."""
    if height_arg is None:
        return [int(default_height)] * floor_count
    text = str(height_arg).strip()
    if not text:
        return [int(default_height)] * floor_count
    parts = [part.strip() for part in text.split(",") if part.strip()]
    values = [int(round(float(part))) for part in parts]
    if len(values) == 1:
        return values * floor_count
    if len(values) != floor_count:
        raise ValueError(
            f"--height received {len(values)} values ({values}), expected 1 or {floor_count} (one per floor)"
        )
    return values


def normalize_floor_specs(
    raw_floors: list[Any],
    dwg_dir: Path,
    default_height: int = 3000,
    roof_floors: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Normalize a list of floor names or dicts into full floor spec records."""
    roof_set = {normalize_floor_prefix(item) for item in (roof_floors or set())}
    specs: list[dict[str, Any]] = []
    for index, entry in enumerate(raw_floors, start=1):
        if isinstance(entry, str):
            name = normalize_floor_prefix(entry)
            dwg_rel = f"{entry}.dwg" if not entry.lower().endswith(".dwg") else entry
            height = int(default_height)
            std_flr = name
            is_roof = name in roof_set
            floor_no = index
        elif isinstance(entry, dict):
            raw_name = entry.get("name") or entry.get("floor") or f"{index}F"
            name = normalize_floor_prefix(raw_name)
            dwg_val = entry.get("dwg") or entry.get("file") or f"{raw_name}.dwg"
            dwg_rel = str(dwg_val)
            height = int(round(float(entry.get("height", default_height))))
            std_flr = normalize_floor_prefix(entry.get("std_flr") or entry.get("std_floor") or name)
            is_roof = bool(entry.get("is_roof", False)) or (name in roof_set)
            floor_no = int(entry.get("floor_no", index))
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
                "region_bbox": list(entry["region_bbox"]) if isinstance(entry, dict) and entry.get("region_bbox") else None,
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
    template_ydb: str | Path | None = None,
    slab_beam_override: dict[str, Any] | None = None,
    loads_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load and merge JSON project config with CLI overrides."""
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
        resolved_project_dir = (
            p.resolve() if p.is_absolute() else ((cfg_file.parent if cfg_file else Path.cwd()) / p).resolve()
        )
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

    floor_specs = normalize_floor_specs(
        raw_floors,
        dwg_dir=resolved_dwg_dir,
        default_height=default_height,
        roof_floors=roof_floors_raw,
    )

    if height_arg is not None and floor_specs:
        heights = parse_heights_arg(height_arg, len(floor_specs), default_height=default_height)
        for spec, h in zip(floor_specs, heights):
            spec["height"] = h

    if targets_arg is not None:
        targets = [
            normalize_floor_prefix(item)
            for item in (parse_csv_items(targets_arg) if isinstance(targets_arg, str) else list(targets_arg))
        ]
    elif raw_cfg.get("targets"):
        targets = [normalize_floor_prefix(item) for item in raw_cfg["targets"]]
    else:
        targets = [spec["name"] for spec in floor_specs]

    resolved_template = resolve_template_ydb(template_ydb or raw_cfg.get("template_ydb"))

    slab_beam_cfg = dict(raw_cfg.get("slab_beam_layout") or {})
    if slab_beam_override:
        for k, v in slab_beam_override.items():
            if v is not None:
                slab_beam_cfg[k] = v

    loads_cfg = normalize_load_config(raw_cfg.get("loads"))
    if loads_override:
        loads_cfg = normalize_load_config({**loads_cfg, **{k: v for k, v in loads_override.items() if v is not None}})

    return {
        "config_path": str(cfg_file) if cfg_file else None,
        "project_name": raw_cfg.get("project_name") or resolved_project_dir.name,
        "structural_system": raw_cfg.get("structural_system") or "frame",
        "project_dir": resolved_project_dir,
        "dwg_dir": resolved_dwg_dir,
        "output_dir": resolved_output_dir,
        "layers": layers,
        "floors": floor_specs,
        "targets": targets,
        "default_height_mm": default_height,
        "base_elevation_mm": base_elevation,
        "template_ydb": resolved_template,
        "slab_beam_layout": slab_beam_cfg or None,
        "loads": loads_cfg,
    }
