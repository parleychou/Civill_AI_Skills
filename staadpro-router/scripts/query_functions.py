# -*- coding: utf-8 -*-
"""
List functions inside a specified OpenSTAAD module.

Usage:
    python scripts/query_functions.py <module> [--limit N]

<module> accepts either the full module name or the short path name, e.g.:
    python scripts/query_functions.py Node
    python scripts/query_functions.py geometry_node
    python scripts/query_functions.py "Load: Member Loads" --limit 20
"""

import os
import sqlite3
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DB_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "references", "openstaad_api.db")
)


def connect_db(path):
    """Connect to SQLite database."""
    return sqlite3.connect(str(path))


def list_functions(module: str, limit: int | None = None):
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    sql = (
        "SELECT f.name, f.category, f.purpose FROM functions f "
        "JOIN modules m ON f.module_id = m.id "
        "WHERE m.name = ? OR m.path = ? "
        "ORDER BY f.category, f.name"
    )
    params: tuple = (module, module)
    if limit:
        sql += " LIMIT ?"
        params = (module, module, limit)
    rows = cur.execute(sql, params).fetchall()
    conn.close()
    return rows


def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/query_functions.py <module> [--limit N]")
        print("Examples: python scripts/query_functions.py geometry_node")
        print('          python scripts/query_functions.py "Load: Member Loads"')
        sys.exit(1)

    module = sys.argv[1]
    limit = None
    if "--limit" in sys.argv:
        idx = sys.argv.index("--limit")
        if idx + 1 < len(sys.argv):
            limit = int(sys.argv[idx + 1])

    rows = list_functions(module, limit)

    print(f"Functions in module '{module}':")
    if not rows:
        print("  (Not found; run scripts/query_top_modules.py to verify module name)")
        sys.exit(1)
    current_cat = None
    for name, category, purpose in rows:
        if category != current_cat:
            current_cat = category
            print(f"[{category}]")
        print(f"  {name}: {purpose[:120] if purpose else ''}")
    if limit and len(rows) == limit:
        print(f"(Showing first {limit}; more may exist)")
    else:
        print(f"Total: {len(rows)} functions")


if __name__ == "__main__":
    main()
