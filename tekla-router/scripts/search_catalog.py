# -*- coding: utf-8 -*-
"""Keyword search across versioned Tekla Open API symbols in SQLite."""

from __future__ import annotations

import argparse

from _tekla_db import (
    SYMBOL_KINDS,
    TeklaApiStore,
    add_common_paging_flags,
    add_common_version_flag,
    emit_listing_header,
    run_guarded_cli,
    validate_page_window,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="API symbol name or documentation keyword")
    add_common_version_flag(parser)
    add_common_paging_flags(parser, allow_filter=False)
    parser.set_defaults(limit=10)
    args = parser.parse_args()

    limit, offset = validate_page_window(args.limit, args.offset)
    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    total, page = store.search_catalog(bit, args.query, limit, offset)

    print(f"Search directory for {args.query!r}")
    emit_listing_header(year=year, total=total, offset=offset, shown=len(page))
    for item in page:
        label = SYMBOL_KINDS[int(item["kind"])]
        cnt = int(item["candidate_count"])
        parent = f" parent={item['parent_key']}" if item["parent_key"] else ""
        if cnt == 1:
            print(f"- {item['name']} ({label}) [{item['symbol_key']}]{parent}")
        else:
            print(f"- {item['name']} ({label}, overloads={cnt}){parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
