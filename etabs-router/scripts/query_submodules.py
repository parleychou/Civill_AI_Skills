# -*- coding: utf-8 -*-
"""List submodules nested under a given ETABS API module prefix."""

from __future__ import annotations

import argparse
import json
from typing import Optional, Sequence

from _etabs_db import EtabsApiCatalog, configure_utf8_io


def _truncate(text: Optional[str], width: int = 56) -> str:
    cleaned = (text or "").strip().replace("\n", " ")
    return cleaned if len(cleaned) <= width else cleaned[: width - 3] + "..."


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_io()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", action="store_true", help="Print JSON diagnostics.")
    parser.add_argument("module_path", nargs="?", help='Top-level path, e.g. "Code" or "Enumeration"')
    args = parser.parse_args(argv)

    catalog = EtabsApiCatalog()
    if args.self_check or not args.module_path:
        print(
            json.dumps(
                {
                    "status": "ok",
                    "self_check": True,
                    "script": "query_submodules.py",
                    "stats": catalog.database_stats(),
                },
                ensure_ascii=False,
            )
        )
        return 0

    rows = catalog.list_child_modules(args.module_path)
    if not rows:
        print("No submodules")
        return 0

    base_depth = args.module_path.count("/")
    for row in rows:
        indent = "  " * max(0, row["path"].count("/") - 1 - base_depth)
        print(f"{indent}- {row['name']} [{row['path']}]")
        preview = _truncate(row["description"])
        if preview:
            print(f"{indent}  {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
