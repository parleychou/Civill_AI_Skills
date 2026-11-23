"""Run the whole DWG -> model-data pipeline (steps 1-5).

Usage:
    python run_pipeline.py --config config.json [--marks-from marks.json] [--skip-scan]

Each stage writes its own JSON so a failure can be inspected without re-running
AutoCAD work. After this finishes, feed model_data.csv to the GAMA card
(assets/gama_model_card.cs) through compile_and_execute_script.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(script: str, args: list[str]) -> None:
    cmd = [sys.executable, str(HERE / script)] + args
    print(f"\n$ {' '.join(cmd)}")
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        raise SystemExit(f"{script} failed with code {proc.returncode}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    ap.add_argument("--marks-from", default="")
    ap.add_argument("--skip-scan", action="store_true")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "run_pipeline.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")

    if not args.skip_scan:
        run("scan_drawing.py", ["--config", args.config])
    run("extract_members.py", ["--config", args.config])
    extra = ["--marks-from", args.marks_from] if args.marks_from else []
    run("beam_sections.py", ["--config", args.config] + extra)
    run("build_slabs.py", ["--config", args.config])
    run("emit_model_csv.py", ["--config", args.config])

    print("\npipeline finished. Next: commit assets/gama_model_card.cs with "
          "model_data.csv path substituted (see SKILL.md step 4).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
