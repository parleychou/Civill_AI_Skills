from __future__ import annotations

import io
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any, Iterable

CONFIG_ENV_VAR = "PINGFA_CONFIG_PATH"
DEFAULT_CONFIG_NAME = "pingfa_config.json"


DEFAULT_CONFIG: dict[str, Any] = {
    "project_name": "",
    "work_dir": ".",
    "output_dir": ".",
    "main_dwg": "",
    "main_dwg_match": "",
    "beam_calc_dwg": "",
    "slab_calc_dwg": "",
    "ydb_path": "",
    "ydb_floor_no": 1,
    "ydb_stdflr_id": None,
    "manual_overrides_path": "",
    "manual_overrides": {
        "segment_assignments": {},
        "beam_rebar": {},
        "beam_section": {},
    },
    "blocks": {
        "axis": [],
        "column": [],
        "beam": [],
        "beam_text": [],
        "slab": [],
    },
    "layers": {
        "axis": ["AXIS", "DOTE", "GRID", "轴线", "轴网"],
        "axis_exclude": ["TEXT", "DIM", "NUM", "CIRC", "SYMBOL", "AUTO"],
        "column": ["COLS", "COLUMN", "S-COL", "柱", "KZ"],
        "column_exclude": ["TEXT", "DIM", "HATCH", "FILL", "AUTO"],
        "column_text": ["COLS-TEXT", "COL-TEXT", "S-COL-TEXT", "柱标注", "柱编号"],
        "beam_line": ["S-BEAM", "BEAM-I", "BEAM-LINE", "BEAM", "梁线", "框架梁", "次梁"],
        "beam_line_exclude": ["TEXT", "DIM", "REBAR", "RBAR", "LABEL", "AUTO", "AXIS"],
        "beam_text": ["S-BEAM-TEXT", "BEAM-TEXT", "BEAM_TEXT", "梁标注", "梁集中标注", "梁原位标注"],
        "beam_leader": ["S-BEAM-TEXT", "BEAM-TEXT", "LEADER", "DIM", "引线", "梁标注"],
        "slab_text": ["S-SLAB-TEXT", "SLAB-TEXT", "SLAB_TEXT", "板标注", "板编号"],
        "slab_rbar": ["S-SLAB-RBAR", "S-SLAB-REBAR", "SLAB-RBAR", "SLAB-REBAR", "板配筋", "板支座筋"],
        "calc_column": ["砼柱", "柱", "COLUMN"],
        "calc_beam_line": ["砼梁", "SPRE_SPECBE_TF", "梁"],
        "calc_beam_text": ["dsptext_beam", "BEAM_TEXT"],
        "calc_slab_bottom_text": ["12"],
        "calc_slab_top_text": ["13"],
    },
    "tolerances": {
        "axis_cluster_tol": 120.0,
        "column_min_size": 180.0,
        "column_max_size": 3000.0,
        "beam_width_min": 120.0,
        "beam_width_max": 1200.0,
        "beam_overlap_ratio": 0.70,
        "beam_section_tol_mm": 20.0,
        "beam_area_abs_tol": 0.4,
        "beam_area_rel_tol": 0.03,
        "beam_stirrup_abs_tol": 0.03,
        "beam_stirrup_rel_tol": 0.05,
        "slab_area_abs_tol": 5.0,
        "slab_area_rel_tol": 0.03,
        "slab_length_abs_tol": 100.0,
        "slab_length_rel_tol": 0.05,
        "insitu_perp_base": 900.0,
        "insitu_perp_max": 2200.0,
        "insitu_width_tol": 60.0,
        "insitu_angle_tol": 20.0,
        "anchor_search_radius": 1800.0,
        "anchor_back_tolerance": 900.0,
        "anchor_perp_tol": 460.0,
        "beam_leftover_overlap": 0.45,
    },
    "options": {
        "allow_single_line_jzl": True,
        "slab_support_adds_bottom_when_top_absent": False,
        "default_slab_thickness_mm": None,
        "default_slab_bottom_rebar": None,
        "default_slab_top_rebar": None,
        "max_block_depth": 6,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def strip_layer_prefix(layer: str) -> str:
    """Normalize XREF / bind prefixes like 'FLOOR-PLAN$0$S-BEAM-I' or 'XREF|S-BEAM-I' -> 'S-BEAM-I'."""
    text = str(layer or "").strip()
    if "$0$" in text:
        text = text.rsplit("$0$", 1)[-1]
    if "|" in text:
        text = text.rsplit("|", 1)[-1]
    return text.strip()


def layer_matches(
    layer: str,
    include_patterns: Iterable[str],
    exclude_patterns: Iterable[str] = (),
) -> bool:
    """Match a CAD layer name against include/exclude tokens, handling direct, $0$, and XREF| forms."""
    raw_u = str(layer or "").strip().upper()
    norm_u = strip_layer_prefix(layer).upper()
    if not norm_u:
        return False
    for ex in exclude_patterns or ():
        ex_u = str(ex).strip().upper()
        if not ex_u:
            continue
        if ex_u in norm_u:
            return False
    for inc in include_patterns or ():
        inc_u = str(inc).strip().upper()
        if not inc_u:
            continue
        if inc_u == norm_u or inc_u == raw_u or inc_u in norm_u or inc_u in raw_u:
            return True
    return False


def resolve_config_path(explicit: str | Path | None = None) -> Path | None:
    if explicit:
        p = Path(explicit)
        if p.exists():
            return p.resolve()
        raise FileNotFoundError(f"Config file not found: {p}")
    env_val = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if env_val:
        p = Path(env_val)
        if p.exists():
            return p.resolve()
        raise FileNotFoundError(f"{CONFIG_ENV_VAR} points to missing file: {p}")
    cwd_cfg = Path.cwd() / DEFAULT_CONFIG_NAME
    if cwd_cfg.exists():
        return cwd_cfg.resolve()
    return None


def load_config(explicit: str | Path | None = None) -> dict[str, Any]:
    cfg_path = resolve_config_path(explicit)
    if cfg_path is not None:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg = _deep_merge(DEFAULT_CONFIG, raw)
        base_dir = cfg_path.parent
    else:
        cfg = _deep_merge(DEFAULT_CONFIG, {})
        base_dir = Path.cwd()

    def _resolve_dir(val: str) -> Path:
        p = Path(val)
        return p.resolve() if p.is_absolute() else (base_dir / p).resolve()

    def _resolve_optional_file(val: str) -> str:
        if not val:
            return ""
        p = Path(val)
        return str(p.resolve() if p.is_absolute() else (work_dir / p).resolve())

    work_dir = _resolve_dir(str(cfg.get("work_dir") or "."))
    output_dir = _resolve_dir(str(cfg.get("output_dir") or str(work_dir)))
    output_dir.mkdir(parents=True, exist_ok=True)

    cfg["_config_path"] = str(cfg_path) if cfg_path else ""
    cfg["_work_dir"] = str(work_dir)
    cfg["_output_dir"] = str(output_dir)

    if cfg.get("ydb_path"):
        cfg["ydb_path"] = _resolve_optional_file(str(cfg["ydb_path"]))
    if cfg.get("manual_overrides_path"):
        ov_path = Path(_resolve_optional_file(str(cfg["manual_overrides_path"])))
        if ov_path.exists():
            ov_data = json.loads(ov_path.read_text(encoding="utf-8"))
            cfg["manual_overrides"] = _deep_merge(cfg["manual_overrides"], ov_data)

    return cfg


_STDOUT_WRAPPER = None


def ensure_utf8_stdout() -> None:
    """Wrap stdout as UTF-8 exactly once, keeping a strong reference.

    Several engine scripts used to wrap `sys.stdout` at import time. When one script
    imported another, the second wrapper replaced the first, the first was garbage
    collected, and its finalizer closed the *shared* underlying buffer -- every later
    `print` then raised `ValueError: I/O operation on closed file`. Wrapping once behind
    a module-level reference removes that failure mode.
    """
    global _STDOUT_WRAPPER
    if _STDOUT_WRAPPER is not None:
        return
    if hasattr(sys.stdout, "buffer"):
        _STDOUT_WRAPPER = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stdout = _STDOUT_WRAPPER


def out_path(cfg: dict[str, Any], filename: str) -> Path:
    return Path(cfg["_output_dir"]) / filename


def work_path(cfg: dict[str, Any], filename: str) -> Path:
    return Path(cfg["_work_dir"]) / filename


def main_dwg_key(cfg: dict[str, Any]) -> str:
    key = str(cfg.get("main_dwg_match") or "").strip()
    if key:
        return key
    main_dwg = str(cfg.get("main_dwg") or "").strip()
    if main_dwg:
        return Path(main_dwg).stem
    return ""


def get_manual_overrides(cfg: dict[str, Any], section: str) -> dict[str, Any]:
    ov = cfg.get("manual_overrides") or {}
    val = ov.get(section)
    return dict(val) if isinstance(val, dict) else {}


# ---- AutoCAD COM helpers (shared across all recognition & checking scripts) ----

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
    """Connect to any running AutoCAD version via pyautocad with multi-version ProgID fallback."""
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


def com_retry(fn, attempts: int = 6, delay: float = 0.5):
    last_err = None
    for idx in range(attempts):
        try:
            return fn()
        except Exception as exc:
            last_err = exc
            time.sleep(delay * (idx + 1))
    raise last_err


def find_open_document(app, name_or_key: str):
    """Find an open AutoCAD document by exact filename, stem, or substring match (case-insensitive)."""
    if not name_or_key:
        return None
    target = Path(name_or_key).name.lower()
    stem = Path(name_or_key).stem.lower()
    raw = str(name_or_key).strip().lower()
    docs = com_retry(lambda: list(app.Documents))
    for doc in docs:
        try:
            dname = str(doc.Name).lower()
            dfull = str(getattr(doc, "FullName", "")).lower()
        except Exception:
            continue
        if dname == target or dfull == raw:
            return doc
    for doc in docs:
        try:
            dname = str(doc.Name).lower()
        except Exception:
            continue
        if raw in dname or (stem and stem in dname):
            return doc
    return None


def activate_main_doc(acad, cfg: dict[str, Any]):
    """Activate and return the configured main structural plan DWG, or fall back to ActiveDocument."""
    key = str(cfg.get("main_dwg") or cfg.get("main_dwg_match") or "").strip()
    if key:
        doc = find_open_document(acad.app, key)
        if doc is not None:
            try:
                doc.Activate()
                time.sleep(0.2)
            except Exception:
                pass
            return doc
    return acad.doc


def ensure_layer(doc, name: str, color: int | None = None):
    def _do():
        for layer in doc.Layers:
            try:
                if layer.Name == name:
                    if color is not None:
                        try:
                            layer.Color = color
                        except Exception:
                            pass
                    return layer
            except Exception:
                continue
        layer = doc.Layers.Add(name)
        if color is not None:
            try:
                layer.Color = color
            except Exception:
                pass
        return layer

    return com_retry(_do)


def clear_layer(doc, layer_name: str) -> int:
    def _do():
        doomed = []
        for obj in doc.ModelSpace:
            try:
                if getattr(obj, "Layer", "") == layer_name:
                    doomed.append(obj)
            except Exception:
                continue
        deleted = 0
        for obj in doomed:
            try:
                obj.Delete()
                deleted += 1
            except Exception:
                continue
        return deleted

    return com_retry(_do)


# ---- 2D Affine Transform helpers for nested AutoCAD BlockReferences ----

def affine_identity() -> tuple[float, float, float, float, float, float]:
    return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def affine_translate(x: float, y: float) -> tuple[float, float, float, float, float, float]:
    return (1.0, 0.0, 0.0, 1.0, x, y)


def affine_scale(sx: float, sy: float) -> tuple[float, float, float, float, float, float]:
    return (sx, 0.0, 0.0, sy, 0.0, 0.0)


def affine_rotate(angle_rad: float) -> tuple[float, float, float, float, float, float]:
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    return (c, s, -s, c, 0.0, 0.0)


def affine_compose(
    a: tuple[float, float, float, float, float, float],
    b: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a11, a21, a12, a22, ax, ay = a
    b11, b21, b12, b22, bx, by = b
    return (
        a11 * b11 + a12 * b21,
        a21 * b11 + a22 * b21,
        a11 * b12 + a12 * b22,
        a21 * b12 + a22 * b22,
        a11 * bx + a12 * by + ax,
        a21 * bx + a22 * by + ay,
    )


def affine_apply(
    tf: tuple[float, float, float, float, float, float],
    pt: tuple[float, float],
) -> tuple[float, float]:
    a11, a21, a12, a22, ax, ay = tf
    x, y = pt
    return (a11 * x + a12 * y + ax, a21 * x + a22 * y + ay)


def affine_rotation_rad(tf: tuple[float, float, float, float, float, float]) -> float:
    a11, a21, _a12, _a22, _ax, _ay = tf
    return math.atan2(a21, a11)


def effective_layer(obj, inherited_layer: str | None) -> str:
    try:
        layer = getattr(obj, "Layer", "") or ""
    except Exception:
        layer = ""
    if layer == "0" and inherited_layer:
        return inherited_layer
    return layer


def iter_space_entities(
    doc,
    space=None,
    *,
    allowed_blocks: Iterable[str] | None = None,
    max_depth: int = 6,
    _transform: tuple[float, float, float, float, float, float] | None = None,
    _inherited_layer: str | None = None,
    _depth: int = 0,
    _block_stack: tuple[str, ...] = (),
):
    """Recursively yield (obj, effective_layer, transform, block_stack) across ModelSpace and nested blocks.

    If allowed_blocks is non-empty, ModelSpace entities are skipped unless we are inside a matching block
    (by exact or case-insensitive substring match), while still transforming coordinates to WCS!
    When allowed_blocks is empty (the multi-project default), all ModelSpace and nested block entities are yielded.
    """
    if space is None:
        space = doc.ModelSpace
    if _transform is None:
        _transform = affine_identity()
    if _depth > max_depth:
        return
    allowed = [str(b).strip().lower() for b in (allowed_blocks or []) if str(b).strip()]

    def _block_allowed(stack: tuple[str, ...]) -> bool:
        if not allowed:
            return True
        return any(any(tok == bn.lower() or tok in bn.lower() for tok in allowed) for bn in stack)

    for obj in space:
        try:
            obj_name = getattr(obj, "ObjectName", "")
        except Exception:
            continue
        layer = effective_layer(obj, _inherited_layer)
        if obj_name == "AcDbBlockReference":
            try:
                ins = getattr(obj, "InsertionPoint")
                sx = float(getattr(obj, "XScaleFactor", 1.0) or 1.0)
                sy = float(getattr(obj, "YScaleFactor", 1.0) or 1.0)
                rot = float(getattr(obj, "Rotation", 0.0) or 0.0)
                bname = str(getattr(obj, "EffectiveName", None) or getattr(obj, "Name", ""))
                if not bname or bname in _block_stack:
                    continue
                block = doc.Blocks.Item(bname)
            except Exception:
                continue
            local = affine_compose(
                affine_translate(float(ins[0]), float(ins[1])),
                affine_compose(affine_rotate(rot), affine_scale(sx, sy)),
            )
            child_tf = affine_compose(_transform, local)
            yield from iter_space_entities(
                doc,
                block,
                allowed_blocks=allowed_blocks,
                max_depth=max_depth,
                _transform=child_tf,
                _inherited_layer=layer,
                _depth=_depth + 1,
                _block_stack=_block_stack + (bname,),
            )
            continue

        if _block_allowed(_block_stack):
            yield obj, layer, _transform, _block_stack


def entity_polyline_points(obj) -> list[tuple[float, float]]:
    coords = list(obj.Coordinates)
    obj_name = getattr(obj, "ObjectName", "")
    step = 3 if obj_name in {"AcDb2dPolyline", "AcDb3dPolyline"} and len(coords) % 3 == 0 else 2
    if len(coords) % step != 0:
        step = 2
    pts = []
    for i in range(0, len(coords) - 1, step):
        pts.append((float(coords[i]), float(coords[i + 1])))
    return pts


def entity_text_string(obj) -> str:
    for attr in ("TextString", "Contents", "textstring", "contents"):
        try:
            val = getattr(obj, attr)
            if val:
                return str(val)
        except Exception:
            continue
    return ""


def entity_text_point(obj) -> tuple[float, float] | None:
    for attr in ("InsertionPoint", "TextAlignmentPoint"):
        try:
            pt = getattr(obj, attr)
            if pt:
                return (float(pt[0]), float(pt[1]))
        except Exception:
            continue
    return None
