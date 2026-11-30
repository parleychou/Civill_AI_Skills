# -*- coding: utf-8 -*-
"""List base classes or implemented interfaces for a Tekla API type."""

from __future__ import annotations

import argparse

from _tekla_db import (
    BASE_EDGE,
    EDGE_NAMES,
    INTERFACE_EDGE,
    TeklaApiStore,
    add_common_paging_flags,
    add_common_version_flag,
    emit_listing_header,
    run_guarded_cli,
    validate_page_window,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("type", help="Target type name or T: key")
    parser.add_argument("--kind", required=True, choices=("base", "interface"))
    add_common_version_flag(parser)
    add_common_paging_flags(parser)
    args = parser.parse_args()

    limit, offset = validate_page_window(args.limit, args.offset)
    rel_kind = BASE_EDGE if args.kind == "base" else INTERFACE_EDGE
    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    t_row, total, rows = store.list_relations(
        bit, args.type, rel_kind, (args.contains or "").strip(), limit, offset
    )

    label = EDGE_NAMES[rel_kind]
    print(f"Direct {label} type directory")
    emit_listing_header(
        year=year, total=total, offset=offset, shown=len(rows), parent_key=t_row["symbol_key"]
    )
    for r in rows:
        print(f"- {r['name']} ({label}) [{r['symbol_key']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
