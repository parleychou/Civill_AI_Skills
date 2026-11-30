# -*- coding: utf-8 -*-
"""Resolve inherited or interface members across the Tekla type hierarchy graph."""

from __future__ import annotations

import argparse

from _tekla_db import (
    EDGE_NAMES,
    SYMBOL_KINDS,
    TeklaApiStore,
    add_common_paging_flags,
    add_common_version_flag,
    emit_listing_header,
    map_member_kind,
    run_guarded_cli,
    validate_page_window,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("type", help="Derived type name or T: key")
    parser.add_argument("member", help="Exact member identifier")
    parser.add_argument("--kind", required=True, help="method/property/field/event/constructor/operator")
    add_common_version_flag(parser)
    add_common_paging_flags(parser, allow_filter=False)
    args = parser.parse_args()

    limit, offset = validate_page_window(args.limit, args.offset)
    member_kind = map_member_kind(args.kind)
    assert member_kind is not None

    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    start_type, searched_cnt, total, page = store.resolve_inherited(
        bit, year, args.type, args.member, member_kind, limit, offset
    )

    label = SYMBOL_KINDS[member_kind]
    print(f"Resolved {label} directory")
    emit_listing_header(
        year=year, total=total, offset=offset, shown=len(page), parent_key=start_type["symbol_key"]
    )
    print(f"- searched_types: {searched_cnt}")
    for _key_path, edge_path, row in page:
        via = "self" if not edge_path else ">".join(EDGE_NAMES[e] for e in edge_path)
        cnt = int(row["candidate_count"])
        loc = f"declared_on={row['declaring_key']}, via={via}"
        if cnt == 1:
            print(f"- {row['name']} ({label}, {loc}) [{row['symbol_key']}]")
        else:
            print(f"- {row['name']} ({label}, overloads={cnt}, {loc})")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
