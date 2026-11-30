# -*- coding: utf-8 -*-
"""Dispatch read-only inspection queries to a live Abaqus CAE session."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, Optional, Sequence


_KERNEL_FILE = Path(__file__).with_name("_abaqus_inspector_kernel.py")
_JOB_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


class AbaqusProbeClient:
    """Builds and runs safe read-only CAE/Job/ODB inspection payloads."""

    def __init__(self, args: argparse.Namespace) -> None:
        ws = args.workspace_dir.resolve()
        if args.job and not _JOB_NAME_RE.fullmatch(args.job):
            raise ValueError("Job names may contain only ASCII letters, digits, ., _, and -")
        odb_resolved: Optional[str] = None
        if args.odb:
            cand = args.odb if args.odb.is_absolute() else ws / args.odb
            odb_resolved = str(cand.resolve())
        self.timeout = float(args.timeout)
        self.payload: Dict[str, Any] = {
            "model": args.model,
            "job": args.job,
            "odb_path": odb_resolved,
            "workspace_dir": str(ws),
            "max_items": int(args.max_items),
            "max_log_lines": int(args.max_log_lines),
        }

    def execute(self) -> Dict[str, Any]:
        kernel_src = _KERNEL_FILE.read_text(encoding="utf-8")
        full_code = f"inspection_request = {self.payload!r}\n{kernel_src}"
        try:
            import abaqus  # type: ignore

            return abaqus.execute(
                code=full_code,
                timeout=self.timeout,
                workspace_dir=self.payload["workspace_dir"],
            )
        except Exception as exc:
            return {"ok": False, "error": f"Abaqus bridge unavailable: {exc}", "request": self.payload}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Target MDB model name (omit to list all)")
    parser.add_argument("--job", help="Target Job name (omit to list jobs)")
    parser.add_argument("--odb", type=Path, help="Target ODB path (absolute or relative to workspace)")
    parser.add_argument("--workspace-dir", type=Path, default=Path.cwd())
    parser.add_argument("--max-items", type=int, default=200)
    parser.add_argument("--max-log-lines", type=int, default=40)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--self-check", action="store_true", help="Emit JSON kernel check and exit")
    args = parser.parse_args(argv)

    if args.self_check or not any((args.model, args.job, args.odb)):
        print(
            json.dumps(
                {
                    "status": "ok",
                    "self_check": True,
                    "script": "inspect_model.py",
                    "kernel_exists": _KERNEL_FILE.is_file(),
                },
                indent=2,
            )
        )
        return 0

    try:
        client = AbaqusProbeClient(args)
    except ValueError as exc:
        parser.error(str(exc))

    result = client.execute()
    print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
