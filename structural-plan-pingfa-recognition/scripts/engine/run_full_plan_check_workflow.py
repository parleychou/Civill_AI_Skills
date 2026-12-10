from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

from pingfa_config import CONFIG_ENV_VAR, load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

ENGINE_DIR = Path(__file__).resolve().parent

RECOGNITION_STEPS = [
    ("clear", "clear_generated_entities.py"),
    ("axes", "recognize_and_draw_axes.py"),
    ("columns", "recognize_and_draw_columns.py"),
    ("column-index", "generate_column_index.py"),
    ("beam-centerlines", "recognize_and_draw_beam_centerlines.py"),
    ("beam-texts", "extract_beam_texts.py"),
    ("beam-spans", "rebuild_beam_span_mapping.py"),
    ("beam-labels", "draw_rebuilt_beam_labels.py"),
    ("beam-runs", "draw_beam_runs_from_rebuilt_spans.py"),
    ("beam-marks", "rebuild_beam_segment_marks.py"),
    ("beam-annotations", "reconnect_beam_annotations.py"),
    ("slabs", "recognize_and_draw_slabs.py"),
]

CHECK_STEPS = [
    ("ydb-align", "build_ydb_to_dwg_column_alignment.py", "ydb_path"),
    ("beam-section-check", "beam_section_check.py", "ydb_path"),
    ("slab-align-check", "slab_alignment_check.py", "ydb_path"),
    ("beam-rebar-check", "beam_rebar_check.py", "beam_calc_dwg"),
    ("slab-rebar-check", "slab_rebar_check.py", "slab_calc_dwg"),
]

VERIFY_STEPS = [
    ("verify-auto-layers", "verify_auto_layers.py"),
    ("verify-beam-family", "verify_beam_family_rules.py"),
    ("verify-beam-supports", "verify_beam_run_supports.py"),
]


def run_engine_script(script_name: str, config_path: str | None = None) -> dict:
    env = dict(os.environ)
    if config_path:
        env[CONFIG_ENV_VAR] = str(Path(config_path).resolve())
    cmd = [sys.executable, str(ENGINE_DIR / script_name)]
    if config_path:
        cmd.append(str(Path(config_path).resolve()))
    proc = subprocess.run(cmd, cwd=str(ENGINE_DIR), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return {
        "script": script_name,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    results = []
    for name, script in RECOGNITION_STEPS:
        res = run_engine_script(script, config_path)
        results.append({"step": name, **res})
        if res["returncode"] != 0:
            print(json.dumps({"status": "FAILED", "failed_step": name, "results": results}, ensure_ascii=False, indent=2))
            return res["returncode"]

    for name, script, req_key in CHECK_STEPS:
        if not str(cfg.get(req_key) or "").strip():
            results.append({"step": name, "script": script, "skipped": True, "reason": f"{req_key} not configured"})
            continue
        res = run_engine_script(script, config_path)
        results.append({"step": name, **res})
        if res["returncode"] != 0:
            print(json.dumps({"status": "FAILED", "failed_step": name, "results": results}, ensure_ascii=False, indent=2))
            return res["returncode"]

    for name, script in VERIFY_STEPS:
        res = run_engine_script(script, config_path)
        results.append({"step": name, **res})

    summary_path = out_path(cfg, "full_plan_check_workflow_summary.json")
    summary_path.write_text(json.dumps({"status": "OK", "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "OK", "summary_json": str(summary_path), "steps_run": len(results)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
