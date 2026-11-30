# -*- coding: utf-8 -*-
"""List classes, interfaces, structures, enums, or delegates under a namespace or parent type."""

from __future__ import annotations

import argparse

from _tekla_db import (
    SYMBOL_KINDS,
    TeklaApiStore,
    add_common_paging_flags,
    add_common_version_flag,
    emit_listing_header,
    map_type_kind,
    run_guarded_cli,
    validate_page_window,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", help="Parent namespace or N:/T: symbol key")
    parser.add_argument("--kind", required=True, help="class/interface/structure/enumeration/delegate")
    add_common_version_flag(parser)
    add_common_paging_flags(parser)
    args = parser.parse_args()

    limit, offset = validate_page_window(args.limit, args.offset)
    kind_id = map_type_kind(args.kind)
    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    parent, total, rows = store.list_child_types(
        bit, args.parent, kind_id, (args.contains or "").strip(), limit, offset
    )

    print(f"{SYMBOL_KINDS[kind_id].title()} directory")
    emit_listing_header(
        year=year, total=total, offset=offset, shown=len(rows), parent_key=parent["symbol_key"]
    )
    for r in rows:
        print(f"- {r['name']} ({SYMBOL_KINDS[int(r['kind'])]}) [{r['symbol_key']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
