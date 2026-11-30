# -*- coding: utf-8 -*-
"""Shared read-only SQLite repository for ETABS API documentation."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence


DEFAULT_ETABS_DB = Path(__file__).resolve().parent.parent / "references" / "etabs_api.db"


def configure_utf8_io() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


class EtabsApiCatalog:
    """Read-only SQLite wrapper over ETABS COM API modules, functions, and enums."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_ETABS_DB

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.is_file():
            raise FileNotFoundError(f"ETABS API database not found: {self.db_path}")
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def database_stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            return {
                "modules": int(conn.execute("SELECT COUNT(*) FROM modules").fetchone()[0]),
                "functions": int(conn.execute("SELECT COUNT(*) FROM functions").fetchone()[0]),
                "examples": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM functions WHERE COALESCE(TRIM(example), '') != ''"
                    ).fetchone()[0]
                ),
                "enums": int(
                    conn.execute("SELECT COUNT(DISTINCT enum_name) FROM enumerations").fetchone()[0]
                ),
            }

    def list_root_groups(self) -> List[str]:
        sql = """
            SELECT DISTINCT
                CASE
                    WHEN instr(path, '/') > 0 THEN substr(path, 1, instr(path, '/') - 1)
                    ELSE path
                END AS root_group
            FROM modules
            ORDER BY root_group
        """
        with self._connect() as conn:
            return [row["root_group"] for row in conn.execute(sql).fetchall()]

    def list_child_modules(self, parent_path: str) -> List[sqlite3.Row]:
        sql = """
            SELECT name, path, description
            FROM modules
            WHERE path LIKE ? AND path != ?
            ORDER BY path
        """
        with self._connect() as conn:
            return conn.execute(sql, (f"{parent_path}/%", parent_path)).fetchall()

    def list_module_functions(
        self, module_path: str, limit: Optional[int] = None
    ) -> List[sqlite3.Row]:
        sql = """
            SELECT f.name, f.purpose, f.syntax
            FROM functions f
            JOIN modules m ON m.id = f.module_id
            WHERE m.path = ?
            ORDER BY f.name
        """
        params: List[object] = [module_path]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._connect() as conn:
            return conn.execute(sql, params).fetchall()

    def fetch_function(self, module_path: str, func_name: str) -> Optional[sqlite3.Row]:
        sql = """
            SELECT m.path AS module_path, f.name, f.syntax, f.vb_signature,
                   f.purpose, f.parameters, f.remarks, f.example, f.see_also
            FROM functions f
            JOIN modules m ON m.id = f.module_id
            WHERE m.path = ? AND LOWER(f.name) = LOWER(?)
        """
        with self._connect() as conn:
            return conn.execute(sql, (module_path, func_name)).fetchone()

    def search_functions(self, keyword: str, limit: int = 10) -> List[sqlite3.Row]:
        pat = f"%{keyword}%"
        sql = """
            SELECT m.path AS module_path, f.name, f.syntax, f.vb_signature,
                   f.purpose, f.parameters, f.remarks, f.example, f.see_also
            FROM functions f
            JOIN modules m ON m.id = f.module_id
            WHERE f.name LIKE ? OR f.purpose LIKE ?
            ORDER BY m.path, f.name
            LIMIT ?
        """
        with self._connect() as conn:
            return conn.execute(sql, (pat, pat, limit)).fetchall()

    def fetch_enum_by_name(self, enum_name: str) -> Dict[str, Dict[str, str]]:
        sql = """
            SELECT member_name, member_value
            FROM enumerations
            WHERE enum_name = ?
            ORDER BY member_value, member_name
        """
        with self._connect() as conn:
            rows = conn.execute(sql, (enum_name,)).fetchall()
        if not rows:
            return {}
        return {enum_name: {r["member_name"]: str(r["member_value"]) for r in rows}}

    def fetch_enum_by_module(self, module_path: str) -> Dict[str, Dict[str, str]]:
        sql = """
            SELECT e.enum_name, e.member_name, e.member_value
            FROM enumerations e
            JOIN modules m ON m.id = e.module_id
            WHERE m.path = ?
            ORDER BY e.enum_name, e.member_value, e.member_name
        """
        grouped: Dict[str, Dict[str, str]] = {}
        with self._connect() as conn:
            for r in conn.execute(sql, (module_path,)).fetchall():
                grouped.setdefault(r["enum_name"], {})[r["member_name"]] = str(r["member_value"])
        return grouped

    def search_enum_member(self, member_name: str) -> Dict[str, Dict[str, str]]:
        sql = """
            SELECT e2.enum_name, e2.member_name, e2.member_value
            FROM enumerations e2
            WHERE e2.enum_name IN (
                SELECT DISTINCT enum_name FROM enumerations WHERE member_name = ?
            )
            ORDER BY e2.enum_name, e2.member_value, e2.member_name
        """
        grouped: Dict[str, Dict[str, str]] = {}
        with self._connect() as conn:
            for r in conn.execute(sql, (member_name,)).fetchall():
                grouped.setdefault(r["enum_name"], {})[r["member_name"]] = str(r["member_value"])
        return grouped
