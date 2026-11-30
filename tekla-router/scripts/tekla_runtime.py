# -*- coding: utf-8 -*-
"""Manage pythonnet/CLR initialization and live Tekla Structures Open API sessions."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple


SCRIPT_ROOT = Path(__file__).resolve().parent
DB_PATH = SCRIPT_ROOT.parent / "references" / "tekla_api.db"

_REQUIRED_ASSEMBLIES: Tuple[str, ...] = (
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


def _load_detector():
    spec = importlib.util.spec_from_file_location("_tekla_detector", SCRIPT_ROOT / "detect_instance.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to locate detect_instance.py alongside tekla_runtime.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, mod)
    spec.loader.exec_module(mod)
    return mod


_detector = _load_detector()


@dataclass(frozen=True)
class TeklaSession:
    model: object
    tekla_bin: str
    program_version: str
    api_year: int
    loaded_assemblies: Tuple[str, ...]


def supported_years() -> Tuple[int, ...]:
    uri = DB_PATH.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        return tuple(int(r[0]) for r in conn.execute("SELECT year FROM versions ORDER BY year"))


class TeklaClrLoader:
    """Loads annual Tekla .NET assemblies cleanly once per worker process."""

    def __init__(self) -> None:
        self._active_bin: Optional[str] = None
        self._dll_cookies: list[object] = []
        self._registered_dirs: set[str] = set()
        self._loaded: Dict[str, str] = {}

    @staticmethod
    def _norm(path: str | os.PathLike[str]) -> str:
        return os.path.normcase(os.path.normpath(str(path)))

    def load(self, bin_dir: str) -> Dict[str, str]:
        norm_bin = self._norm(bin_dir)
        if self._active_bin is not None and self._norm(self._active_bin) != norm_bin:
            raise RuntimeError(
                "A different Tekla CLR version is already loaded in this process; start a fresh worker."
            )

        root = Path(bin_dir)
        search_dirs = (root, root / "Net48Runtime") if (root / "Net48Runtime").is_dir() else (root,)
        for folder in reversed(search_dirs):
            folder_str = str(folder)
            if folder_str not in sys.path:
                sys.path.insert(0, folder_str)
        if hasattr(os, "add_dll_directory"):
            for folder in search_dirs:
                key = self._norm(folder)
                if key not in self._registered_dirs:
                    self._dll_cookies.append(os.add_dll_directory(str(folder)))
                    self._registered_dirs.add(key)

        from pythonnet import load as load_pythonnet

        try:
            load_pythonnet("netfx")
        except RuntimeError as exc:
            if "already" not in str(exc).lower() and "initialized" not in str(exc).lower():
                raise
        import clr  # type: ignore

        for dll_name in _REQUIRED_ASSEMBLIES:
            if dll_name in self._loaded:
                continue
            found = next((d / dll_name for d in search_dirs if (d / dll_name).is_file()), None)
            if found is None:
                if dll_name in ("Tekla.Structures.dll", "Tekla.Structures.Model.dll"):
                    raise RuntimeError(f"Missing core assembly in Tekla bin folder: {dll_name}")
                continue
            clr.AddReference(str(found))
            self._loaded[dll_name] = str(found)

        self._active_bin = str(root.resolve())
        return dict(self._loaded)


_CLR_LOADER = TeklaClrLoader()


def detect_tekla(*, force: bool = False, bin_path: Optional[str] = None) -> dict:
    return _detector.detect(force=force, manual_path=bin_path)


def load_assemblies(bin_dir: str) -> Dict[str, str]:
    return _CLR_LOADER.load(bin_dir)


def connect_tekla(*, force_detect: bool = False, bin_path: Optional[str] = None) -> TeklaSession:
    env = detect_tekla(force=force_detect, bin_path=bin_path)
    loaded = load_assemblies(env["tekla_bin"])

    from Tekla.Structures import TeklaStructuresInfo  # type: ignore
    from Tekla.Structures.Model import Model  # type: ignore

    model = Model()
    if not model.GetConnectionStatus():
        raise RuntimeError("Tekla Structures is not reachable or no model is currently open.")

    prog_ver = str(TeklaStructuresInfo.GetCurrentProgramVersion())
    year_match = re.search(r"(?<!\d)(20\d{2})(?!\d)", prog_ver)
    if not year_match:
        raise RuntimeError(f"Unrecognized Tekla program version: {prog_ver!r}")
    year = int(year_match.group(1))

    years = supported_years()
    if year not in years:
        raise RuntimeError(f"Database supports {years}; connected Tekla is {year}")

    if env.get("api_year") is not None and int(env["api_year"]) != year:
        raise RuntimeError(
            f"Detected bin year {env['api_year']} differs from running process {prog_ver}."
        )

    env["version"] = prog_ver
    env["api_year"] = year
    _detector.save_cache(env)
    return TeklaSession(
        model=model,
        tekla_bin=env["tekla_bin"],
        program_version=prog_ver,
        api_year=year,
        loaded_assemblies=tuple(loaded),
    )


if __name__ == "__main__":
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
