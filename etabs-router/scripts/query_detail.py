# -*- coding: utf-8 -*-
"""
Retrieve ETABS API function signatures or enumeration definitions.

Usage:
    python scripts/query_detail.py <module_path> <function_name>
    python scripts/query_detail.py --functionsearch <keyword>
    python scripts/query_detail.py <enum_module_path>
    python scripts/query_detail.py --enumsearch <enum_name_or_member>

Examples:
    python scripts/query_detail.py cFrameObj SetLoadDistributed
    python scripts/query_detail.py --functionsearch FrameForce
    python scripts/query_detail.py "Enumeration/eItemType"
    python scripts/query_detail.py --enumsearch eItemType
    python scripts/query_detail.py --enumsearch Objects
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


def get_function_detail(module_path, func_name):
    """Exact lookup by module path and function name."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT f.name, f.syntax, f.vb_signature, f.purpose,
               f.parameters, f.remarks, f.example, f.see_also
        FROM functions f
        JOIN modules m ON f.module_id = m.id
        WHERE m.path = ? AND f.name = ?
    """, (module_path, func_name))
    result = cur.fetchone()
    conn.close()
    if result:
        return ("function",) + result
    return None


def search_function(keyword, limit=10):
    """Keyword search across function names and purpose descriptions."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT m.path, f.name, f.syntax, f.vb_signature, f.purpose,
               f.parameters, f.remarks, f.example, f.see_also
        FROM functions f
        JOIN modules m ON f.module_id = m.id
        WHERE f.name LIKE ? OR f.purpose LIKE ?
        ORDER BY m.path, f.name
        LIMIT ?
    """, (f"%{keyword}%", f"%{keyword}%", limit))
    results = [(row[0], row[1:]) for row in cur.fetchall()]
    conn.close()
    return results


def get_enum_detail_by_enum_name(enum_name):
    """Retrieve all members of an enumeration by exact enum name."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT member_name, member_value
        FROM enumerations
        WHERE enum_name = ?
        ORDER BY member_value
    """, (enum_name,))
    members = {mn: str(mv) for mn, mv in cur.fetchall()}
    conn.close()
    return {enum_name: members} if members else {}


def get_enum_detail_by_module(module_path):
    """Retrieve enumeration members by module path."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT e.enum_name, e.member_name, e.member_value
        FROM enumerations e
        JOIN modules m ON e.module_id = m.id
        WHERE m.path = ?
        ORDER BY e.member_value
    """, (module_path,))
    results = {}
    for enum_name, member_name, member_value in cur.fetchall():
        results.setdefault(enum_name, {})[member_name] = str(member_value)
    conn.close()
    return results


def search_enum(member_name):
    """Find enumerations containing a given member name."""
    conn = connect_db(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT e.enum_name, e.member_name, e.member_value
        FROM enumerations e
        WHERE e.member_name = ?
        ORDER BY e.enum_name
    """, (member_name,))
    results = {}
    for enum_name, _mn, _mv in cur.fetchall():
        if enum_name not in results:
            cur.execute("""
                SELECT member_name, member_value
                FROM enumerations
                WHERE enum_name = ?
                ORDER BY member_value
            """, (enum_name,))
            results[enum_name] = {m: str(v) for m, v in cur.fetchall()}
    conn.close()
    return results


def format_output(result):
    """Format function signature details for display."""
    name, syntax, vb_signature, purpose, parameters, remarks, example, _see_also = result
    output = [f"**function_name:{name}**", ""]
    if syntax:
        output.extend([f"- syntax:{syntax}", ""])
    if vb_signature:
        output.extend([f"- vb_signature:{vb_signature}", ""])
    if purpose:
        output.extend([f"- purpose:{purpose}", ""])
    if parameters:
        output.extend([f"- parameters:{parameters}", ""])
    if remarks:
        output.extend([f"- remarks:{remarks}", ""])
    if example:
        output.extend(["- example:", example, ""])
    return "\n".join(output)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if len(sys.argv) < 2:
        print("Usage:")
        print("  python scripts/query_detail.py <module_path> <function_name>")
        print("  python scripts/query_detail.py --functionsearch <keyword>")
        print("  python scripts/query_detail.py <enum_module_path>")
        print("  python scripts/query_detail.py --enumsearch <enum_name_or_member>")
        print()
        print("Examples:")
        print('  python scripts/query_detail.py "cFrameObj" SetLoadDistributed')
        print("  python scripts/query_detail.py --functionsearch FrameForce")
        print('  python scripts/query_detail.py "Enumeration/eItemType"')
        print("  python scripts/query_detail.py --enumsearch eItemType")
        print("  python scripts/query_detail.py --enumsearch Objects")
        sys.exit(1)

    if sys.argv[1] == "--functionsearch":
        if len(sys.argv) < 3:
            print("Error: --functionsearch requires a keyword")
            sys.exit(1)
        keyword = sys.argv[2]
        results = search_function(keyword)
        if not results:
            print(f"No matching functions found: {keyword}")
        else:
            for module_path, func_data in results:
                print(f"** module_path:{module_path}**:")
                print(format_output(func_data))
                print()
            print(f"Total matching functions: {len(results)}")

    elif sys.argv[1] == "--enumsearch":
        if len(sys.argv) < 3:
            print("Error: --enumsearch requires a name or member")
            sys.exit(1)
        name = sys.argv[2]
        results = get_enum_detail_by_enum_name(name)
        if not results:
            results = search_enum(name)
        if results:
            for enum_name, members in results.items():
                print(f"**{enum_name}**:")
                for member_name, member_value in members.items():
                    print(f"  {member_name} = {member_value}")
            total = sum(len(m) for m in results.values())
            print(f"\nTotal: {total} members")
        else:
            print(f"Enumeration or member not found: {name}")

    else:
        module_path = sys.argv[1]
        if len(sys.argv) >= 3:
            func_name = sys.argv[2]
            result = get_function_detail(module_path, func_name)
            if not result:
                print(f"Function not found: {func_name} (module: {module_path})")
            else:
                print(format_output(result[1:]))
        else:
            results = get_enum_detail_by_module(module_path)
            if results:
                for enum_name, members in results.items():
                    print(f"**{enum_name}**:")
                    for member_name, member_value in members.items():
                        print(f"  {member_name} = {member_value}")
                total = sum(len(m) for m in results.values())
                print(f"\nTotal: {total} members")
            else:
                print(f"Enumeration not found: {module_path}")


if __name__ == "__main__":
    main()
