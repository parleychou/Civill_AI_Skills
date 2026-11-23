# -*- coding: utf-8 -*-
"""Tekla pythonnet runtime used for Tekla Structures Open API."""

from __future__ import annotations

import importlib.util
import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
DB_PATH = SKILL_DIR / "references" / "tekla_api.db"

_DETECT_SPEC = importlib.util.spec_from_file_location(
    "_tekla_detect_instance", SCRIPT_DIR / "detect_instance.py"
)
if _DETECT_SPEC is None or _DETECT_SPEC.loader is None:  # pragma: no cover
    raise RuntimeError("Could not load Tekla instance detection module")
_detect_module = importlib.util.module_from_spec(_DETECT_SPEC)
sys.modules.setdefault(_DETECT_SPEC.name, _detect_module)
_DETECT_SPEC.loader.exec_module(_detect_module)


ASSEMBLIES = (
    "Tekla.Structures.dll",
    "Tekla.Structures.Datatype.dll",
    "Tekla.Structures.Geometry3d.Compatibility.dll",
    "Tekla.Structures.Model.dll",
    "Tekla.Structures.Catalogs.dll",
    "Tekla.Structures.Plugins.dll",
    "Tekla.Structures.Dialog.dll",
    "Tekla.Structures.Analysis.dll",
    "Tekla.Structures.Drawing.dll",
)

_LOADED_BIN: str | None = None
_DLL_DIRECTORY_HANDLES: list[object] = []
_DLL_DIRECTORY_PATHS: set[str] = set()
_LOADED_ASSEMBLIES: dict[str, str] = {}


@dataclass(frozen=True)
class TeklaSession:
    model: object
    tekla_bin: str
    program_version: str
    api_year: int
    loaded_assemblies: tuple[str, ...]


def _normal(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def detect_tekla(*, force: bool = False, bin_path: str | None = None) -> dict:
    return _detect_module.detect(force=force, manual_path=bin_path)


def _connect_db() -> sqlite3.Connection:
    resolved = DB_PATH.resolve()
    try:
        return sqlite3.connect(resolved.as_uri() + "?mode=ro", uri=True)
    except Exception:
        return sqlite3.connect(str(resolved))


def supported_years() -> tuple[int, ...]:
    conn = _connect_db()
    try:
        return tuple(int(row[0]) for row in conn.execute("SELECT year FROM versions ORDER BY year"))
    finally:
        conn.close()


def _assembly_dirs(bin_dir: str) -> tuple[Path, ...]:
    root = Path(bin_dir)
    runtime = root / "Net48Runtime"
    return (root, runtime) if runtime.is_dir() else (root,)


def _configure_search_paths(bin_dir: str) -> tuple[Path, ...]:
    directories = _assembly_dirs(bin_dir)
    for directory in reversed(directories):
        value = str(directory)
        if value not in sys.path:
            sys.path.insert(0, value)
    if hasattr(os, "add_dll_directory"):
        for directory in directories:
            normalized = _normal(directory)
            if normalized not in _DLL_DIRECTORY_PATHS:
                _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(str(directory)))
                _DLL_DIRECTORY_PATHS.add(normalized)
    return directories


def load_assemblies(bin_dir: str) -> dict[str, str]:
    """Load the annual Tekla assemblies once in the current worker process."""
    global _LOADED_BIN
    normalized = _normal(bin_dir)
    if _LOADED_BIN is not None and _normal(_LOADED_BIN) != normalized:
        raise RuntimeError(
            "This worker already loaded a different Tekla CLR version; .NET assemblies cannot be unloaded in-process. "
            "Leave only the target Tekla release running and retry in a fresh task."
        )
    directories = _configure_search_paths(bin_dir)

    try:
        from pythonnet import load

        try:
            load("netfx")
        except RuntimeError as exc:
            if "already" not in str(exc).lower() and "initialized" not in str(exc).lower():
                raise
        import clr
    except Exception as exc:
        raise RuntimeError(f"Could not initialize pythonnet/.NET Framework: {exc}") from exc

    for name in ASSEMBLIES:
        if name in _LOADED_ASSEMBLIES:
            continue
        path = next((folder / name for folder in directories if (folder / name).is_file()), None)
        if path is None:
            if name in ("Tekla.Structures.dll", "Tekla.Structures.Model.dll"):
                raise RuntimeError(f"Tekla installation is missing required assembly: {name}")
            continue
        try:
            clr.AddReference(str(path))
        except Exception as exc:
            raise RuntimeError(f"Failed to load Tekla assembly {path}: {exc}") from exc
        _LOADED_ASSEMBLIES[name] = str(path)

    _LOADED_BIN = str(Path(bin_dir).resolve())
    return dict(_LOADED_ASSEMBLIES)


def _program_year(version: str) -> int:
    match = re.search(r"(?<!\d)(20\d{2})(?!\d)", version)
    if not match:
        raise RuntimeError(f"Could not parse release year from Tekla version string: {version!r}")
    return int(match.group(1))


def connect_tekla(*, force_detect: bool = False, bin_path: str | None = None) -> TeklaSession:
    """Connect to the already-running Tekla instance in the current worker."""
    environment = detect_tekla(force=force_detect, bin_path=bin_path)
    assemblies = load_assemblies(environment["tekla_bin"])

    try:
        from Tekla.Structures import TeklaStructuresInfo
        from Tekla.Structures.Model import Model
    except Exception as exc:
        raise RuntimeError(f"Failed to import Tekla namespaces: {exc}") from exc

    model = Model()
    if not model.GetConnectionStatus():
        raise RuntimeError("Could not connect to Tekla: ensure Tekla Structures is running with an open model.")

    program_version = str(TeklaStructuresInfo.GetCurrentProgramVersion())
    api_year = _program_year(program_version)
    years = supported_years()
    if api_year not in years:
        available = ", ".join(map(str, years))
        raise RuntimeError(f"API database does not support Tekla {api_year}; available versions: {available}")

    detected_year = environment.get("api_year")
    if detected_year is not None and int(detected_year) != api_year:
        raise RuntimeError(
            f"Assembly path year ({detected_year}) does not match connected instance ({program_version}); "
            "close other Tekla releases and retry in a new task."
        )

    environment["version"] = program_version
    environment["api_year"] = api_year
    _detect_module.save_cache(environment)
    return TeklaSession(
        model=model,
        tekla_bin=environment["tekla_bin"],
        program_version=program_version,
        api_year=api_year,
        loaded_assemblies=tuple(assemblies),
    )


if __name__ == "__main__":
    import json

    print(
        json.dumps(
            {
                "status": "ok",
                "self_check": True,
                "module": "tekla_runtime",
                "supported_years": list(supported_years()),
                "db_exists": DB_PATH.is_file(),
            },
            indent=2,
        )
    )
