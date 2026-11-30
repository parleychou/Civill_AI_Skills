"""Query functions registered under a specified OpenSTAAD module."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

API_DB = Path(__file__).resolve().parents[1] / "references" / "openstaad_api.db"


def fetch_module_functions(module_key: str, limit: int | None = None) -> list[tuple[str, str, str]]:
    with sqlite3.connect(f"file:{API_DB}?mode=ro", uri=True) as conn:
        sql = """
            SELECT f.name, COALESCE(f.category, 'General'), COALESCE(f.purpose, '')
            FROM functions f
            JOIN modules m ON m.id = f.module_id
            WHERE m.name = ? OR m.path = ?
            ORDER BY f.category, f.name
        """
        args: tuple = (module_key, module_key)
        if limit is not None:
            sql += " LIMIT ?"
            args = (module_key, module_key, limit)
        return conn.execute(sql, args).fetchall()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", nargs="?", help="Module name or short path slug (e.g. geometry_node)")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of functions to print")
    parser.add_argument("--self-check", action="store_true", help="Emit JSON status and exit")
    args = parser.parse_args()

    if args.self_check or (len(sys.argv) == 1 and not args.module):
        print(json.dumps({"status": "ok", "self_check": True, "script": "query_functions.py", "db_exists": API_DB.is_file()}, indent=2))
        return 0
    if not args.module:
        parser.error("module argument is required")

    rows = fetch_module_functions(args.module, args.limit)
    print(f"Functions in module '{args.module}':")
    if not rows:
        print("  (Not found; run scripts/query_top_modules.py to verify module slug)")
        return 1

    last_cat = None
    for fn_name, category, purpose in rows:
        if category != last_cat:
            last_cat = category
            print(f"[{category}]")
        print(f"  {fn_name}: {purpose[:120]}")
    if args.limit and len(rows) == args.limit:
        print(f"(Truncated to {args.limit} entries)")
    else:
        print(f"Total: {len(rows)} functions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
