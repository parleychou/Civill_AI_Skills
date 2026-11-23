---
name: abaqus
version: 1.0.5
display_name: Abaqus
display_name_en: Abaqus
description: Provides comprehensive automation for SIMULIA Abaqus finite element analysis, covering geometry modeling, nonlinear materials, meshing, contact interactions, load steps, solver submission, and ODB post-processing, backed by 18 engineering reference specifications and deterministic verification gates.
description_zh: Provides comprehensive automation for SIMULIA Abaqus finite element analysis, covering geometry modeling, nonlinear materials, meshing, contact interactions, load steps, solver submission, and ODB post-processing, backed by 18 engineering reference specifications and deterministic verification gates.
description_en: Provides comprehensive automation for SIMULIA Abaqus finite element analysis, covering geometry modeling, nonlinear materials, meshing, contact interactions, load steps, solver submission, and ODB post-processing, backed by 18 engineering reference specifications and deterministic verification gates.
license: Apache-2.0
---

# Abaqus Link

## Workflow

Connect to Abaqus -> Define the current task -> Query required APIs -> Write and execute one complete milestone -> Return results and stop.

### Step 1: Connect to Abaqus

Establish or reuse the Abaqus connection and retrieve the active release year:

```python
import json
import os
import abaqus

connection = abaqus.connect(workspace_dir=os.getcwd())
print(json.dumps(connection, ensure_ascii=False, default=str))
```

If `ok` is `false`, report the connection error and stop. Once connected, subsequent offline API queries use the detected Abaqus release year (pass `--version 2024` explicitly when running offline).

### Step 2: Define the Current Task

Identify whether the current turn covers inspection, geometry modeling, edits, meshing, step/load setup, job submission, status checking, or ODB extraction. Break complex workflows into concrete milestones and execute only the active milestone.

- For complete simulations, job submissions, or result acceptance checks, read `references/analysis-spec.md` and create or reuse a structured `analysis_spec`. Pure queries, geometry-only edits, or standalone setups that do not submit jobs or claim solver validity do not strictly require a full spec.
- `analysis_spec` must explicitly record analysis type, units, materials, geometry, steps, boundary conditions, connections, loads, mesh, outputs, and acceptance criteria. Report missing inputs and halt rather than inventing materials, units, BCs, contact settings, `nlgeom`, or allowable limits.
- Run `python scripts/validate_spec.py analysis_spec.json` once after configuring the analysis and before the first job submission; re-run only if the spec changes prior to a subsequent submission or result verification—not at every intermediate modeling step. Stop on `FAIL` or `UNSUPPORTED`; present `WARN` items with evidence to the user.
- When modifying an existing model, run a read-only inspection milestone first only if object names or state cannot be determined safely beforehand.
- When asked to operate on a named existing model that does not exist in `mdb`, report its absence instead of silently creating a new model with that name.
- Check name collisions before creating new objects so existing objects are not overwritten silently.
- Execute only the stages requested by the user—never proceed autonomously to job submission, ODB extraction, or shutting down Abaqus.

### Step 3: Query Grounded API Contracts

Before writing Abaqus Python code, list every method, attribute, and repository used by the milestone and verify them in a single bundled call via `scripts/query_api_bundle.py`:

```bash
python scripts/query_api_bundle.py --version 2024 --hint Mdb.Model --hint Model.ConstrainedSketch --hint ConstrainedSketch.rectangle --hint Model.Part --hint Part.BaseSolidExtrude --hint Part.faces --hint FaceArray.getByBoundingBox --hint Part.Set
```

- Always use `--hint Receiver.symbol` for known canonical symbols (methods, attributes, and repositories alike); do not duplicate a hinted symbol as a `--need`.
- Use `--need` only when the canonical symbol is unknown. Frame each `--need` as one atomic operation naming receiver and action, e.g., `--need "method on FaceArray that selects faces inside a bounding box"`—never combine "select faces and create set" in one need.
- Submit all `--hint` and `--need` items together in one initial bundle call; issue targeted follow-ups only when genuinely new operations arise while coding.
- Plain Python logic (key membership checks, conditionals, loops, assembling `result`) should not be submitted as `--need`.
- `VERIFIED hint` contracts may be used directly; `UNVERIFIED` hints must never enter executable code.
- Select among `--need` candidates by receiver type, purpose, and overload arguments—ranking order alone is not an automatic decision. Do not re-query a candidate whose full contract is already included in the bundle.

For single-symbol follow-up lookups via `scripts/query_api_detail.py` (never enumerate whole modules):

```bash
python scripts/query_api_detail.py --version 2024 --call Part.BaseSolidExtrude
python scripts/query_api_detail.py --version 2024 --member Part.cells
python scripts/query_api_detail.py --version 2024 --search-calls "extrude solid"
python scripts/query_api_detail.py --version 2024 --search-members "part cells"
```

- Any `receiver.name(...)` call—including array selectors such as `FaceArray.getByBoundingBox(...)`—is a callable method (`--call` / `--search-calls`), never an object member query.
- Uninvoked properties or repositories such as `Part.faces` are object members (`--member` / `--search-members`), never callable queries.
- When `scripts/query_api_bundle.py` already returned the full contract, use it directly without extra queries.
- If `--search-calls` or `--search-members` yields no canonical candidate, report that the bundled API database lacks that capability and stop rather than guessing code.
- Never write any Abaqus method, attribute, or repository into executable code unless verified in the active API database.

### Step 4: Write and Execute Scripts

Complete one milestone per `abaqus.execute` call. Express repeated entities via data structures and loops rather than splitting into many sequential execute calls.

```python
import json
import os
import abaqus

abaqus_script = r'''
from abaqus import mdb, session
from abaqusConstants import *

# Abaqus CAE Python milestone logic

# Populate `result` only when user/downstream milestone needs structured data
# result = {...}
'''

response = abaqus.execute(
    code=abaqus_script,
    timeout=120,
    workspace_dir=os.getcwd(),
)
print(json.dumps(response, ensure_ascii=False, default=str))
```

- Explicitly import `abaqusConstants` (and `abaqus`, `odbAccess`, `mesh`, etc. as needed).
- All user-visible object names passed to `name=` must satisfy official CAE naming rules rather than relying on permissive kernel dictionaries: avoid leading/trailing underscores (`_name`, `name_`) or spaces.
- Pure write milestones omit `result`; when returning data, return only minimal structured fields needed for the task.
- **Meshing exception**: always read back `getMeshControl`, generated `element.type`, and `getMeshStats` inside the same meshing script. Neither `setElementType` success nor cell face count proves structured hex generation succeeded; see `references/mesh.md`.
- Long scripts may be saved to a pure `.py` file and invoked via `abaqus.execute(file_path=..., workspace_dir=os.getcwd(), timeout=...)`.
- `timeout` bounds script execution duration only—never use it to wait for background solver runs.

### Step 5: Handle Execution Outcomes

- Judge execution success by top-level `ok`/`error` returned by `abaqus.execute`; inner `result` holds domain outputs only.
- Stop upon success—avoid extra screenshots, whole-model dumps, or redundant read-back round trips.
- Never auto-retry on failure. Inspect `error.recovery` first for actual runtime receiver types, `possible_members`, `callable_signature`, `possible_keywords`, and repository keys.
- When runtime recovery directly explains a path, key, or keyword error, report root cause and fix directly without broad DB searching. Only issue one targeted `--call`, `--member`, `--search-calls`, or `--search-members` query for the exact failed operation if contract ambiguity remains—never brute-force query variations.
- If an exception happened mid-write, inspect the affected target object once, report its state, and stop retrying blindly.

## Additional Rules

### Model State and File Safety

- Plain Python variables reset between `abaqus.execute` calls while `mdb` and `session` persist in CAE.
- Detect already-completed objects to avoid duplicate creation collisions without assuming permission to delete or overwrite.
- Confirm explicit user authorization before overwriting `.cae`/`.inp`/`.odb` files, deleting existing objects, or closing Abaqus.
- For partially stateful create scripts, track objects created in the current script and perform minimal cleanup only on clearly self-created artifacts.

### Job Submission and ODB Inspection

- Before submitting, run a read-only inspection call via `python scripts/inspect_model.py --model MODEL` to verify repositories, material/section assignments, steps, and non-empty Set/Surface counts against `analysis_spec`; halt if any selection is empty or missing.
- Submission milestone only calls `job.submit()`, returns `job_name`/`status`/`odb_path`, and stops immediately.
- Use `python scripts/inspect_model.py --job JOB` in a later turn for a single non-polling status snapshot and `.sta`/`.msg`/`.dat`/`.log` tail diagnostics; stop if not `COMPLETED`.
- Open ODBs only after confirming `job.status == COMPLETED`.
- Once completed, run `python scripts/inspect_model.py --job JOB --odb PATH` to inventory actual steps, frames, field outputs, components, invariants, and history outputs before scripting extraction.
- Whenever design acceptance or result validity is claimed, read `references/result-evidence-gates.md`, populate `result_evidence`, and run `python scripts/evaluate_evidence.py analysis_spec.json result_evidence.json`. Never equate solver `COMPLETED` with verified physics without passing the gates.
- Never call `job.waitForCompletion()` or poll job status in a loop inside chat scripts.

### Unit Conventions

Abaqus stores no internal unit system; all numeric quantities must be mutually consistent.

- For pure geometry without explicit units, interpret lengths in millimeters (`mm`) without asking `N-mm` vs. `kN-mm`.
- Preserve existing unit conventions when modifying an existing engineering model.
- When starting a new simulation involving materials, density, loads, time, or thermal constants with incomplete unit info, confirm a full self-consistent unit system with the user first.
- State the active unit system in the final summary without claiming Abaqus has a built-in unit selector.

### On-Demand Reference Guides

Load only the specific reference file required for the active milestone rather than bulk-reading `references/`:

- Geometry creation, CAD import, Sets/Surfaces: `references/geometry.md`
- Materials, sections, and assignments: `references/material.md`
- Boundary conditions and rigid-body restraint: `references/bc.md`
- Forces, pressures, gravity, and prescribed displacements: `references/load.md`
- Step classes, `nlgeom`, and incrementation controls: `references/step.md`
- Element types, seeding, and mesh controls: `references/mesh.md`
- End-to-end static workflow: `references/static-analysis.md`
- End-to-end modal extraction workflow: `references/modal-analysis.md`
- Contact pairs, general contact, clearance, and contact outputs: `references/contact-analysis.md`
- Implicit/explicit dynamics, initial velocity, mass scaling, and energy: `references/dynamic-analysis.md`
- Steady/transient heat transfer, thermal BCs, elements, and units: `references/thermal-analysis.md`
- Sequential and fully coupled thermal-stress workflows: `references/coupled-analysis.md`
- Field/history output planning, sampling, and averaging: `references/output-requests.md`
- ODB steps, frames, regions, invariants, and provenance extraction: `references/odb-results.md`
- `analysis_spec` fields, constraints, normalization, and validation: `references/analysis-spec.md`
- Read-only `mdb`, job log, and ODB inventory inspector: `references/inspectors.md`
- Equilibrium, energy, contact, singularity, and convergence gates: `references/result-evidence-gates.md`
- Startup, connection, API, and solver convergence troubleshooting: `references/troubleshooting.md`

Read only the needed reference file when handling a specialized modeling stage, and verify every API symbol against the active bundled Abaqus API database (`scripts/query_api_bundle.py` / `scripts/query_api_detail.py`).
