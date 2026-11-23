# -*- coding: utf-8 -*-
"""
Query all top-level modules in the ETABS API database.

Usage:
    python scripts/query_top_modules.py
"""

import os
import sqlite3

DB_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "references", "etabs_api.db")
)


def connect_db(path):
    """Connect to SQLite database."""
    return sqlite3.connect(str(path))


def get_top_modules():
    """Return all distinct top-level module groups."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT
            CASE
                WHEN instr(path, '/') > 0 THEN substr(path, 1, instr(path, '/') - 1)
                ELSE path
            END AS group_name
        FROM modules
        ORDER BY group_name
    """)
    modules = [row[0] for row in cur.fetchall()]
    conn.close()
    return modules


def main():
    modules = get_top_modules()
    for name in modules:
        print(f"- {name}")


if __name__ == "__main__":
    main()
