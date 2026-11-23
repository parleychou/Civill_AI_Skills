---
name: etabs
version: 1.0.5
display_name: ETABS
display_name_en: ETABS
description: Drives CSI ETABS via COM automation for structural modeling, property assignment, load combinations, finite element analysis, internal force/displacement extraction, and code design checks, equipped with a progressive ETABS Open API lookup engine across 68 modules and 1,376 documented functions.
description_zh: Drives CSI ETABS via COM automation for structural modeling, property assignment, load combinations, finite element analysis, internal force/displacement extraction, and code design checks, equipped with a progressive ETABS Open API lookup engine across 68 modules and 1,376 documented functions.
description_en: Drives CSI ETABS via COM automation for structural modeling, property assignment, load combinations, finite element analysis, internal force/displacement extraction, and code design checks, equipped with a progressive ETABS Open API lookup engine across 68 modules and 1,376 documented functions.
license: Apache-2.0
---

# ETABS Structural Analysis & Design Automation Guide

## Typical Workflow

1. Run progressive API lookup to confirm exact ETABS API signatures.
2. Connect to or launch ETABS, then execute geometry modeling, loading, solver execution, result extraction, and design checks via Python `comtypes`.

Helper scripts in `scripts/`:
- `scripts/query_top_modules.py`: List top-level API module categories.
- `scripts/query_submodules.py`: List submodules under `Code` or `Enumeration`.
- `scripts/query_functions.py`: List functions directly belonging to a module.
- `scripts/query_detail.py`: Retrieve full VB/COM signatures, parameters, remarks, and enumeration values.
- `scripts/unit_table.py` & `scripts/portal_frame.py`: Unit constant mappings and standalone-checked concrete portal frame workflow.
- `scripts/verify_api.py` & `scripts/verify_connection.py`: Automated API lookup regression suite and COM connection check.

## Progressive API Lookup

**Important**: Always narrow down hierarchically—never guess signatures or dump the entire database at once.

### Step 1: Identify Top-Level Module Category

Determine the responsible top-level module from the overview table below:

| Module | Description | Typical Scope |
|---|---|---|
| **cFile** | File Operations | Create, open, and save `.edb` model files |
| **cAnalyze** | Solver Execution | Run analysis, set active DOFs, inspect solver status |
| **cAnalysisResults** | Result Extraction | Joint displacements, story drifts, frame forces, stresses, base reactions |
| **cFrameObj** | Frame Objects | Create/modify beams, columns, braces, and frame loads |
| **cAreaObj** | Area/Shell Objects | Create/modify walls, slabs, decks, and area loads |
| **cPointObj** | Point Objects | Joint coordinates, boundary restraints, point loads |
| **cLinkObj** | Link Elements | Create/modify link/isolator/damper elements |
| **cTendonObj** | Tendon Objects | Prestressing tendon geometry and loads |
| **cPropFrame** | Frame Sections | Rectangular, steel catalog, concrete, and Section Designer frame properties |
| **cPropArea** | Area Sections | Wall/slab/deck shell section properties and modifiers |
| **cPropAreaSpring** | Area Springs | Area soil/foundation spring property definitions |
| **cPropLineSpring** | Line Springs | Line spring property definitions |
| **cPropPointSpring** | Point Springs | Point spring property definitions |
| **cPropMaterial** | Material Properties | Steel, concrete, rebar, and orthotropic material properties |
| **cPropLink** | Link Properties | Nonlinear/linear link property definitions |
| **cPropRebar** | Rebar Properties | Rebar bar size definitions |
| **cPropTendon** | Tendon Properties | Prestressing tendon material and section properties |
| **cLoadPatterns** | Load Patterns | Define dead, live, wind, seismic, and custom load patterns |
| **cLoadCases** | Load Cases | Configure static, modal, response spectrum, and time-history cases |
| **cCombo** | Load Combinations | Define strength and serviceability design combinations |
| **cDesignSteel** | Steel Design | Steel frame code checks and overwrites |
| **cDesignConcrete** | Concrete Design | Concrete frame code checks and overwrites |
| **cDesignConcreteSlab** | Concrete Slab Design | Reinforced concrete slab design |
| **cDesignCompositeBeam** | Composite Beam Design | Composite steel beam design and checks |
| **cDesignCompositeColumn** | Composite Column Design | Composite column design and checks |
| **cDesignShearWall** | Shear Wall Design | Shear wall pier/spandrel design and checks |
| **cDesignStrip** | Design Strips | Slab design strip operations |
| **cDesignForces** | Design Forces | Target design force retrieval |
| **cDesignResults** | Design Results | Summary/detailed code check outputs |
| **cDetailing** | Detailing | Concrete detailing configuration |
| **cSelect** | Selection | Programmatic object selection and deselection |
| **cStory** | Story Definitions | Story elevations, names, and splice levels |
| **cTower** | Tower Definitions | Multi-tower definitions |
| **cGridSys** | Grid Systems | Coordinate grid origin and rotation systems |
| **cGroup** | Groups | Object group creation and membership |
| **cConstraint** | Constraints | Diaphragms, body, rod, and equal constraints |
| **cDiaphragm** | Diaphragms | Floor diaphragm assignments |
| **cDatabaseTables** | Database Tables | Bulk tabular model reading, grid line editing, and table imports |
| **cPierLabel** | Pier Labels | Shear wall pier label definitions |
| **cSpandrelLabel** | Spandrel Labels | Shear wall spandrel label definitions |
| **cSapModel** | Root Model Object | Global units, initialization, model filename, root accessors |
| **cAreaElm** | Area Elements | Meshed finite-element area operations |
| **cPointElm** | Point Elements | Meshed finite-element joint operations |
| **cLineElm** | Line Elements | Meshed finite-element line operations |
| **cHelper** | Helper Object | Instantiate `ETABSv1.Helper` and attach/launch ETABS |
| **cOAPI** | Root API Interface | Top-level ETABS COM application object |
| **cOptions** | Options | Application preferences and tolerance settings |
| **cView** | View Operations | Window view control and screen refresh |
| **cAutoSeismic** | Auto Seismic | Automated lateral seismic load generation |
| **cFunction** | Functions | Response spectrum and time-history function management |
| **cFunctionRS** | Response Spectrum | Response spectrum curve definitions |
| **cGenDispl** | Generalized Displ | Generalized displacement tracking |
| **cEditFrame** | Edit Frame | Divide, join, extrude, and modify frame geometry |
| **cEditGeneral** | General Edit | Undo, redo, move, replicate, and delete |
| **cCaseStaticLinear** | Linear Static | Linear static load case settings |
| **cCaseStaticNonlinear** | Nonlinear Static | Nonlinear static pushover/staged setup |
| **cCaseStaticNonlinearStaged** | Staged Construction | Staged construction nonlinear static cases |
| **cCaseDirectHistoryLinear** | Linear Direct History | Direct integration linear time history |
| **cCaseDirectHistoryNonlinear** | Nonlinear Direct History | Direct integration nonlinear time history |
| **cCaseModalEigen** | Eigen Modal | Eigenvalue modal analysis parameters |
| **cCaseModalRitz** | Ritz Modal | Ritz vector modal analysis parameters |
| **cCaseModalHistoryLinear** | Linear Modal History | Linear modal time history |
| **cCaseModalHistoryNonlinear** | Nonlinear Modal History | Nonlinear modal time history |
| **cCaseResponseSpectrum** | Response Spectrum Case | Modal response spectrum load case configuration |
| **cCaseHyperStatic** | Hyperstatic Case | Hyperstatic load case setup |
| **cDConcreteShellDesignRequest** | Concrete Shell Request | Concrete shell design configuration |
| **cPluginCallback** | Plugin Callback | ETABS plugin callback interface |
| **cPluginContract** | Plugin Contract | ETABS plugin host contract |
| **Code** | Design Codes | National design code sub-interfaces (e.g., `Code/cDCoChinese_2010`) |
| **Enumeration** | Enumerations | All ETABS API enum constants and integer values |

List all top-level modules:
```bash
python scripts/query_top_modules.py
```

**Note**: `Code` and `Enumeration` contain submodules rather than direct functions; query their submodules in Step 2.

### Step 2: List Submodules (`Code` and `Enumeration`)

Only `Code` and `Enumeration` contain submodules:
```bash
python scripts/query_submodules.py "Code"
python scripts/query_submodules.py "Enumeration"
```

### Step 3: List Functions in a Module

List all functions belonging to a module:
```bash
python scripts/query_functions.py cFrameObj --limit 30
```
If inspecting an enumeration path such as `Enumeration/eItemType`, skip directly to Step 5.

### Step 4: Retrieve Function Details

Functions with the same name may appear across multiple ETABS interfaces. Always specify **module path + function name** when known:

```bash
# Exact lookup (recommended)
python scripts/query_detail.py cFrameObj SetLoadDistributed

# Keyword search across all modules when module is uncertain
python scripts/query_detail.py --functionsearch FrameForce
```

### Step 5: Retrieve Enumeration Constants

```bash
# Lookup by enumeration module path
python scripts/query_detail.py "Enumeration/eShellType"

# Lookup by enum name or member name
python scripts/query_detail.py --enumsearch eItemType
python scripts/query_detail.py --enumsearch Objects
```

## Key Execution Rules

### 1. Always Prefer Attaching to Running ETABS Instances

Call `comtypes.CoInitialize()` before instantiating COM objects. Check `helper.GetObject(...)` first (`GetObject` returns `None` rather than throwing when ETABS is closed); ask the user before launching a new process unless explicitly instructed:

```python
import comtypes.client
import comtypes.gen

comtypes.CoInitialize()
helper = comtypes.client.CreateObject("ETABSv1.Helper")
helper = helper.QueryInterface(comtypes.gen.ETABSv1.cHelper)

# 1) Try attaching to active ETABS instance
EtabsObject = helper.GetObject("CSI.ETABS.API.ETABSObject")
if EtabsObject is None:
    # 2) Launch only with user authorization
    EtabsObject = helper.CreateObjectProgID("CSI.ETABS.API.ETABSObject")
    EtabsObject.ApplicationStart()

SapModel = EtabsObject.SapModel
```

### 2. Verify and Align Unit Systems

- Call `SapModel.GetPresentUnits()` before reading or creating model entities.
- Use `N_mm_C = 9` (Newtons, millimeters, Celsius) for newly created metric structural models unless specified otherwise.
- When opening an existing model, honor its active unit system or convert inputs carefully.

```python
lb_in_F = 1    # lb, in, F
lb_ft_F = 2    # lb, ft, F
kip_in_F = 3   # kip, in, F
kip_ft_F = 4   # kip, ft, F
kN_mm_C = 5    # kN, mm, C
kN_m_C = 6     # kN, m, C
kgf_mm_C = 7   # kgf, mm, C
kgf_m_C = 8    # kgf, m, C
N_mm_C = 9     # N, mm, C
N_m_C = 10     # N, m, C
Ton_mm_C = 11  # Ton, mm, C
Ton_m_C = 12   # Ton, m, C
kN_cm_C = 13   # kN, cm, C
kgf_cm_C = 14  # kgf, cm, C
N_cm_C = 15    # N, cm, C
Ton_cm_C = 16  # Ton, cm, C
SapModel.SetPresentUnits(N_mm_C)
```

**Unit Pitfall**: In metric unit sets, `cFile.NewGridOnly` interprets bay spacings and story heights strictly in meters (`m`); in US customary units, in feet (`ft`). Convert coordinates accordingly.

### 3. Saving Models Before Analysis

Verify the current path using `SapModel.GetModelFilename(True)`. If it returns `'(Untitled)'`, ask the user for a target save directory or save `.edb` into a dedicated workspace subfolder. Always execute `SapModel.File.Save(filepath)` prior to `Analyze.RunAnalysis()`, or solver output extraction may fail.

## VB to Python COM Conversion Rules (`ByRef` & Tuple Unpacking)

API signatures in `references/etabs_api.db` come from CSI's Visual Basic documentation. Python COM (`comtypes`) follows strict `ByRef` marshaling mechanics.

### Mandatory Pre-Call Checklist

Before writing any COM call:
1. Run `python scripts/query_detail.py <module> <function>` to inspect `vb_signature`.
2. Count every `ByRef` parameter—pass a dummy placeholder of matching type in the call and capture it in the returned tuple. **COM methods return `(ByRefOutput1, ByRefOutput2, ..., ret_code)` rather than a single integer `ret_code`!**
3. Never omit non-`Optional` array or string placeholders (`[]` or `' '`).
4. Recognize input arrays marked `ByRef`: in `cDatabaseTables`, arrays such as `FieldsKeysIncluded` and `TableData` are marked `ByRef` in VB because VB passes arrays by reference, yet semantically they are inputs and do **not** appear in the output tuple.

### Parameter Placeholder Mapping

| VB Signature Type | Python Input Argument | Unpacked Output | Example |
|---|---|---|---|
| `ByVal String` | `'value'` | — | `AddByCoord(..., 'BEAM1', ...)` |
| `ByVal Double` | `3.14` | — | `SetLoadDistributed(..., 1.5, ...)` |
| `ByRef String` | `' '` | `str` in return tuple | `GetPoints(name, ' ', ' ')` |
| `ByRef Double` | `0.0` | `float` in return tuple | `GetCoordCartesian(pt, 0, 0, 0)` |
| `ByRef Long` | `0` | `int` in return tuple | `GetSelected(0, [], [])` |
| `ByRef Array` | `[]` | `tuple`/`list` in return tuple | `GetSelected(0, [], [])` |

### `GetSelected` Tuple Unpacking Example

```vb
Function GetSelected(ByRef NumberItems As Long, ByRef ObjectType() As Long, ByRef ObjectName() As String) As Long
```

```python
# Pass placeholders (0, [], []), unpack (NumberItems, ObjectType, ObjectName, ret)
num_items, obj_types, obj_names, ret_code = SapModel.SelectObj.GetSelected(0, [], [])
```

Always check `ret_code == 0` (success) vs nonzero (ETABS operational failure).

### `cDatabaseTables` Best Practices

- **Stories**: Always use `cStory.SetStories_2` rather than `cDatabaseTables`.
- **Grid Lines**: `cGridSys` only sets origins/rotations (`SetGridSys`); programmatic grid line creation must go through `cDatabaseTables`.
- **Inspect Schema First**: Call `GetAllTables` and `GetAllFieldsInTable` to discover exact `TableKey` and `FieldKey` names—never guess keys.
- **Prefer `SetTableForEditingArray` over CSV**: Array mode uses locale-independent `FieldKey` identifiers and a row-major flat string list, avoiding localized display-header mismatches (`"Yes"` vs localized strings) that silently wipe tables on `ApplyEditedTables`.

```python
TableKey = "Grid Definitions - Grid Lines"  # Always confirm via GetAllTables first

# 1) Read exact field schema (7 ByRef outputs -> 8-tuple)
[TableVersion, NumberFields, FieldKey, FieldName, Desc, Units, IsImportable, ret] = (
    SapModel.DatabaseTables.GetAllFieldsInTable(TableKey, 0, 0, [], [], [], [], [])
)

# 2) Write row-major flat array using FieldKey (FieldKeys & TableData are inputs -> 2-tuple return)
FieldKeys = ["LineType", "BubbleLoc", "Ordinate", "Visible"]
NumberRecords = 2
TableData = ["X", "End", "0", "Yes", "X", "End", "6000", "Yes"]
[TableVersion, ret] = SapModel.DatabaseTables.SetTableForEditingArray(
    TableKey, 0, FieldKeys, NumberRecords, TableData
)

# 3) Apply edits and inspect NumErr & ImportLog
[NumFatal, NumErr, NumWarn, NumInfo, ImportLog, ret] = (
    SapModel.DatabaseTables.ApplyEditedTables(True, 0, 0, 0, 0, " ")
)
print(ImportLog, NumFatal, NumErr)
```

## Example: Single-Story Portal Frame Modeling & Analysis

See also `scripts/portal_frame.py` (`python scripts/portal_frame.py` for offline contract self-check, `--run` for live ETABS) and `scripts/unit_table.py`.

```python
import os
import comtypes.client

comtypes.CoInitialize()
helper = comtypes.client.CreateObject("ETABSv1.Helper")
helper = helper.QueryInterface(comtypes.gen.ETABSv1.cHelper)
myETABSObject = helper.GetObject("CSI.ETABS.API.ETABSObject")
if myETABSObject is None:
    myETABSObject = helper.CreateObjectProgID("CSI.ETABS.API.ETABSObject")
    myETABSObject.ApplicationStart()

SapModel = myETABSObject.SapModel
N_mm_C = 9
SapModel.InitializeNewModel(N_mm_C)
ret = SapModel.File.NewBlank()

# Define rectangular sections (width/depth in mm)
ret = SapModel.PropFrame.SetRectangle("ColumConc", "C30", 500, 500)
ret = SapModel.PropFrame.SetRectangle("BeamConc", "C30", 600, 300)

# Set section property modifiers
ModValue = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
ret = SapModel.PropFrame.SetModifiers("ColumConc", ModValue)
ret = SapModel.PropFrame.SetModifiers("BeamConc", ModValue)

# Create columns at 6000 x 6000 mm grid
coords = [(0, 0), (6000, 0), (0, 6000), (6000, 6000)]
col_names = []
for idx, (x, y) in enumerate(coords, start=1):
    name, ret = SapModel.FrameObj.AddByCoord(x, y, 0, x, y, 3000, " ", "ColumConc", str(idx), "Global")
    col_names.append(name)

# Assign fixed base restraints
restraint = [True, True, True, True, True, True]
for frame_name in col_names:
    p1, p2, ret = SapModel.FrameObj.GetPoints(frame_name, " ", " ")
    ret = SapModel.PointObj.SetRestraint(p1, restraint)

# Create perimeter beams at elevation z = 3000 mm
beam_spans = [
    ((0, 0, 3000), (6000, 0, 3000)),
    ((6000, 0, 3000), (6000, 6000, 3000)),
    ((6000, 6000, 3000), (0, 6000, 3000)),
    ((0, 6000, 3000), (0, 0, 3000)),
]
beam_names = []
for idx, (s, e) in enumerate(beam_spans, start=1):
    name, ret = SapModel.FrameObj.AddByCoord(
        s[0], s[1], s[2], e[0], e[1], e[2], " ", "BeamConc", str(idx), "Global"
    )
    beam_names.append(name)

SapModel.View.RefreshView(0, False)

# Define load patterns and apply point & distributed loads
LTYPE_OTHER = 8
SapModel.LoadPatterns.Add("1", LTYPE_OTHER, 1, True)
SapModel.LoadPatterns.Add("2", LTYPE_OTHER, 0, True)
p1, p2, ret = SapModel.FrameObj.GetPoints(beam_names[0], " ", " ")
SapModel.PointObj.SetLoadForce(p1, "2", [0, 0, -10, 0, 0, 0])
SapModel.FrameObj.SetLoadDistributed(beam_names[0], "1", 1, 10, 0, 1, 1800, 1800)

# Save model before running solver
SapModel.File.Save(os.path.abspath("test.edb"))
SapModel.Analyze.RunAnalysis()

# Extract nodal displacements for load case "1"
NumberResults = 0
Obj, Elm, ACase, StepType, StepNum, U1, U2, U3, R1, R2, R3 = ([] for _ in range(11))
SapModel.Results.Setup.DeselectAllCasesAndCombosForOutput()
SapModel.Results.Setup.SetCaseSelectedForOutput("1")
results = SapModel.Results.JointDispl(
    p2, 0, NumberResults, Obj, Elm, ACase, StepType, StepNum, U1, U2, U3, R1, R2, R3
)

myETABSObject.ApplicationExit(False)
```
