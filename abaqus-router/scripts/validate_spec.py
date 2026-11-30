# -*- coding: utf-8 -*-
"""CLI runner to normalize and preflight-check an Abaqus analysis_spec JSON file."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from preflight_analysis_spec import semantic_preflight


def make_parse_failure(exc: Exception) -> Dict[str, Any]:
    return {
        "status": "FAIL",
        "profiles": [],
        "summary": {"PASS": 0, "WARN": 0, "FAIL": 1, "UNSUPPORTED": 0},
        "checks": [
            {
                "id": "contract.json",
                "status": "FAIL",
                "message": "Invalid or unreadable analysis_spec JSON file",
                "evidence": [str(exc)],
            }
        ],
        "analysis_spec": None,
    }


def inspect_spec_file(spec_path: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return make_parse_failure(exc)
    return semantic_preflight(payload)


def main(argv: Optional[Sequence[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", nargs="?", type=Path, help="Path to analysis_spec JSON file")
    parser.add_argument("--compact", action="store_true", help="Print single-line JSON output")
    parser.add_argument("--self-check", action="store_true", help="Emit JSON contract check and exit")
    args = parser.parse_args(argv)

    if args.self_check or args.spec is None:
        print(json.dumps({"status": "ok", "self_check": True, "script": "validate_spec.py"}, indent=2))
        return 0

    report = inspect_spec_file(args.spec)
    print(json.dumps(report, ensure_ascii=False, indent=None if args.compact else 2))
    return 2 if report["status"] in {"FAIL", "UNSUPPORTED"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
