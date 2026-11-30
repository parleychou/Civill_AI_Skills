# -*- coding: utf-8 -*-
"""Release selection and database bootstrap utilities for Abaqus API tools."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Optional

import _api_docs as docs

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def connected_abaqus_version() -> Optional[str]:
    """Return 4-digit release year from active Abaqus bridge session, or None."""
    try:
        import abaqus  # type: ignore

        state = abaqus.connection_state(probe=True)
        if not state.get("bridge_ready"):
            return None
        match = re.search(r"\b(20\d{2})\b", str(state.get("abaqus_version") or ""))
        return match.group(1) if match else None
    except Exception:
        return None


def configure_version(version: Optional[str]) -> Path:
    """Resolve explicit or live Abaqus release SQLite database without guessing."""
    target = (version or "").strip() or connected_abaqus_version()
    if not target:
        bundled = ", ".join(
            p.stem.removeprefix("abaqus_api_")
            for p in sorted(docs._DB_DIR.glob("abaqus_api_*.db"))
        )
        raise SystemExit(
            "Abaqus release year is required (connect to live Abaqus or pass --version YEAR). "
            f"Bundled DB years: {bundled or 'none'}"
        )
    docs.set_abaqus_version(target)
    db_file = docs.get_abaqus_api_db_path()
    if not db_file.is_file():
        raise SystemExit(f"Bundled database missing for Abaqus {target}: {db_file}")
    return db_file
