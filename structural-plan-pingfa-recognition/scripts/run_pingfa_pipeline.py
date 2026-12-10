from __future__ import annotations

"""Unified weak-model-friendly CLI runner for structural-plan-pingfa-recognition.

Every invocation prints a structured JSON report and ends with a binary gate line:
  STATUS: OK
or
  STATUS: FAILED
"""

import argparse
import io
import json
import os
import subprocess
import sys
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from pingfa_config import CONFIG_ENV_VAR, load_config, out_path  # noqa: E402

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

STAGE_TO_SCRIPT: dict[str, str] = {
    "clear": "clear_generated_entities.py",
    "axes": "recognize_and_draw_axes.py",
    "columns": "recognize_and_draw_columns.py",
    "column-index": "generate_column_index.py",
    "beam-centerlines": "recognize_and_draw_beam_centerlines.py",
    "beam-leftover": "pair_leftover_beam_lines.py",
    "beam-texts": "extract_beam_texts.py",
    "insitu": "match_insitu_annotations.py",
    "beam-spans": "rebuild_beam_span_mapping.py",
    "beam-labels": "draw_rebuilt_beam_labels.py",
    "beam-runs": "draw_beam_runs_from_rebuilt_spans.py",
    "beam-anchor": "anchor_beam_endpoints.py",
    "beam-marks": "rebuild_beam_segment_marks.py",
    "beam-annotations": "reconnect_beam_annotations.py",
    "slabs": "recognize_and_draw_slabs.py",
    "ydb-align": "build_ydb_to_dwg_column_alignment.py",
    "beam-section-check": "beam_section_check.py",
    "slab-align-check": "slab_alignment_check.py",
    "beam-rebar-check": "beam_rebar_check.py",
    "slab-rebar-check": "slab_rebar_check.py",
    "verify-auto-layers": "verify_auto_layers.py",
    "verify-beam-family": "verify_beam_family_rules.py",
    "verify-beam-supports": "verify_beam_run_supports.py",
}

RECOGNIZE_SEQUENCE = [
    "clear",
    "axes",
    "columns",
    "column-index",
    "beam-centerlines",
    "beam-leftover",
    "beam-texts",
    "insitu",
    "beam-spans",
    "beam-labels",
    "beam-runs",
    "beam-anchor",
    "beam-marks",
    "beam-annotations",
    "slabs",
]

CHECK_SEQUENCE = [
    ("ydb-align", "ydb_path"),
    ("beam-section-check", "ydb_path"),
    ("slab-align-check", "ydb_path"),
    ("beam-rebar-check", "beam_calc_dwg"),
    ("slab-rebar-check", "slab_calc_dwg"),
]

VERIFY_SEQUENCE = [
    "verify-auto-layers",
    "verify-beam-family",
    "verify-beam-supports",
]


def run_preflight(cfg: dict) -> dict:
    checks: dict[str, object] = {
        "config_path": cfg.get("_config_path") or "(defaults)",
        "work_dir": cfg.get("_work_dir"),
        "output_dir": cfg.get("_output_dir"),
        "main_dwg": cfg.get("main_dwg") or "(active AutoCAD document)",
        "ydb_path": cfg.get("ydb_path") or "",
        "ydb_exists": bool(cfg.get("ydb_path") and Path(str(cfg["ydb_path"])).is_file()),
        "ydb_floor_no": cfg.get("ydb_floor_no"),
        "beam_calc_dwg": cfg.get("beam_calc_dwg") or "",
        "slab_calc_dwg": cfg.get("slab_calc_dwg") or "",
        "autocad_connected": False,
        "open_documents": [],
    }
    try:
        from pyautocad import Autocad
        acad = Autocad(create_if_not_exists=False)
        checks["autocad_connected"] = True
        checks["active_document"] = acad.doc.Name
        checks["open_documents"] = [str(d.Name) for d in acad.app.Documents]
    except Exception as exc:
        checks["autocad_error"] = str(exc)
    return checks


def run_stage(stage: str, config_path: str | None) -> dict:
    script_name = STAGE_TO_SCRIPT[stage]
    env = dict(os.environ)
    if config_path:
        env[CONFIG_ENV_VAR] = str(Path(config_path).resolve())
    cmd = [sys.executable, str(ENGINE_DIR / script_name)]
    if config_path:
        cmd.append(str(Path(config_path).resolve()))
    proc = subprocess.run(
        cmd,
        cwd=str(ENGINE_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return {
        "stage": stage,
        "script": script_name,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def main() -> int:
    choices = ["preflight", "verify", "all-recognize", "all-check", "all"] + list(STAGE_TO_SCRIPT.keys())
    parser = argparse.ArgumentParser(description="Run structural Pingfa recognition and plan-checking stages.")
    parser.add_argument("--config", default="", help="Path to pingfa_config.json.")
    parser.add_argument("--stage", required=True, choices=choices, help="Stage or group to execute.")
    args = parser.parse_args()

    cfg_arg = args.config.strip() or None
    try:
        cfg = load_config(cfg_arg)
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error": str(exc)}, ensure_ascii=False, indent=2))
        print("STATUS: FAILED")
        return 1

    if args.stage == "preflight":
        info = run_preflight(cfg)
        ok = bool(info.get("autocad_connected"))
        print(json.dumps({"status": "OK" if ok else "FAILED", "preflight": info}, ensure_ascii=False, indent=2))
        print("STATUS: OK" if ok else "STATUS: FAILED")
        return 0 if ok else 1

    stages_to_run: list[str] = []
    skipped: list[dict] = []
    if args.stage in STAGE_TO_SCRIPT:
        stages_to_run = [args.stage]
    elif args.stage == "verify":
        stages_to_run = list(VERIFY_SEQUENCE)
    elif args.stage == "all-recognize":
        stages_to_run = list(RECOGNIZE_SEQUENCE)
    elif args.stage == "all-check":
        for st, req_key in CHECK_SEQUENCE:
            if str(cfg.get(req_key) or "").strip():
                stages_to_run.append(st)
            else:
                skipped.append({"stage": st, "reason": f"{req_key} not configured"})
    elif args.stage == "all":
        stages_to_run.extend(RECOGNIZE_SEQUENCE)
        for st, req_key in CHECK_SEQUENCE:
            if str(cfg.get(req_key) or "").strip():
                stages_to_run.append(st)
            else:
                skipped.append({"stage": st, "reason": f"{req_key} not configured"})
        stages_to_run.extend(VERIFY_SEQUENCE)

    results = []
    for st in stages_to_run:
        res = run_stage(st, cfg_arg)
        results.append(res)
        if res["returncode"] != 0:
            report = {"status": "FAILED", "failed_stage": st, "results": results, "skipped": skipped}
            print(json.dumps(report, ensure_ascii=False, indent=2))
            print("STATUS: FAILED")
            return res["returncode"]

    report = {
        "status": "OK",
        "stage": args.stage,
        "output_dir": cfg.get("_output_dir"),
        "executed_stages": [r["stage"] for r in results],
        "skipped": skipped,
        "results": results,
    }
    summary_file = out_path(cfg, f"pipeline_report_{args.stage}.json")
    summary_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "OK", "stage": args.stage, "executed_stages": report["executed_stages"], "skipped": skipped, "report_json": str(summary_file)}, ensure_ascii=False, indent=2))
    print("STATUS: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
