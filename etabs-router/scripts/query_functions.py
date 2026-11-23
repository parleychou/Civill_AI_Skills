# -*- coding: utf-8 -*-
"""
Query functions directly contained in a specified ETABS API module.

Usage:
    python scripts/query_functions.py <module_path> [--limit N]

Example:
    python scripts/query_functions.py cFrameObj
    python scripts/query_functions.py cFrameObj --limit 20
"""

import os
import sqlite3
import sys

DB_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "references", "etabs_api.db")
)


def connect_db(path):
    """Connect to SQLite database."""
    return sqlite3.connect(str(path))


def get_module_functions(module_path, limit=None):
    """Return functions directly belonging to module_path."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    if limit:
        cur.execute("""
            SELECT f.name, f.purpose, f.syntax
            FROM functions f
            JOIN modules m ON f.module_id = m.id
            WHERE m.path = ?
            ORDER BY f.name
            LIMIT ?
        """, (module_path, limit))
    else:
        cur.execute("""
            SELECT f.name, f.purpose, f.syntax
            FROM functions f
            JOIN modules m ON f.module_id = m.id
            WHERE m.path = ?
            ORDER BY f.name
        """, (module_path,))
    functions = cur.fetchall()
    conn.close()
    return functions


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if len(sys.argv) < 2:
        print("Usage: python scripts/query_functions.py <module_path> [--limit N]")
        print('Example: python scripts/query_functions.py "cFrameObj"')
        sys.exit(1)

    module_path = sys.argv[1]
    limit = None
    if "--limit" in sys.argv:
        limit_idx = sys.argv.index("--limit")
        if limit_idx + 1 < len(sys.argv):
            limit = int(sys.argv[limit_idx + 1])

    functions = get_module_functions(module_path, limit)
    print(f"Module '{module_path}' functions:")
    if not functions:
        print("  (None found)")
    else:
        for name, purpose, syntax in functions:
            print(f"- {name}")
            if purpose:
                purpose_line = purpose[:80] + "..." if len(purpose) > 80 else purpose
                print(f"  {purpose_line}")
        if limit and len(functions) == limit:
            print(f"\n(Showing first {limit}; more may be available)")
        else:
            print(f"\nTotal: {len(functions)} functions")


if __name__ == "__main__":
    main()
