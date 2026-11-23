# -*- coding: utf-8 -*-
"""
List all OpenSTAAD API modules and function counts.

Usage:
    python scripts/query_top_modules.py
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


def main():
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT m.name, m.path, m.description, COUNT(f.id) "
        "FROM modules m LEFT JOIN functions f ON f.module_id = m.id "
        "GROUP BY m.id ORDER BY m.name"
    ).fetchall()
    conn.close()

    for name, path, desc, n in rows:
        preview = (desc[:1000] + "...") if desc and len(desc) > 1000 else (desc or "")
        print(f"- {name}  [{path}]  ({n} functions)")
        if preview:
            print(f"  {preview}")
    print()
    print(f"Total: {len(rows)} modules. Use either the full name (quoted) or short name in subsequent queries.")


if __name__ == "__main__":
    main()
