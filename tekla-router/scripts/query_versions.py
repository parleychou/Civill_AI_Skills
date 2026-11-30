# -*- coding: utf-8 -*-
"""List Tekla release years present in the local API catalog."""

from __future__ import annotations

import argparse
import json

from _tekla_db import TeklaApiStore, run_guarded_cli


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", action="store_true", help="Emit JSON health summary.")
    args = parser.parse_args()
    store = TeklaApiStore()
    rows = store.get_versions()
    if args.self_check:
        print(
            json.dumps(
                {
                    "status": "ok",
                    "self_check": True,
                    "versions": [{"year": r["year"], "api_count": r["api_count"]} for r in rows],
                }
            )
        )
        return 0
    for r in rows:
        print(f"- {r['year']}: {r['api_count']} API entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_guarded_cli(main))
