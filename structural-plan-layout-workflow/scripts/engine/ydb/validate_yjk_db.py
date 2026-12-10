# -*- coding: utf-8 -*-
"""CLI validator for YJK .ydb/.db databases with compact summary mode."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parents[2]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from yjk_db import YJKDatabase


def default_reference_path() -> Path:
    return SKILL_ROOT / "assets" / "mini.ydb"


def summarize_report(report: dict) -> dict:
    req = report.get("required_tables") or {}
    ids = report.get("id_checks") or {}
    fks = report.get("foreign_key_checks") or []
    errors = []
    if req.get("missing_minimum_tables"):
        errors.append(f"missing_minimum_tables: {req['missing_minimum_tables']}")
    if ids.get("duplicate_id_tables"):
        errors.append(f"duplicate_id_tables: {ids['duplicate_id_tables']}")
    if ids.get("duplicate_idnew_tables"):
        errors.append(f"duplicate_idnew_tables: {ids['duplicate_idnew_tables']}")
    if ids.get("below_baseline_id"):
        errors.append(f"below_baseline_id: {ids['below_baseline_id']}")
    if ids.get("below_baseline_idnew"):
        errors.append(f"below_baseline_idnew: {ids['below_baseline_idnew']}")
    if fks:
        errors.append(f"foreign_key_errors: {len(fks)}")
    return {
        "valid": len(errors) == 0,
        "target_database": report.get("target_database"),
        "reference_database": report.get("reference_database"),
        "target_table_count": req.get("target_count"),
        "missing_minimum_tables": req.get("missing_minimum_tables", []),
        "duplicate_id_tables": ids.get("duplicate_id_tables", []),
        "duplicate_idnew_tables": ids.get("duplicate_idnew_tables", []),
        "below_baseline_id": ids.get("below_baseline_id", []),
        "below_baseline_idnew": ids.get("below_baseline_idnew", []),
        "foreign_key_error_count": len(fks),
        "foreign_key_errors_sample": fks[:5],
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description="Validate a YJK database against a reference template.")
    parser.add_argument(
        "--reference",
        default=str(default_reference_path()),
        help="Reference .db/.ydb path (defaults to bundled assets/mini.ydb).",
    )
    parser.add_argument("--target", required=True, help="Target .db/.ydb path.")
    parser.add_argument(
        "--strict-minimum",
        action="store_true",
        help="Validate against the strict minimum profile of the reference database.",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print a concise pass/fail JSON summary instead of the full schema dump.",
    )
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit with code 1 if validation finds any minimum-table, ID, or FK error.",
    )
    args = parser.parse_args()

    reference_path = Path(args.reference).expanduser().resolve()
    target_path = Path(args.target).expanduser().resolve()
    if not reference_path.exists():
        raise SystemExit(f"Reference YDB not found: {reference_path}")
    if not target_path.exists():
        raise SystemExit(f"Target YDB not found: {target_path}")

    reference_db = YJKDatabase(str(reference_path))
    try:
        if args.strict_minimum:
            report = reference_db.validate_strict_minimum_model(str(target_path))
        else:
            report = reference_db.validate_target_database(str(target_path))
    finally:
        reference_db.close()

    summary = summarize_report(report)
    output = summary if args.summary else report
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if args.fail_on_error and not summary["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
