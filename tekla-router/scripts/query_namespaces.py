# -*- coding: utf-8 -*-
"""List namespaces active in a specific Tekla Open API release year."""

from __future__ import annotations

import argparse

from _tekla_db import (
    TeklaApiStore,
    add_common_version_flag,
    emit_listing_header,
    run_guarded_cli,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_version_flag(parser)
    args = parser.parse_args()

    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    rows = store.list_namespaces(bit)

    print("Namespace directory")
    emit_listing_header(year=year, total=len(rows), offset=0, shown=len(rows))
    for r in rows:
        print(f"- {r['name']} [{r['symbol_key']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
