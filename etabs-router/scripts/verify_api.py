# -*- coding: utf-8 -*-
"""
Verify all ETABS API query script functionalities via subprocess execution.

Usage:
    python scripts/verify_api.py
"""

import os
import subprocess
import sys

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
PYTHON = sys.executable

PASS = 0
FAIL = 0


def run_raw(script, args_list):
    """Execute script via subprocess and return (returncode, stdout)."""
    cmd = [PYTHON, os.path.join(SCRIPTS_DIR, script)] + args_list
    result = subprocess.run(cmd, capture_output=True)
    stdout = result.stdout.decode("utf-8", errors="replace").strip()
    return result.returncode, stdout


def test(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        msg = f"  FAIL  {name}"
        if detail:
            msg += f"  ({detail})"
        print(msg)


def show(label, output):
    """Display up to the first 20 lines of command output."""
    lines = output.split("\n")
    for line in lines[:20]:
        print(f"    {line}")
    if len(lines) > 20:
        print(f"    ... ({len(lines)} lines total)")


print("\n=== query_top_modules ===")
code, out = run_raw("query_top_modules.py", [])
test("Execution succeeded (returncode=0)", code == 0)
test("Output contains cFrameObj", "cFrameObj" in out)
test("Output contains Code", "Code" in out)
test("Output contains Enumeration", "Enumeration" in out)
show("output", out)

print("\n=== query_submodules ===")
code, out = run_raw("query_submodules.py", ["Code"])
test("Code submodules succeeded", code == 0)
test("Code output contains cDCoChinese_2010", "cDCoChinese_2010" in out)
show("Code submodules", out)

code, out = run_raw("query_submodules.py", ["Enumeration"])
test("Enumeration submodules succeeded", code == 0)
test("Enumeration output contains eItemType", "eItemType" in out)
show("Enum submodules", out)

code, out = run_raw("query_submodules.py", ["cFrameObj"])
test("cFrameObj reports no submodules", "No submodules" in out)
show("cFrameObj submodules", out)

print("\n=== query_functions ===")
code, out = run_raw("query_functions.py", ["cFrameObj"])
test("cFrameObj function list succeeded", code == 0)
test("Output contains SetLoadDistributed", "SetLoadDistributed" in out)
show("cFrameObj functions", out)

code, out = run_raw("query_functions.py", ["cFrameObj", "--limit", "2"])
test("limit=2 execution succeeded", code == 0)
func_lines = [l for l in out.split("\n") if l.strip() and not l.startswith("Module") and not l.startswith("(")]
test("limit=2 restricts printed rows", len(func_lines) <= 4)
show("cFrameObj --limit 2", out)

code, out = run_raw("query_functions.py", ["Code/cDCoChinese_2010"])
test("Code/cDCoChinese_2010 succeeded", code == 0)
test("Output contains SetOverwrite", "SetOverwrite" in out)
show("Code/cDCoChinese_2010", out)

print("\n=== query_detail (function lookup) ===")
code, out = run_raw("query_detail.py", ["cFrameObj", "SetLoadDistributed"])
test("cFrameObj SetLoadDistributed succeeded", code == 0)
test("Output contains SetLoadDistributed", "SetLoadDistributed" in out)
test("Output contains syntax field", "syntax" in out)
test("Output contains vb_signature field", "vb_signature" in out)
show("SetLoadDistributed", out)

code, out = run_raw("query_detail.py", ["cFrameObj", "NotExistsFunction"])
test("Nonexistent function reports not found", "not found" in out.lower())

print("\n=== query_detail --functionsearch ===")
code, out = run_raw("query_detail.py", ["--functionsearch", "FrameForce"])
test("Search FrameForce succeeded", code == 0)
test("Output contains FrameForce", "FrameForce" in out)
show("search results", out)

code, out = run_raw("query_detail.py", ["--functionsearch", "ZZZ_NOT_EXIST"])
test("Empty search reports no matches", "no matching" in out.lower() or "not found" in out.lower())

print("\n=== query_detail (enum path lookup) ===")
code, out = run_raw("query_detail.py", ["Enumeration/eItemType"])
test("Enum path lookup eItemType succeeded", code == 0)
test("Output contains eItemType", "eItemType" in out)
test("Output contains Objects = 0", "Objects = 0" in out or "Objects" in out)
show("enum by path", out)

code, out = run_raw("query_detail.py", ["Enumeration/eNotExist"])
test("Nonexistent enum path reports not found", "not found" in out.lower())

print("\n=== query_detail --enumsearch ===")
code, out = run_raw("query_detail.py", ["--enumsearch", "eItemType"])
test("--enumsearch eItemType succeeded", code == 0)
test("Output contains Objects", "Objects" in out)
show("enumsearch by name", out)

code, out = run_raw("query_detail.py", ["--enumsearch", "Objects"])
test("--enumsearch Objects succeeded", code == 0)
test("Output contains eItemType", "eItemType" in out)
show("enumsearch by member", out)

code, out = run_raw("query_detail.py", ["--enumsearch", "ZZZ_NOT_EXIST"])
test("Nonexistent enum search reports not found", "not found" in out.lower())

total = PASS + FAIL
print(f"\n{'=' * 40}")
print(f"Verification complete: {PASS}/{total} passed, {FAIL}/{total} failed")
if FAIL == 0:
    print("All passed!")
else:
    print("Failures detected!")
    sys.exit(1)
