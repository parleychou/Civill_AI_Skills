"""Enumerate all OpenSTAAD API modules and their function counts."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

API_DB = Path(__file__).resolve().parents[1] / "references" / "openstaad_api.db"


class OpenStaadCatalog:
    """Read-only accessor for the bundled OpenSTAAD SQLite API catalog."""

    def __init__(self, db_path: Path = API_DB):
        self.db_path = db_path

    def list_modules(self) -> list[tuple[str, str, str, int]]:
        with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
            return conn.execute(
                """
                SELECT m.name, m.path, COALESCE(m.description, ''), COUNT(f.id)
                FROM modules m
                LEFT JOIN functions f ON f.module_id = m.id
                GROUP BY m.id
                ORDER BY m.name
                """
            ).fetchall()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", action="store_true", help="Emit JSON health status and exit")
    args = parser.parse_args()
    if args.self_check:
        print(json.dumps({"status": "ok", "self_check": True, "db_exists": API_DB.is_file()}, indent=2))
        return 0

    rows = OpenStaadCatalog().list_modules()
    for name, slug, desc, fn_count in rows:
        summary = (desc[:1000] + "...") if len(desc) > 1000 else desc
        print(f"- {name}  [{slug}]  ({fn_count} functions)")
        if summary:
            print(f"  {summary}")
    print(f"\nTotal: {len(rows)} modules. Pass either full name or short slug to query_functions.py.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
