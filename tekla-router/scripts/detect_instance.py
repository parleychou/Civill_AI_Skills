# -*- coding: utf-8 -*-
"""Locate active or installed Tekla Structures runtime bin folders on Windows."""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

try:
    import winreg
except ImportError:
    winreg = None  # type: ignore


CACHE_FILENAME = "tekla_env.json"
CORE_DLLS: Tuple[str, str] = ("Tekla.Structures.Model.dll", "Tekla.Structures.dll")
STANDARD_ROOTS: Tuple[Path, ...] = tuple(
    Path(p)
    for p in (
        r"C:\Program Files\Tekla Structures",
        r"C:\Program Files (x86)\Tekla Structures",
        r"C:\Tekla Structures",
        r"C:\Tekla",
        r"D:\Program Files\Tekla Structures",
        r"D:\Program Files (x86)\Tekla Structures",
        r"D:\Tekla Structures",
        r"D:\Tekla",
        r"E:\Tekla Structures",
        r"E:\Tekla",
    )
)


class DetectionError(RuntimeError):
    """Raised when Tekla Structures runtime discovery fails or is ambiguous."""


def cache_path() -> Path:
    return Path.cwd() / CACHE_FILENAME


def is_valid_bin(bin_dir: str | os.PathLike[str] | None) -> bool:
    if not bin_dir:
        return False
    root = Path(bin_dir)
    if not root.is_dir():
        return False
    dirs = (root, root / "Net48Runtime") if (root / "Net48Runtime").is_dir() else (root,)
    return all(any((folder / dll).is_file() for folder in dirs) for dll in CORE_DLLS)


def parse_api_year(text: object) -> Optional[int]:
    m = re.search(r"(?<!\d)(20\d{2})(?!\d)", str(text))
    return int(m.group(1)) if m else None


def infer_version(bin_dir: str | os.PathLike[str]) -> str:
    for seg in reversed(Path(bin_dir).parts):
        m = re.search(r"(?<!\d)(20\d{2})(?:\.\d+)?(?!\d)", seg)
        if m:
            return m.group(0)
    return "unknown"


class TeklaDiscovery:
    """Resolves the active Tekla bin directory: running process > cache > registry/disk."""

    @staticmethod
    def _exec_process_query(cmd: List[str]) -> List[Path]:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError):
            return []
        found: List[Path] = []
        for line in proc.stdout.splitlines():
            clean = line.strip().strip('"')
            if clean.lower().endswith("teklastructures.exe"):
                found.append(Path(clean))
        return found

    @classmethod
    def running_bin_dirs(cls) -> List[Path]:
        exes = cls._exec_process_query(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-Process -Name TeklaStructures -ErrorAction SilentlyContinue "
                "| Select-Object -ExpandProperty Path -Unique",
            ]
        )
        if not exes:
            exes = cls._exec_process_query(
                ["wmic", "process", "where", "name='TeklaStructures.exe'", "get", "ExecutablePath"]
            )
        dedup: Dict[str, Path] = {}
        for exe in exes:
            parent = exe.parent
            if is_valid_bin(parent):
                dedup[os.path.normcase(os.path.normpath(str(parent)))] = parent
        return list(dedup.values())

    @classmethod
    def pick_newest(cls, paths: Iterable[Path]) -> Optional[Path]:
        dedup: Dict[str, Path] = {}
        for p in paths:
            if is_valid_bin(p):
                dedup[os.path.normcase(os.path.normpath(str(p)))] = p
        if not dedup:
            return None
        return sorted(
            dedup.values(),
            key=lambda p: tuple(int(n) for n in re.findall(r"\d+", infer_version(p))) or (0,),
            reverse=True,
        )[0]

    @classmethod
    def scan_registry(cls) -> Optional[Path]:
        if winreg is None:
            return None
        candidates: List[Path] = []
        hives = (
            r"SOFTWARE\Tekla\Structures",
            r"SOFTWARE\WOW6432Node\Tekla\Structures",
        )
        for reg_path in hives:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as root:
                    cls._read_key_paths(root, candidates)
                    idx = 0
                    while True:
                        try:
                            sub_name = winreg.EnumKey(root, idx)
                            idx += 1
                        except OSError:
                            break
                        try:
                            with winreg.OpenKey(root, sub_name) as sub:
                                cls._read_key_paths(sub, candidates)
                        except OSError:
                            continue
            except OSError:
                continue
        return cls.pick_newest(candidates)

    @staticmethod
    def _read_key_paths(key, out: List[Path]) -> None:
        for val_name in ("Bin", "InstallDir", "InstallPath", "Path", ""):
            try:
                val, _ = winreg.QueryValueEx(key, val_name)
            except OSError:
                continue
            if isinstance(val, str) and val.strip():
                p = Path(val.strip().strip('"'))
                out.extend((p, p / "bin", p / "nt", p / "bin" / "x64"))

    @classmethod
    def scan_standard_roots(cls) -> Optional[Path]:
        candidates: List[Path] = []
        for root in STANDARD_ROOTS:
            if not root.is_dir():
                continue
            for subdir in root.iterdir():
                if subdir.is_dir():
                    candidates.extend((subdir / "bin", subdir / "nt", subdir / "bin" / "x64"))
        return cls.pick_newest(candidates)


def load_cache() -> Optional[dict]:
    cpath = cache_path()
    try:
        payload = json.loads(cpath.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return payload if is_valid_bin(payload.get("tekla_bin")) else None


def save_cache(data: dict) -> None:
    cpath = cache_path()
    cpath.parent.mkdir(parents=True, exist_ok=True)
    tmp = cpath.with_suffix(cpath.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, cpath)


def build_descriptor(bin_dir: Path, version: Optional[str] = None) -> dict:
    ver = version or infer_version(bin_dir)
    info: Dict[str, object] = {
        "tekla_bin": str(bin_dir.resolve()),
        "version": ver,
        "detected_at": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    yr = parse_api_year(ver)
    if yr is not None:
        info["api_year"] = yr
    return info


def detect(*, force: bool = False, manual_path: Optional[str] = None, interactive: bool = False) -> dict:
    if manual_path:
        p = Path(manual_path)
        if not is_valid_bin(p):
            raise DetectionError(f"Invalid Tekla bin directory: {p}")
        return build_descriptor(p)

    running = TeklaDiscovery.running_bin_dirs()
    if len(running) > 1:
        listed = "\n".join(f"- {p}" for p in running)
        raise DetectionError(f"Multiple Tekla processes detected; close extras and retry:\n{listed}")
    if running:
        return build_descriptor(running[0])

    if not force:
        cached = load_cache()
        if cached is not None:
            return cached

    located = TeklaDiscovery.scan_registry() or TeklaDiscovery.scan_standard_roots()
    if located is None and interactive and sys.stdin.isatty():
        entered = input("Tekla bin directory: ").strip().strip('"')
        if entered:
            located = Path(entered)
            if not is_valid_bin(located):
                raise DetectionError(f"Invalid Tekla bin directory: {located}")
    if located is None:
        raise DetectionError(
            "Tekla Structures process or installation not found; launch Tekla or pass --path BIN_DIR."
        )
    return build_descriptor(located)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Discover local Tekla Structures installation.")
    parser.add_argument("--self-check", action="store_true", help="Emit JSON contract and exit.")
    parser.add_argument("--force", action="store_true", help="Bypass cached tekla_env.json.")
    parser.add_argument("--path", help="Explicit Tekla bin path override.")
    parser.add_argument("--interactive", action="store_true", help="Prompt on TTY if discovery fails.")
    parser.add_argument("--json", action="store_true", help="Emit JSON result only.")
    args = parser.parse_args(argv)

    if args.self_check:
        print(
            json.dumps(
                {
                    "status": "ok",
                    "self_check": True,
                    "cache_file": CACHE_FILENAME,
                    "required_dlls": list(CORE_DLLS),
                },
                indent=2,
            )
        )
        return 0

    try:
        res = detect(force=args.force, manual_path=args.path, interactive=args.interactive)
        save_cache(res)
    except DetectionError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print(f"TEKLA_BIN   = {res['tekla_bin']}")
        print(f"VERSION     = {res['version']}")
        print(f"API_YEAR    = {res.get('api_year', 'unknown')}")
        print(f"CACHE_FILE  = {cache_path()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
