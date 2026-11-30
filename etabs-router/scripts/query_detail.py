# -*- coding: utf-8 -*-
"""Inspect full ETABS API function signatures, VB examples, and enumerations."""

from __future__ import annotations

import argparse
import json
import sqlite3
from typing import Dict, Optional, Sequence

from _etabs_db import EtabsApiCatalog, configure_utf8_io


def render_function_detail(row: sqlite3.Row) -> str:
    sections = [f"**function_name:{row['name']}**", ""]
    for field in ("syntax", "vb_signature", "purpose", "parameters", "remarks"):
        val = (row[field] or "").strip()
        if val:
            sections.extend([f"- {field}:{val}", ""])
    example = (row["example"] or "").strip()
    if example:
        sections.extend(["- example:", example, ""])
    return "\n".join(sections)


def render_enum_groups(groups: Dict[str, Dict[str, str]]) -> str:
    lines = []
    total = 0
    for enum_name, members in groups.items():
        lines.append(f"**{enum_name}**:")
        for member_name, member_value in members.items():
            lines.append(f"  {member_name} = {member_value}")
            total += 1
    lines.append(f"\nTotal: {total} members")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_io()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", action="store_true", help="Print JSON diagnostics.")
    parser.add_argument("--functionsearch", metavar="KEYWORD", help="Keyword search for functions.")
    parser.add_argument("--enumsearch", metavar="NAME_OR_MEMBER", help="Lookup enum or member name.")
    parser.add_argument("target", nargs="*", help="<module> <function> OR <Enumeration/enum_name>")
    args = parser.parse_args(argv)

    catalog = EtabsApiCatalog()
    if args.self_check or (not args.functionsearch and not args.enumsearch and not args.target):
        sample = catalog.fetch_function("cFrameObj", "SetLoadDistributed")
        print(
            json.dumps(
                {
                    "status": "ok",
                    "self_check": True,
                    "stats": catalog.database_stats(),
                    "sample_function": sample["name"] if sample else None,
                    "sample_has_example": bool(sample and (sample["example"] or "").strip()),
                },
                ensure_ascii=False,
            )
        )
        return 0

    if args.functionsearch:
        matches = catalog.search_functions(args.functionsearch)
        if not matches:
            print(f"No matching functions found: {args.functionsearch}")
            return 0
        for row in matches:
            print(f"** module_path:{row['module_path']}**:")
            print(render_function_detail(row))
        print(f"Total matching functions: {len(matches)}")
        return 0

    if args.enumsearch:
        groups = catalog.fetch_enum_by_name(args.enumsearch) or catalog.search_enum_member(
            args.enumsearch
        )
        if not groups:
            print(f"Enumeration or member not found: {args.enumsearch}")
            return 0
        print(render_enum_groups(groups))
        return 0

    module_path = args.target[0]
    if len(args.target) >= 2:
        func_name = args.target[1]
        row = catalog.fetch_function(module_path, func_name)
        if not row:
            print(f"Function not found: {func_name} (module: {module_path})")
            return 0
        print(render_function_detail(row))
        return 0

    groups = catalog.fetch_enum_by_module(module_path)
    if not groups:
        print(f"Enumeration not found: {module_path}")
        return 0
    print(render_enum_groups(groups))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
