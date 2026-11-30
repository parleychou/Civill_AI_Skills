# -*- coding: utf-8 -*-
"""Regression test harness for all ETABS API documentation query scripts."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable, List, Sequence, Tuple


SCRIPT_ROOT = Path(__file__).resolve().parent


def invoke(script_name: str, args: Sequence[str]) -> Tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_ROOT / script_name), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, proc.stdout.strip()


def run_suite() -> int:
    checks: List[Tuple[str, bool, str]] = []

    def check(label: str, passed: bool, context: str = "") -> None:
        checks.append((label, bool(passed), context))
        tag = "PASS" if passed else "FAIL"
        suffix = f" ({context})" if not passed and context else ""
        print(f"  [{tag}] {label}{suffix}")

    rc, out = invoke("query_top_modules.py", [])
    check("top_modules exits 0", rc == 0)
    for token in ("cFrameObj", "Code", "Enumeration"):
        check(f"top_modules includes {token}", token in out)

    rc, out = invoke("query_submodules.py", ["Code"])
    check("submodules(Code) finds cDCoChinese_2010", rc == 0 and "cDCoChinese_2010" in out)

    rc, out = invoke("query_submodules.py", ["Enumeration"])
    check("submodules(Enumeration) finds eItemType", rc == 0 and "eItemType" in out)

    rc, out = invoke("query_submodules.py", ["cFrameObj"])
    check("submodules(cFrameObj) reports empty", rc == 0 and "No submodules" in out)

    rc, out = invoke("query_functions.py", ["cFrameObj"])
    check("functions(cFrameObj) lists SetLoadDistributed", rc == 0 and "SetLoadDistributed" in out)

    rc, out = invoke("query_functions.py", ["cFrameObj", "--limit", "2"])
    body_rows = [line for line in out.splitlines() if line.startswith("- ")]
    check("functions --limit 2 caps entries at 2", rc == 0 and len(body_rows) == 2, f"got {len(body_rows)}")

    rc, out = invoke("query_functions.py", ["Code/cDCoChinese_2010"])
    check("functions(Code/cDCoChinese_2010) lists SetOverwrite", rc == 0 and "SetOverwrite" in out)

    rc, out = invoke("query_detail.py", ["cFrameObj", "SetLoadDistributed"])
    check("detail(cFrameObj, SetLoadDistributed) exits 0", rc == 0)
    for field in ("SetLoadDistributed", "syntax:", "vb_signature:"):
        check(f"detail output includes {field}", field in out)

    rc, out = invoke("query_detail.py", ["cFrameObj", "MissingFunctionName"])
    check("detail missing function reports not found", "not found" in out.lower())

    rc, out = invoke("query_detail.py", ["--functionsearch", "FrameForce"])
    check("functionsearch FrameForce matches results", rc == 0 and "FrameForce" in out)

    rc, out = invoke("query_detail.py", ["--functionsearch", "ZZZ_NONEXISTENT_FN"])
    check("functionsearch empty query reports no matches", "no matching" in out.lower())

    rc, out = invoke("query_detail.py", ["Enumeration/eItemType"])
    check("enum path Enumeration/eItemType shows Objects = 0", rc == 0 and "eItemType" in out and "Objects = 0" in out)

    rc, out = invoke("query_detail.py", ["Enumeration/eMissingEnum"])
    check("missing enum path reports not found", "not found" in out.lower())

    rc, out = invoke("query_detail.py", ["--enumsearch", "eItemType"])
    check("enumsearch eItemType lists Objects", rc == 0 and "Objects" in out)

    rc, out = invoke("query_detail.py", ["--enumsearch", "Objects"])
    check("enumsearch member Objects finds eItemType", rc == 0 and "eItemType" in out)

    rc, out = invoke("query_detail.py", ["--enumsearch", "ZZZ_NONEXISTENT_ENUM"])
    check("enumsearch missing enum reports not found", "not found" in out.lower())

    passed_count = sum(1 for _, ok, _ in checks if ok)
    total_count = len(checks)
    print(f"\nETABS API verification: {passed_count}/{total_count} passed")
    return 0 if passed_count == total_count else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
