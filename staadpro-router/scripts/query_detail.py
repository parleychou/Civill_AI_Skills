# -*- coding: utf-8 -*-
"""Inspect OpenSTAAD function signatures, arguments, and examples offline."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "references" / "openstaad_api.db"


class OpenStaadCatalog:
    """Read-only accessor for the bundled OpenSTAAD SQLite documentation store."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"OpenSTAAD API database missing: {self.db_path}")
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            modules_cnt = conn.execute("SELECT COUNT(*) FROM modules").fetchone()[0]
            funcs_cnt = conn.execute("SELECT COUNT(*) FROM functions").fetchone()[0]
        return {"modules": int(modules_cnt), "functions": int(funcs_cnt)}

    def lookup(self, func_name: str, module_name: Optional[str] = None) -> List[sqlite3.Row]:
        """Find function rows by exact case-insensitive name, or substring fallback."""
        query = (
            "SELECT m.name AS module_name, m.path AS module_path, "
            "f.name, f.category, f.syntax, f.purpose, f.parameters, f.returns, f.example "
            "FROM functions f JOIN modules m ON f.module_id = m.id "
            "WHERE LOWER(f.name) = LOWER(?)"
        )
        params: List[Any] = [func_name]
        if module_name:
            query += " AND LOWER(m.name) = LOWER(?)"
            params.append(module_name)
        query += " ORDER BY m.name, f.name"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            if rows:
                return rows

            fuzzy_sql = (
                "SELECT m.name AS module_name, m.path AS module_path, "
                "f.name, f.category, f.syntax, f.purpose, f.parameters, f.returns, f.example "
                "FROM functions f JOIN modules m ON f.module_id = m.id "
                "WHERE f.name LIKE ?"
            )
            fuzzy_params: List[Any] = [f"%{func_name}%"]
            if module_name:
                fuzzy_sql += " AND m.name LIKE ?"
                fuzzy_params.append(f"%{module_name}%")
            fuzzy_sql += " ORDER BY m.name, f.name LIMIT 10"
            return conn.execute(fuzzy_sql, fuzzy_params).fetchall()

    def search(self, terms: Sequence[str], limit: int = 30) -> List[sqlite3.Row]:
        """Search function names, purposes, and categories across all keywords."""
        clean_terms = [t.strip() for t in terms if t.strip()]
        if not clean_terms:
            return []
        clauses = []
        params: List[Any] = []
        for term in clean_terms:
            pat = f"%{term}%"
            clauses.append("(f.name LIKE ? OR f.purpose LIKE ? OR f.category LIKE ? OR m.name LIKE ?)")
            params.extend([pat, pat, pat, pat])
        sql = (
            "SELECT m.name AS module_name, f.name, f.category, f.purpose "
            "FROM functions f JOIN modules m ON f.module_id = m.id "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY m.name, f.name LIMIT ?"
        )
        params.append(limit)
        with self._connect() as conn:
            return conn.execute(sql, params).fetchall()


def render_function_block(row: sqlite3.Row) -> str:
    """Format a single OpenSTAAD function record for terminal inspection."""
    header = f"**{row['module_name']} / {row['name']}**"
    if row["category"]:
        header += f" [{row['category']}]"
    lines = [header]
    if row["purpose"]:
        lines.append(f"\nPurpose:\n{row['purpose'].strip()}")
    if row["syntax"]:
        lines.append(f"\nSignature:\n```vb\n{row['syntax'].strip()}\n```")
    if row["parameters"]:
        lines.append(f"\nArguments:\n{row['parameters'].strip()}")
    if row["returns"]:
        lines.append(f"\nReturns:\n{row['returns'].strip()}")
    if row["example"]:
        lines.append(f"\nPython Usage:\n```python\n{row['example'].strip()}\n```")
    return "\n".join(lines)


def build_self_check(catalog: OpenStaadCatalog) -> Dict[str, Any]:
    counts = catalog.stats()
    sample = catalog.lookup("AddBeam")
    return {
        "status": "ok",
        "self_check": True,
        "db_path": str(catalog.db_path),
        "modules": counts["modules"],
        "functions": counts["functions"],
        "sample_lookup": sample[0]["name"] if sample else None,
        "usage": [
            "python scripts/query_detail.py AddBeam",
            "python scripts/query_detail.py Geometry AddBeam",
            "python scripts/query_detail.py --search support",
        ],
    }


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def parse_cli(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect OpenSTAAD API function definitions and Python call examples."
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="Verify database availability and print JSON diagnostics.",
    )
    parser.add_argument(
        "--search",
        nargs="+",
        metavar="KEYWORD",
        help="Search across OpenSTAAD function names and descriptions.",
    )
    parser.add_argument(
        "target",
        nargs="*",
        help="Either <function> or <module> <function>.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_stdio()
    args = parse_cli(argv)
    catalog = OpenStaadCatalog()

    if args.self_check or (not args.search and not args.target):
        print(json.dumps(build_self_check(catalog), ensure_ascii=False))
        return 0

    if args.search:
        matches = catalog.search(args.search)
        if not matches:
            print(f"No functions matched: {' '.join(args.search)}")
            return 0
        print(f"Matched {len(matches)} OpenSTAAD functions for '{' '.join(args.search)}':\n")
        for row in matches:
            snippet = (row["purpose"] or "").strip().replace("\n", " ")
            if len(snippet) > 90:
                snippet = snippet[:87] + "..."
            cat_tag = f" [{row['category']}]" if row["category"] else ""
            print(f"- {row['module_name']}.{row['name']}{cat_tag}")
            if snippet:
                print(f"  {snippet}")
        return 0

    if len(args.target) == 1:
        mod_name, fn_name = None, args.target[0]
    else:
        mod_name, fn_name = args.target[0], args.target[1]

    rows = catalog.lookup(fn_name, mod_name)
    if not rows:
        scope = f"{mod_name}." if mod_name else ""
        print(f"No matching OpenSTAAD API entry for '{scope}{fn_name}'.")
        return 1

    print("\n\n---\n\n".join(render_function_block(row) for row in rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
