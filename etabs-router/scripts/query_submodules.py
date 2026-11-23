# -*- coding: utf-8 -*-
"""
Query all submodules under a specified ETABS API module path.

Usage:
    python scripts/query_submodules.py <module_path>

Example:
    python scripts/query_submodules.py "Code"
    python scripts/query_submodules.py "Enumeration"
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


def get_submodules(module_path):
    """Return all submodules under a given module path."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT name, path, description
        FROM modules
        WHERE path LIKE ? AND path != ?
        ORDER BY path
    """, (f"{module_path}/%", module_path))
    results = cur.fetchall()
    conn.close()
    return results


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if len(sys.argv) < 2:
        print("Usage: python scripts/query_submodules.py <module_path>")
        print('Example: python scripts/query_submodules.py "Code"')
        sys.exit(1)

    module_path = sys.argv[1]
    submodules = get_submodules(module_path)

    if not submodules:
        print("No submodules")
    else:
        base_depth = module_path.count("/")
        for name, path, desc in submodules:
            depth = path.count("/") - 1 - base_depth
            indent = "  " * depth
            desc_preview = (desc[:50] + "...") if desc and len(desc) > 50 else (desc or "")
            if desc_preview:
                print(f"{indent}- {name} [{path}]")
                print(f"{indent}  {desc_preview}")
            else:
                print(f"{indent}- {name} [{path}]")


if __name__ == "__main__":
    main()
