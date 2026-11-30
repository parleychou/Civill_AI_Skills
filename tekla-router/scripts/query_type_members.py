# -*- coding: utf-8 -*-
"""List direct members declared by a Tekla API type grouped by name and overload count."""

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
    validate_page_window,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("type", help="Full or unambiguous short type name")
    parser.add_argument("--kind", required=True, help="method/property/field/event/constructor/operator")
    add_common_version_flag(parser)
    add_common_paging_flags(parser)
    args = parser.parse_args()

    limit, offset = validate_page_window(args.limit, args.offset)
    member_kind = map_member_kind(args.kind)
    assert member_kind is not None

    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    t_row, total, rows = store.list_direct_members(
        bit, args.type, member_kind, (args.contains or "").strip(), limit, offset
    )

    label = SYMBOL_KINDS[member_kind]
    print(f"{label.title()} name directory")
    emit_listing_header(
        year=year, total=total, offset=offset, shown=len(rows), parent_key=t_row["symbol_key"]
    )
    for r in rows:
        cnt = int(r["candidate_count"])
        if cnt == 1:
            print(f"- {r['name']} ({label}) [{r['symbol_key']}]")
        else:
            print(f"- {r['name']} ({label}, overloads={cnt})")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
