"""Config loading and small shared helpers."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULTS = {
    "drawing": {"name_contains": "", "must_be_active": True},
    "blocks": {"beams": "", "columns": ""},
    "layers": {
        "beam_lines": ["S-BEAM-I"],
        "beam_text": ["S-BEAM-TEXT"],
        "slab_text": ["S-SLAB-TEXT"],
        "column_poly": ["S-COLS"],
    },
    "storey": {"height": 4200.0, "top_elevation": 4200.0, "origin": None},
    "model": {"default_slab_thickness": 120, "slab_thickness_table": {}},
    "tolerances": {
        "pair_width_min": 150.0,
        "pair_width_max": 800.0,
        "pair_overlap": 0.45,
        "width_consistency": 60.0,
        "orig_section_perp": 950.0,
        "column_snap_perp": 300.0,
        "column_snap_endpoint": 1200.0,
        "beam_extend_perp": 1200.0,
        "beam_extend_max": 1500.0,
        "node_tol": 60.0,
        "min_slab_area_m2": 1.5,
    },
    "output_dir": "build",
}


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | Path) -> dict:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    merged = _merge(DEFAULTS, cfg)
    base = Path(path).resolve().parent
    out_dir = Path(merged["output_dir"])
    merged["_config_path"] = str(Path(path).resolve())
    merged["_output_dir"] = str(out_dir if out_dir.is_absolute() else base / out_dir)
    merged["_base_dir"] = str(base)
    Path(merged["_output_dir"]).mkdir(parents=True, exist_ok=True)
    return merged


def out_path(cfg: dict, name: str) -> Path:
    return Path(cfg["_output_dir"]) / name


def layer_matches(layer: str, keys: list[str]) -> bool:
    up = (layer or "").upper()
    return any(k.upper() in up for k in keys)


def dump_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
