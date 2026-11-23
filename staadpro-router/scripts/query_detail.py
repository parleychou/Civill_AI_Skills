# -*- coding: utf-8 -*-
"""
Retrieve OpenSTAAD function signatures or search across all modules.

Usage:
    python scripts/query_detail.py <module> <function>
    python scripts/query_detail.py <function>
    python scripts/query_detail.py --search <keyword>

Examples:
    python scripts/query_detail.py geometry_node GetNodeCount
    python scripts/query_detail.py CreatePlateThicknessProperty
    python scripts/query_detail.py --search reaction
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


def get_detail(module: str | None, func: str):
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    sql = (
        "SELECT f.name, f.category, f.syntax, f.purpose, f.parameters, "
        "f.returns, f.example, m.name "
        "FROM functions f JOIN modules m ON f.module_id = m.id "
        "WHERE f.name = ?"
    )
    params: tuple = (func,)
    if module:
        sql += " AND (m.name = ? OR m.path = ?)"
        params = (func, module, module)
    rows = cur.execute(sql, params).fetchall()
    conn.close()
    return rows


def search(keyword: str, limit: int = 20):
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    pat = f"%{keyword}%"
    rows = cur.execute(
        """SELECT f.name, m.name, f.purpose
           FROM functions f JOIN modules m ON f.module_id = m.id
           WHERE f.name LIKE ? OR f.purpose LIKE ?
           ORDER BY (f.name LIKE ?) DESC, f.name
           LIMIT ?""",
        (pat, pat, pat, limit),
    ).fetchall()
    conn.close()
    return rows


def format_detail(row) -> str:
    name, category, syntax, purpose, parameters, returns, example, module = row
    out = [f"**{module} / {name}**  [{category}]", ""]
    if purpose:
        out.extend([f"- purpose: {purpose}", ""])
    if syntax:
        out.extend([f"- syntax: {syntax}", ""])
    if parameters:
        out.extend(["- parameters:", parameters, ""])
    if returns:
        out.extend(["- returns:", returns, ""])
    if example:
        out.extend(["- example (Python):", example])
    return "\n".join(out)


def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python scripts/query_detail.py <module> <function>")
        print("  python scripts/query_detail.py <function>")
        print("  python scripts/query_detail.py --search <keyword>")
        sys.exit(1)

    if sys.argv[1] == "--search":
        if len(sys.argv) < 3:
            print("Error: --search requires a keyword")
            sys.exit(1)
        keyword = sys.argv[2]
        rows = search(keyword)
        print(f"Search results for '{keyword}':")
        if not rows:
            print("  (No matches found)")
            return
        for fname, mname, purpose in rows:
            preview = (purpose[:80] + "...") if purpose and len(purpose) > 80 else (purpose or "")
            print(f"- {mname} / {fname}")
            if preview:
                print(f"  {preview}")
        print()
        print(f"Found {len(rows)} match(es). Inspect with: python scripts/query_detail.py <module> <function>")
        return

    if len(sys.argv) >= 3:
        module, func = sys.argv[1], sys.argv[2]
    else:
        module, func = None, sys.argv[1]

    rows = get_detail(module, func)
    if not rows:
        print(f"Not found: {module + ' / ' if module else ''}{func}")
        print(f"Hint: run python scripts/query_detail.py --search {func}")
        sys.exit(1)
    for i, row in enumerate(rows):
        if i:
            print("\n" + "=" * 60 + "\n")
        print(format_detail(row))
    if len(rows) > 1:
        print()
        print(f"(Matched across {len(rows)} modules; all occurrences printed above)")


if __name__ == "__main__":
    main()
