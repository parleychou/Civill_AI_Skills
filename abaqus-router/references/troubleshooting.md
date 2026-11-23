# Abaqus Troubleshooting Guide

## Connection & Runtime Errors

| Error | Likely Cause | Resolution |
|---|---|---|
| "Abaqus installation not found" | Abaqus missing or absent from `PATH` | Install Abaqus or set `ABAQUS_COMMAND` environment variable |
| Launch / license connection failed | Install path, license server, or daemon issue | Preserve original error; inspect root cause rather than retrying launch repeatedly |
| Running Abaqus/CAE detected | Session cannot select target instance | Close unneeded CAE instances and retry |
| "request did not complete" | Request timed out | Record `request_id`; inspect model state before re-running mutating scripts |

## Common Python API Errors

### `KeyError` — Missing Repository Key

```text
KeyError: 'badKey'
```
-> Check key casing and spelling against available keys reported in `error.recovery`.

### `AttributeError` — Invalid Member or Method

```text
AttributeError: 'Material' object has no attribute 'Elestic'
```
-> Read object type and `possible_members` from `error.recovery`. If you already know the symbol, check it exactly with `query_api_detail.py --call` or `--member`; otherwise run a single atomic `--need` query and select only from grounded candidates.

### `NameError` — Missing Constants Import

```text
NameError: name 'THREE_D' is not defined
```
-> Add `from abaqusConstants import *` inside the Abaqus Python script.

### `TypeError` — Wrong Signature / Keyword

```text
TypeError: unexpected keyword argument 'E'
```
-> Stop guessing keywords immediately. Inspect `callable_signature` and `possible_keywords` in `error.recovery`, or query exact overloads via `python scripts/query_api_detail.py --call Receiver.method`.

## Solver Convergence Failures

| Symptom | Possible Cause | Resolution |
|---|---|---|
| Too many increment attempts | Initial step too large or strong nonlinearity | Decrease `initialInc`, raise `maxNumInc` |
| Numerical singularity | Underconstrained rigid-body modes | Add missing supports; inspect unconnected components |
| Negative eigenvalues | Local instability or insufficient restraint | Review BCs/constraints; add stabilization if physical |
| Excessive local plastic strain | Coarse mesh or overly large load step | Refine local mesh; ramp load cleanly |

## Common Modeling Mistakes

| Mistake | Fix |
|---|---|
| Missing section assignment | `part.SectionAssignment(region=..., sectionName=...)` |
| Missing density (modal/dynamic) | `mat.Density(table=((7.85e-9,),))` |
| Job submitted before creation | Create with `mdb.Job(name=..., model=...)` first |
| ODB lacks frames after submission | Job is still `SUBMITTED`/`RUNNING` or failed; check status in one separate call, open ODB only when `COMPLETED`, inspect `.dat/.msg/.sta` on abort |
| Unit system mismatch | Abaqus has no built-in unit switch; enforce explicit consistent units across geometry, `E`, `rho`, gravity, and loads |
| Hardcoded coordinates | Use named Sets (`part.sets['MySet']`) via `getByBoundingBox` instead of brittle `findAt((x,y,z))` |

## Debugging Principles

1. **Errors are not API documentation**: Diagnostics locate failure only; always verify method names, argument counts, and types against the bundled API SQLite DB.
2. **Work in observable milestones**: Break complex builds into milestones; inspect existing models first using `scripts/inspect_model.py`.
3. **Fetch grounded context before scripting**: Send all milestone writes, queries, and diagnostics together to `scripts/query_api_bundle.py`; database contracts do not prove geometry/region choices or solver physics, so keep steps verifiable.
4. **Stop guessing on API exceptions**: On `KeyError`, `AttributeError`, or `TypeError`, inspect runtime recovery data first, run at most one targeted symbol lookup (`query_api_detail.py`) if needed, and never brute-force retry guessed signatures.
