# -*- coding: utf-8 -*-
"""Exact contract inspection and intent search CLI for Abaqus Python APIs."""

from __future__ import annotations

import argparse
import json
from typing import Optional, Sequence

from _common import configure_version, docs


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--call", help="Exact canonical method, e.g. Part.BaseSolidExtrude")
    group.add_argument("--member", help="Exact canonical member, e.g. Part.cells")
    group.add_argument("--search-calls", help="Intent keyword search across callable methods")
    group.add_argument("--search-members", help="Intent keyword search across attributes/repositories")
    parser.add_argument("--version", help="Abaqus release year (2024, 2025, 2026)")
    parser.add_argument("--limit", type=int, default=10, help="Max search hits")
    parser.add_argument("--self-check", action="store_true", help="Emit JSON database check")
    args = parser.parse_args(argv)

    has_query = any((args.call, args.member, args.search_calls, args.search_members))
    if args.self_check or not has_query:
        db_file = configure_version(args.version or "2024")
        print(json.dumps({"status": "ok", "self_check": True, "script": "query_api_detail.py", "db": db_file.name}, indent=2))
        return 0

    configure_version(args.version)
    if args.call:
        print(docs.get_callable_info(args.call))
    elif args.member:
        print(docs.get_object_member_info(args.member))
    elif args.search_calls:
        print(docs.search_abaqus_callables(args.search_calls, limit=args.limit))
    else:
        print(docs.search_abaqus_object_members(args.search_members, limit=args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
