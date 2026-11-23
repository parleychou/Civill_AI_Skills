# Read-Only Model, Job, and ODB Inspector

When verifying live state inside Abaqus, run a single read-only inspection call instead of letting the LLM guess repository paths or ODB fields piecemeal. The inspector never mutates models, waits on jobs, removes `.lck` files, or overwrites artifacts.

```bash
python scripts/inspect_model.py --workspace-dir "D:/work" --model "Model-1" --job "Job-1" --odb "Job-1.odb"
```

All target flags are optional: omitting `--model` or `--job` lists available names; omitting `--odb` skips opening any ODB. Relative `--odb` paths resolve against `--workspace-dir`. Only pass `--odb` in conversational workflows after confirming `job.status == COMPLETED`.

## Returned Inventory

- `model.available_models`: Model names present in `mdb`.
- `model.repositories`: Names, types, and `createStepName` across materials, sections, steps, BCs, loads, interactions, constraints, and output requests.
- `model.parts` / `model.root_assembly`: Geometric and mesh entity counts, plus `vertices`/`edges`/`faces`/`cells`/`nodes`/`elements` counts for every Set and Surface so empty regions cannot slip silently into a job.
- `model.parts.items.<part>.mesh`: Per-Cell/Face active mesh control combinations, actual generated `element.type` counts, and `MeshStats` shape tallies. Catches silent discrepancies (such as assigning a `C3D8R` slot while still meshing as `TET + FREE` tetrahedra) without misusing face counts as proof.
- `job.job_status`: Point-in-time snapshot of job status (never polls).
- `job.messages`: Tail of current job message records.
- `job.diagnostic_files`: Bounded tails and `ERROR`/`WARNING`/`FATAL`/`ABORT`/`TERMINAT` lines from `.sta`, `.msg`, `.dat`, `.log` inside `--workspace-dir`. Never reads or removes `.lck`.
- `odb.diagnostic_data`: Recorded terminal state and analysis error/warning counts inside the ODB (if exposed by that release).
- `odb.steps`: Per-step frame counts, first/last frame metadata, aggregated field outputs (`componentLabels`, `validInvariants`, `positions`), and history regions/outputs.
- `odb.root_assembly`: Instance node/element counts plus node sets, element sets, and surface names.

## Boundaries & Caveats

- Top-level `ok` indicates only that the inspector ran without bridge error; inspect inner `result.status` and sub-statuses (`PARTIAL` usually means a requested model, job, or ODB was absent).
- `truncated: true` means `--max-items` or `--max-log-lines` was hit and more entries exist in the model/file.
- `mesh.element_types.truncated: true` means only the initial scan window of elements was tallied; do not claim whole-part element uniformity when truncated.
- Non-empty Set/Surface counts confirm entities exist, not orientation, normal sign, or loading sense—cross-check against `analysis_spec`.
- Confirm ODB field names, `validInvariants`, and `positions` from inspector output before coding extraction scripts; never assume `S` carries `MISES` or that all frames share identical fields.
