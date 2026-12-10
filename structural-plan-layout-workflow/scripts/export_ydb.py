# -*- coding: utf-8 -*-
"""Export single-floor or multi-floor AutoCAD structural layouts to a validated YJK .ydb model."""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from project_config import load_project_config, resolve_template_ydb
from tools.export_multi_floor_ydb import build_output_path, export_multi_floor_ydb
from tools.export_plan_to_ydb import export_plan_to_ydb


CORE_TABLES = [
    "tblStdFlr",
    "tblFloor",
    "tblJoint",
    "tblAxis",
    "tblGrid",
    "tblColSect",
    "tblColSeg",
    "tblBeamSect",
    "tblBeamSeg",
    "tblSlab",
]
BY_FLOOR_TABLES = ["tblAxis", "tblColSeg", "tblBeamSeg", "tblSlab"]


def count_ydb(path: Path) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        cur = conn.cursor()
        table_counts = {}
        by_floor = {}
        for table in CORE_TABLES:
            table_counts[table] = int(cur.execute(f"SELECT COUNT(*) FROM '{table}'").fetchone()[0])
        for table in BY_FLOOR_TABLES:
            rows = cur.execute(
                f"SELECT StdFlrID, COUNT(*) FROM '{table}' GROUP BY StdFlrID ORDER BY StdFlrID"
            ).fetchall()
            by_floor[table] = [[int(r[0]), int(r[1])] for r in rows]
        return {"table_counts": table_counts, "by_floor": by_floor}
    finally:
        conn.close()


def run_validator(target_path: Path, reference_path: Path) -> tuple[int, dict]:
    validator = ENGINE_DIR / "ydb" / "validate_yjk_db.py"
    cmd = [
        sys.executable,
        str(validator),
        "--reference",
        str(reference_path),
        "--target",
        str(target_path),
        "--summary",
        "--fail-on-error",
    ]
    res = subprocess.run(cmd, text=True, capture_output=True)
    parsed = {}
    if res.stdout.strip():
        try:
            parsed = json.loads(res.stdout)
        except Exception:
            parsed = {"raw_stdout": res.stdout.strip()}
    if res.stderr.strip():
        parsed["stderr"] = res.stderr.strip()
    return res.returncode, parsed


def main():
    parser = argparse.ArgumentParser(
        description="Export single-floor or multi-floor AutoCAD structural layouts to a validated YJK .ydb file."
    )
    parser.add_argument("--config", help="Path to layout_config.json (recommended).")
    parser.add_argument("--project-dir", help="Project folder (e.g., 框架结构).")
    parser.add_argument("--dwg-dir", help="Directory containing floor DWGs.")
    parser.add_argument("--dwg", help="Single-floor export target DWG name (triggers single-floor mode).")
    parser.add_argument("--floors", help="Comma-separated floors in low-to-high order (overrides config).")
    parser.add_argument("--height", help="Story height in mm: single int (e.g. 3000) or CSV matching --floors.")
    parser.add_argument("--output", help="Output .ydb path.")
    parser.add_argument(
        "--source",
        choices=["drawn", "generated"],
        default="drawn",
        help="drawn reads generated CAD auto layers (fast default); generated rebuilds from source geometry.",
    )
    parser.add_argument("--template", help="Optional custom template .ydb path (defaults to bundled mini.ydb).")
    parser.add_argument("--skip-validator", action="store_true", help="Skip YJK schema/ID/FK validation.")
    args = parser.parse_args()

    cfg = load_project_config(
        config_path=args.config,
        project_dir=args.project_dir,
        dwg_dir=args.dwg_dir,
        floors_arg=args.floors,
        height_arg=args.height,
        template_ydb=args.template,
    )
    template_path = resolve_template_ydb(args.template or cfg.get("template_ydb"))

    output_path = Path(args.output) if args.output else None
    if output_path and not output_path.is_absolute():
        output_path = (cfg["project_dir"] / output_path).resolve()

    if args.dwg or len(cfg["floors"]) <= 1:
        target_dwg = args.dwg or (cfg["floors"][0]["dwg_name"] if cfg["floors"] else None)
        height_mm = cfg["floors"][0]["height"] if cfg["floors"] else cfg["default_height_mm"]
        is_roof = cfg["floors"][0]["is_roof"] if cfg["floors"] else None
        if output_path is None:
            stem = Path(target_dwg).stem if target_dwg else "active_floor"
            cfg["output_dir"].mkdir(parents=True, exist_ok=True)
            output_path = cfg["output_dir"] / f"{stem}_h{height_mm}.ydb"
        report = export_plan_to_ydb(
            output_path=output_path,
            story_height_mm=int(height_mm),
            mode=args.source,
            target_dwg_name=target_dwg,
            layer_config=cfg["layers"],
            is_roof=is_roof,
            template_ydb=template_path,
        )
    else:
        floor_names = [spec["name"] for spec in cfg["floors"]]
        if output_path is None:
            output_path = build_output_path(floor_names, output_dir=cfg["output_dir"])
        report = export_multi_floor_ydb(
            output_path=output_path,
            floors=floor_names,
            story_height_mm=int(cfg["default_height_mm"]),
            source=args.source,
            dwg_dir=cfg["dwg_dir"],
            output_dir=cfg["output_dir"],
            floor_specs=cfg["floors"],
            layer_config=cfg["layers"],
            base_elevation_mm=float(cfg["base_elevation_mm"]),
            template_ydb=template_path,
        )

    final_path = Path(report["output_path"])
    counts = count_ydb(final_path)
    val_code = 0
    val_summary = {"skipped": True}
    if not args.skip_validator:
        val_code, val_summary = run_validator(final_path, template_path)

    # Check per-floor completeness: every StdFlrID should have axes, columns, beams, slabs
    expected_std_count = counts["table_counts"]["tblStdFlr"]
    incomplete_tables = [
        t for t in BY_FLOOR_TABLES if len(counts["by_floor"].get(t, [])) < expected_std_count
    ]
    ok = (val_code == 0) and (expected_std_count > 0) and (len(incomplete_tables) == 0)

    payload = {
        "export": report,
        "verified_size_bytes": final_path.stat().st_size,
        "table_counts": counts["table_counts"],
        "by_floor": counts["by_floor"],
        "incomplete_by_floor_tables": incomplete_tables,
        "validation": val_summary,
        "ok": ok,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"STATUS: {'OK' if ok else 'FAILED'}")
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
