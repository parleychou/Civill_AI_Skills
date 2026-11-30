# -*- coding: utf-8 -*-
"""List functions exposed by a specific ETABS API module path."""

from __future__ import annotations

import argparse
import json
from typing import Optional, Sequence

from _etabs_db import EtabsApiCatalog, configure_utf8_io


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_io()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", action="store_true", help="Print JSON diagnostics.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum rows to print.")
    parser.add_argument("module_path", nargs="?", help='Module path, e.g. "cFrameObj"')
    args = parser.parse_args(argv)

    catalog = EtabsApiCatalog()
    if args.self_check or not args.module_path:
        print(
            json.dumps(
                {
                    "status": "ok",
                    "self_check": True,
                    "script": "query_functions.py",
                    "stats": catalog.database_stats(),
                },
                ensure_ascii=False,
            )
        )
        return 0

    rows = catalog.list_module_functions(args.module_path, limit=args.limit)
    print(f"Module '{args.module_path}' functions:")
    if not rows:
        print("  (None found)")
        return 0

    for row in rows:
        print(f"- {row['name']}")
        purpose = (row["purpose"] or "").strip().replace("\n", " ")
        if purpose:
            print(f"  {purpose[:77] + '...' if len(purpose) > 80 else purpose}")

    if args.limit is not None and len(rows) == args.limit:
        print(f"\n(Showing first {args.limit}; more may be available)")
    else:
        print(f"\nTotal: {len(rows)} functions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
