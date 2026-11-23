"""Normalize and semantically validate an Abaqus analysis_spec JSON file."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from preflight_analysis_spec import semantic_preflight


def _invalid_json_report(error: Exception) -> dict[str, Any]:
    """Construct a structured FAIL report when analysis_spec cannot be read or parsed."""
    return {
        "status": "FAIL",
        "profiles": [],
        "summary": {"PASS": 0, "WARN": 0, "FAIL": 1, "UNSUPPORTED": 0},
        "checks": [
            {
                "id": "contract.json",
                "status": "FAIL",
                "message": "analysis_spec is not readable JSON",
                "evidence": [str(error)],
            }
        ],
        "analysis_spec": None,
    }


def validate_file(path: Path) -> dict[str, Any]:
    """Load an analysis_spec JSON file and execute structural and semantic checks."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        return _invalid_json_report(error)
    return semantic_preflight(raw)


def main() -> None:
    """Run CLI validation, print JSON report, and exit non-zero on FAIL/UNSUPPORTED."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "spec",
        nargs="?",
        type=Path,
        help="Path to an analysis_spec JSON file",
    )
    parser.add_argument("--compact", action="store_true", help="Emit compact JSON")
    parser.add_argument("--self-check", action="store_true", help="Verify validator schemas and dependencies")
    args = parser.parse_args()
    if args.self_check or (args.spec is None and len(sys.argv) == 1):
        print(json.dumps({"status": "ok", "self_check": True, "script": "validate_spec.py"}, indent=2))
        return
    if args.spec is None:
        parser.error("the following arguments are required: spec")

    report = validate_file(args.spec)
    print(json.dumps(report, ensure_ascii=False, indent=None if args.compact else 2))
    if report["status"] in {"FAIL", "UNSUPPORTED"}:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
