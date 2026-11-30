# -*- coding: utf-8 -*-
"""List enumeration constants and integer values for a Tekla API enum."""

from __future__ import annotations

import argparse
import re

from _tekla_db import (
    TeklaApiStore,
    add_common_paging_flags,
    add_common_version_flag,
    decode_detail_payload,
    emit_listing_header,
    run_guarded_cli,
    validate_page_window,
)

VALUE_RE = re.compile(r"(?:.*\r?\n)?\s*Value:\s*([^\r\n]+)\s*\Z", re.DOTALL)


def extract_enum_value(symbol_key: str, blob: bytes | str | None) -> str:
    text = decode_detail_payload(blob)
    m = VALUE_RE.search(text)
    if not m:
        raise ValueError(f"Unparseable Value field in enum constant {symbol_key}")
    return m.group(1).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("enum", help="Full enumeration name or T: symbol key")
    add_common_version_flag(parser)
    add_common_paging_flags(parser)
    parser.set_defaults(limit=100)
    args = parser.parse_args()

    limit, offset = validate_page_window(args.limit, args.offset)
    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    e_row, total, rows = store.list_enum_values(
        bit, args.enum, (args.contains or "").strip(), limit, offset
    )
    items = [(r["name"], extract_enum_value(r["symbol_key"], r["detail_blob"])) for r in rows]

    print("Enumeration member details")
    emit_listing_header(
        year=year, total=total, offset=offset, shown=len(items), parent_key=e_row["symbol_key"]
    )
    for name, val in items:
        print(f"- {name} = {val}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
