# -*- coding: utf-8 -*-
"""Enumerate overload signatures and exact Help IDs for a Tekla type member."""

from __future__ import annotations

import argparse

from _tekla_db import (
    SYMBOL_KINDS,
    TeklaApiStore,
    add_common_paging_flags,
    add_common_version_flag,
    emit_listing_header,
    map_member_kind,
    run_guarded_cli,
    strip_type_prefix,
    validate_page_window,
)

OVERLOAD_KINDS = frozenset((7, 8, 9, 12))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("type", help="Declaring type name or T: key")
    parser.add_argument("member", help="Exact member identifier")
    parser.add_argument("--kind", default="method", help="method/property/constructor/operator")
    add_common_version_flag(parser)
    add_common_paging_flags(parser, allow_filter=False)
    args = parser.parse_args()

    limit, offset = validate_page_window(args.limit, args.offset)
    member_kind = map_member_kind(args.kind)
    if member_kind not in OVERLOAD_KINDS:
        raise ValueError("--kind must be method, property, constructor, or operator")

    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    t_row, total, rows = store.list_overloads(bit, args.type, args.member, member_kind, limit, offset)

    print(f"{SYMBOL_KINDS[member_kind].title()} overload directory")
    emit_listing_header(
        year=year, total=total, offset=offset, shown=len(rows), parent_key=t_row["symbol_key"]
    )
    for r in rows:
        sig = strip_type_prefix(t_row["symbol_key"], r["symbol_key"])
        print(f"- {sig} [{r['symbol_key']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
