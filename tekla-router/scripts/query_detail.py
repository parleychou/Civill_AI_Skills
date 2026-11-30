# -*- coding: utf-8 -*-
"""Fetch full API documentation topic by exact Microsoft Help symbol_key."""

from __future__ import annotations

import argparse

from _tekla_db import TeklaApiStore, add_common_version_flag, run_guarded_cli


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbol_key", help="Exact Microsoft Help ID (T:/M:/P:/F:/E:)")
    add_common_version_flag(parser)
    args = parser.parse_args()

    store = TeklaApiStore()
    year, bit = store.resolve_year_bit(args.version)
    info = store.get_symbol_detail(bit, args.symbol_key)

    print(f"**name: {info['name']}**")
    print(f"- query_version: Tekla {year}")
    print(f"- kind: {info['kind_label']}")
    print(f"- symbol_key: {info['symbol_key']}")
    print(f"- available_versions: {', '.join(map(str, info['years']))}")
    if info["summary"]:
        print(f"- summary: {info['summary']}")
    if info["body"]:
        print()
        print(info["body"])
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
