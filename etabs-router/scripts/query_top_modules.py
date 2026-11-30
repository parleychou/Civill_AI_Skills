# -*- coding: utf-8 -*-
"""List top-level module groups in the bundled ETABS API database."""

from __future__ import annotations

import argparse
import json
from typing import Optional, Sequence

from _etabs_db import EtabsApiCatalog, configure_utf8_io


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_io()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", action="store_true", help="Print JSON database health report.")
    args = parser.parse_args(argv)

    catalog = EtabsApiCatalog()
    if args.self_check:
        groups = catalog.list_root_groups()
        print(
            json.dumps(
                {
                    "status": "ok",
                    "self_check": True,
                    "group_count": len(groups),
                    "stats": catalog.database_stats(),
                },
                ensure_ascii=False,
            )
        )
        return 0

    for group in catalog.list_root_groups():
        print(f"- {group}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
