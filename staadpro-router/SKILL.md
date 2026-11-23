---
name: staadpro
version: 1.0.5
display_name: STAADPro
display_name_en: STAADPro
description: Automates Bentley STAAD.Pro via the official openstaadpy library for spatial structural finite-element modeling, load combinations, solver execution, result extraction, and steel code design checks, equipped with an offline 39-module, 708-function OpenSTAAD API database.
description_zh: Automates Bentley STAAD.Pro via the official openstaadpy library for spatial structural finite-element modeling, load combinations, solver execution, result extraction, and steel code design checks, equipped with an offline 39-module, 708-function OpenSTAAD API database.
description_en: Automates Bentley STAAD.Pro via the official openstaadpy library for spatial structural finite-element modeling, load combinations, solver execution, result extraction, and steel code design checks, equipped with an offline 39-module, 708-function OpenSTAAD API database.
license: Apache-2.0
---

# STAAD.Pro Automation Guide (OpenSTAAD)

Drive Bentley STAAD.Pro through the official `openstaadpy` Python wrapper for structural modeling, solver runs, result queries, and tabular data interaction. All 708 APIs are indexed in `references/openstaad_api.db` and queried via `scripts/`.

## 1. Connecting to STAAD.Pro (Mandatory Rules)

`os_analytical.connect()` attaches to the **currently active** STAAD.Pro model and returns a session handle:

```python
from openstaadpy import os_analytical

s = os_analytical.connect()   # Attach to active STAAD.Pro model
print(s.GetSTAADFile())       # Print active .std path to verify target model
```

Key connection constraints:
- **Running Instance Required**: STAAD.Pro must already be running with an open model. `connect()` only attaches to a live instance and never launches STAAD.Pro or opens `.std` files automatically. If connection fails with `OsErrorBase("StaadPro Application not found!! ERROR with COM")`, stop execution and instruct the user to open STAAD.Pro and the model first.
- **Save In-Place Only**: Always save with `s.SaveModel(True)`. Do not "Save As" to a different directory or move the `.std` file away from its working project folder, or companion files and result links will break.
- **Target Specific Open Model**: When multiple `.std` models are open, pass the exact open path: `s = os_analytical.connect(r"C:\path\to\model.std")`. Create one session handle per open model if controlling multiple models simultaneously.
- **Session Persistence**: Reuse session variable `s` across calls within the persistent execution environment.
- **Object Hierarchy Grouping**: Session-level APIs attach directly to `s` (`Session/File (Root)`). All other functions hang beneath nine child namespaces: `s.Geometry`, `s.Property`, `s.Load`, `s.Support`, `s.Output`, `s.Command`, `s.Design`, `s.Table`, and `s.View`. The prefix before the colon in the module name identifies the entry object (e.g., `Property: Materials` calls `s.Property.X()`). Follow the exact `syntax` field printed by `scripts/query_detail.py`.

## 2. Progressive OpenSTAAD API Discovery

**Never write unverified API signatures from memory.** Always look up exact function names, arguments, and return formats before scripting.

Helper scripts in `scripts/`:
- `scripts/query_top_modules.py`: List all 39 API modules and short keys.
- `scripts/query_functions.py`: List functions within a module.
- `scripts/query_detail.py`: Inspect full function syntax, parameter tables, return values, and Python examples.
- `scripts/code_tables.py` & `scripts/staad_frame.py`: Unit/direction/load-type code mappings and offline-verifiable portal frame workflow (`python scripts/staad_frame.py` for self-check, `--run` on live STAAD.Pro).

### Step 1: List and Identify Modules

```bash
python scripts/query_top_modules.py
```

39-Module Overview (both full module names and short names are accepted):

| Module (Short Name) | Purpose |
|---|---|
| Session/File (Root) `session-file-root` | Session operations: open/save `.std`, **unit settings**, project info, **run solver & check status** (direct on `s`) |
| Geometry: Node `geometry_node` | Joints: create, delete, query coordinates, merge, selection |
| Geometry: Member `geometry_member` | Frame members: create, delete, split/merge/intersect, renumber, end nodes, selection |
| Geometry: Plate `geometry_plate` | Plate/shell elements: 3/4-node plates, area queries, selection |
| Geometry: Solid `geometry_solid` | 8-node solid elements: create, query, selection |
| Geometry: Group `geometry_group` | Named groups for joints, members, plates, and solids |
| Geometry: Physical Member `geometry_physical-member` | Physical members grouping multi-segment analytical beams |
| Geometry: Parametric Surface `geometry_parametric-surface` | Parametric surfaces and mesh generation |
| Geometry: Misc `geometry_misc` | Miscellaneous geometry: `IsZUp`, translational repeat, duplicate checks |
| Load: Cases & Combinations `load_cases-combinations` | **Primary load cases & combinations**: create cases, activate, then add loads & factors |
| Load: Nodal `load_nodal` | Nodal forces and enforced support displacements |
| Load: Member Loads `load_member-loads` | Member UDL, concentrated, trapezoidal, linear, temperature, strain, and moment loads |
| Load: Plate Loads `load_plate-loads` | Plate pressure, hydrostatic, trapezoidal, and point loads |
| Load: Self-weight & Floor `load_self-weight-floor` | **Self-weight** and floor/area distribution loads |
| Load: Wind `load_wind` | Wind load definitions, intensities, exposure, and application |
| Load: Seismic `load_seismic` | Seismic load definitions, weight sources, and lateral generation |
| Load: Spectrum & Direct Analysis `load_spectrum-direct-analysis` | Response spectrum, notional loads, direct analysis parameters |
| Load: Reference Loads `load_reference-loads` | Reference load definition and query |
| Load: Lists & Envelopes `load_lists-envelopes` | Load lists and load envelopes |
| Property: Standard Table Sections `property_standard-table-sections` | Steel table catalog sections, country codes, and **local enumeration** (`GetProfileSectionNameList` without running STAAD) |
| Property: Prismatic & Tapered `property_prismatic-tapered` | Prismatic (`A`, `Iy`, `Iz`, ...) and tapered custom profiles |
| Property: UPT User Tables `property_upt-user-tables` | User Provided Table (UPT) sections |
| Property: Assign & Query Sections `property_assign-query-sections` | Section assignments, beta angles, and property retrieval |
| Property: Materials `property_materials` | Isotropic/orthotropic materials (`E`, density, Poisson ratio) |
| Property: Member Specs `property_member-specs` | End releases, partial releases, truss/tension-only/compression-only/cable, offsets, inactive, control-dependent |
| Property: Plate Thickness & Element Specs `property_plate-thickness-element-specs` | Plate thickness, plane-stress/ignore-inplane/node release, offsets |
| Property: Fireproofing `property_fireproofing` | Fireproofing self-weight specs without altering stiffness |
| Property: Custom Attributes `property_custom-attributes` | User attributes and labels on members/plates |
| Support `support` | Fixed, pinned, custom releases, inclined, and elastic mat/foundation springs |
| Output: Units & Status `output_units-status` | Output units and result availability checks |
| Output: Node & Support Results `output_node-support-results` | Nodal displacements, **support reactions**, static check, base pressures (post-analysis only) |
| Output: Member Results `output_member-results` | Member end forces, section forces, displacements, stresses |
| Output: Plate & Solid Results `output_plate-solid-results` | Plate moments/shears, Von Mises stresses, wood-armer / solid stresses |
| Output: Dynamic & Buckling `output_dynamic-buckling` | Natural frequencies, mode shapes, mass participation, buckling factors |
| Output: Steel Design Results `output_steel-design-results` | Steel design code ratios, governing clauses, and parameters |
| Command `command` | Solver commands (`PerformAnalysis`, P-Delta, buckling, cable), steel design commands, story drift |
| Design `design` | Design briefs, groups, and parameters |
| Table `table` | Custom reports and table cell read/write |
| View `view` | Wireframe/Full-Section switching, result diagrams, hide/show, zoom, group selection, screenshot export |

### Step 2: List Functions in a Module

```bash
python scripts/query_functions.py geometry_node
python scripts/query_functions.py "Load: Member Loads" --limit 20
```

### Step 3: Inspect Detailed Signatures & Code Tables

```bash
python scripts/query_detail.py CreatePlateThicknessProperty
python scripts/query_detail.py geometry_node GetNodeCount
python scripts/query_detail.py --search reaction
```

Returns exact Python syntax, parameter lists, country/direction code tables, return types, and examples.

## 3. Calling Conventions & Error Handling

`openstaadpy` handles COM marshaling internally—do **not** wrap arguments with `VARIANT` helpers:
- **Native Python Inputs**: Pass `int`, `float`, or native Python lists of IDs `[1, 2, 3]`.
- **Native Python Outputs**: Methods return native `list`, `tuple`, `int`, `float`, `str`, or `dict`.
- **Exact PascalCase Naming**: Match database function casing strictly and copy the call path directly from `syntax`.
- **Typed Exceptions**: Negative COM error codes convert into `OsErrorBase` subclasses (`OsNodeNotFound`, `OsInvalidArgument`, `OsGroupAlreadyExists` in `openstaadpy.os_analytical.oserrors`); `comtypes.COMError` may still occur on version mismatches. Wrap batch loops with `except (OsErrorBase, COMError)` and log failing member/case IDs.
- **Multiple Matches**: Functions sharing a name across modules are listed together by `query_detail.py <func>`—verify the module owner before calling.

## 4. Units & Up-Axis Rules (Critical)

All numerical inputs/outputs use the **currently active input units** silently—wrong units yield physically wrong numbers without throwing exceptions:

```python
s.GetBaseUnit()               # 'English' or 'Metric'
s.GetInputUnitForLength()     # 'Meter' / 'MilliMeter' / 'Feet' ...
s.GetInputUnitForForce()      # 'KiloNewton' / 'Kilopound' ...
s.Geometry.IsZUp()            # True = Z-up, False = Y-up
```

**Important (`BaseUnit` vs `InputUnit`)**: When `BaseUnit` (`English` vs `Metric`) disagrees with `InputUnitForLength`/`Force`, material constants (`E`, density), coordinates, and loads can scale erratically. `BaseUnit` cannot be changed via API—instruct the user to close the model, set `Base Unit` to `Metric`/`English` in STAAD.Pro Configuration, and reopen.

- **Check Both Before Modeling/Loading/Reading**: Run the four queries above first.
- **Gravity / Vertical Axis Consistency**: When `IsZUp()` is `True`, vertical coordinates use Z and self-weight uses direction `3`; when `False`, vertical coordinates use Y and self-weight uses direction `2`.
- **Switching Input Units**: Use `s.SetInputUnits(lengthUnit, forceUnit)` (codes `0–7`; see `scripts/code_tables.py` or `scripts/query_detail.py SetInputUnits`; e.g., `(4, 5)` = meters + kilonewtons).

## 5. Standard Modeling-to-Results Pipeline

Consult `references/common_examples.md` for copy-ready patterns following this exact sequence:

```text
Connect -> Verify Units & Up-Axis -> Check Existing Catalogs (Materials/Sections/Cases)
  -> Geometry (AddNode -> AddBeam/AddPlate) -> Sections/Materials & Releases -> Supports
  -> Load Cases (Create -> SetLoadActive -> Add Loads -> Combinations)
  -> Command.PerformAnalysis(0) -> SaveModel(True) -> AnalyzeEx(1, 0, 1) -> Check Status -> Read Output
```

Key safeguards:
1. **Check Before Creating**: Reusing existing names/numbers overwrites silently or fails late during solve (`DENSITY NOT PROVIDED`). Enumerate existing materials (`GetIsotropicMaterialCount`/`Properties`), sections (`GetSectionPropertyList`/`Name`), and load cases (`GetPrimaryLoadCaseNumbers`) first.
2. **Use Auto-Numbering (`AddNode`/`AddBeam`/`AddPlate`/`AddSolid`)**: Members, plates, and solids share one ID space; always capture the auto-assigned return ID rather than guessing IDs.
3. **Always Call `Command.PerformAnalysis(0)` After All Loads & Combos**: `AnalyzeEx` starts the solver only; omitting `PerformAnalysis(0)` triggers `FINISH COMMAND IN LOAD DATA ... ANALYSIS COMMAND MISSING`. Before re-running after model edits, clear old commands with `s.Command.DeleteAllAnalysisCommands()`.
4. **Silent Solver Invocation**: Call `s.AnalyzeEx(1, 0, 1)` (`silentMode=1`, `hiddenMode=0`, `waitTillComplete=1`), follow with `while s.IsAnalyzing(): pass`, and check `s.GetAnalysisStatus()['ReturnValue'] in (2, 3)`. On error (`4`), parse `*** ERROR MESSAGE ***` inside the `.ANL` file next to the `.std` model.

## 6. Operational Precautions

1. **Non-Interactive Only**: Never trigger modal dialogs; save using `s.SaveModel(True)`.
2. **Honor User Preselection by Reading Only**: Call `s.Geometry.GetSelectedBeams()` / `GetSelectedNodes()` non-blockingly; if empty, ask the user to select objects in STAAD.Pro first.
3. **Batch Across COM**: Fetch lists once (`GetNodeList()`, `GetBeamList()`) and pass ID lists to assignment APIs (`AssignBeamProperty`, `AddNodalLoad`).
4. **Always Save Before Exit or Analysis**: Changes remain uncommitted until `s.SaveModel(True)`.
5. **Absolute Workspace Output Paths**: STAAD.Pro runs in its own working process; construct full output paths (`os.path.join(os.getcwd(), "results.csv")`).
6. **Never Edit `.std` Text Directly Unless Explicitly Instructed**: Incorrect text edits corrupt the model. Only when explicitly directed, follow: `SaveModel(True)` -> `CloseSTAADFile()` -> `time.sleep(2)` -> edit UTF-8 -> `os_analytical.connect()` -> `OpenSTAADFile()` -> verify loaded cases.
