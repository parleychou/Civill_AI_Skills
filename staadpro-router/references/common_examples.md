# STAAD.Pro (OpenSTAAD) Common Automation Examples

All snippets follow the standard modeling-to-results pipeline:
**Connect -> Units -> Geometry -> Sections & Materials -> End Releases -> Supports -> Loads & Combinations -> Analysis -> Results Extraction**.

Every example assumes an active session `s`:

```python
from openstaadpy import os_analytical

try:
    s = os_analytical.connect()  # Prerequisite: STAAD.Pro is running with a model open
except Exception as e:
    print(f"Failed to connect to STAAD.Pro: {e}")  # Ask user to open STAAD.Pro and target model
```

## Connection & Model Info

```python
s.GetSTAADFile()             # Full path to active .std file
s.GetApplicationVersion()    # e.g., '25.0.0.x'
s.GetBaseUnit()              # 'English' or 'Metric' — always verify before modeling/reading
s.GetInputUnitForLength()    # e.g., 'Meter' / 'Feet'
s.GetInputUnitForForce()     # e.g., 'KiloNewton' / 'Kilopound'

# Connect to a specific open .std file (does not launch STAAD.Pro)
s2 = os_analytical.connect(r"C:\models\tower.std")
```

## Unit Configuration

```python
# Length: 0=Inch, 1/2=Feet, 3=cm, 4=Meter, 5=mm, 6=dm, 7=km
# Force:  0=Kip,  1=Pound,   2=kg, 3=t,     4=N,  5=kN, 6=MN, 7=daN
s.SetInputUnits(1, 0)        # Feet + Kip (US customary)
s.SetInputUnits(4, 5)        # Meter + kN (metric SI)
s.SaveModel(True)            # Save immediately after unit changes
```

## Geometry: Nodes, Members & Plates

Always rely on auto-numbering `Add*` calls and store their returned IDs:

```python
# Auto-numbered geometry creation (never guess manual IDs)
n1 = s.Geometry.AddNode(0.0, 0.0, 0.0)      # (x, y, z) in active length units
n2 = s.Geometry.AddNode(30.0, 0.0, 0.0)
n3 = s.Geometry.AddNode(0.0, 20.0, 0.0)

b1 = s.Geometry.AddBeam(n1, n3)              # (start_node, end_node) -> member ID
p1 = s.Geometry.AddPlate(n1, n2, n3)         # 3-node triangular or 4-node quad plate
# solid = s.Geometry.AddSolid(n1, n2, n3, n4, n5, n6, n7, n8)

# Native Python queries
s.Geometry.GetNodeCount()
s.Geometry.GetMemberCount()
s.Geometry.GetNodeList()
s.Geometry.GetBeamList()
s.Geometry.GetNodeCoordinates(1)             # (x, y, z)
s.Geometry.GetMemberIncidence(1)             # (start_node, end_node)
```

## Sections, Materials & Beta Angles

```python
# Profile catalog names must match exact case (e.g., "HW250x250" vs "L30X30X4").
# Inspect available profile catalogs offline via bundled Profiles/*.db3:
s.Property.GetProfileDatabaseList()                      # Available country catalogs
s.Property.GetProfileSectionTableList(5)                 # 5 = Chinese section tables
s.Property.GetProfileSectionNameList(5, keyword="HW250") # ['HW250x250', 'HW250x255']
s.Property.GetProfileSectionNameList(5, shape="Angle")   # Filter by shape keyword

# Inspect country/type codes with: python scripts/query_detail.py CreateBeamPropertyFromTable
cc = 1                                                   # 1 = American, 5 = Chinese
w14 = s.Property.CreateBeamPropertyFromTable(cc, "W14X90", 0, 0.0, 0.0)
s.Property.AssignBeamProperty([1, 3, 4], w14)

# Angles use CreateAnglePropertyFromTable
angle = s.Property.CreateAnglePropertyFromTable(cc, "L40404", 0, 0.0)
s.Property.AssignBeamProperty(list(range(14, 24)), angle)

# Assign built-in material name (STEEL / CONCRETE / ALUMINUM)
s.Property.AssignMaterialToMember("STEEL", list(range(1, 24)))

# Beta angle rotation in degrees around member local X axis
s.Property.AssignBetaAngle([3, 4], 90.0)
```

## Member End Releases (Pinned & Partial Moment Releases)

```python
# Full release: location 0=Start, 1=End; [FX,FY,FZ,MX,MY,MZ] (1=released); 0 springs
start_mz = s.Property.CreateMemberReleaseSpec(0, [0, 0, 0, 0, 0, 1], [0, 0, 0, 0, 0, 0])
s.Property.AssignMemberSpecToBeam([5], start_mz)

# Partial stiffness release: [MPX, MPY, MPZ] release factors (0..1) at start & end
start_my_mz = s.Property.CreateMemberPartialReleaseSpec(0, [0, 1, 1], [0.0, 0.99, 0.99])
end_my_mz   = s.Property.CreateMemberPartialReleaseSpec(1, [0, 1, 1], [0.0, 0.99, 0.99])
s.Property.AssignMemberSpecToBeam(list(range(14, 24)), start_my_mz)
s.Property.AssignMemberSpecToBeam(list(range(14, 24)), end_my_mz)
```

Truss, tension-only, and compression-only specs (`CreateMemberTrussSpec`, etc.) follow the identical create-spec -> `AssignMemberSpecToBeam` flow.

## Supports

```python
fixed_id  = s.Support.CreateSupportFixed()
pinned_id = s.Support.CreateSupportPinned()
s.Support.AssignSupportToNode([1], fixed_id)
s.Support.AssignSupportToNode([2], pinned_id)
```

## Load Cases, Loads & Combinations

```python
# Create primary load case: (title, load_type, case_number)
# Types: 0=Dead, 1=Live, 2=RoofLive, 3=Wind, 4=Seismic-H, 5=Seismic-V
case1 = s.Load.CreateNewPrimaryLoadEx2("DEAD AND LIVE LOAD", 0, 1)
s.Load.SetLoadActive(case1)              # Activate case before adding load items

s.Load.AddSelfWeightInXYZ(2, -1.0)       # 1=X, 2=Y, 3=Z; -1.0 = -Y gravity

# Nodal load: (node_list, FX, FY, FZ, MX, MY, MZ)
s.Load.AddNodalLoad([4], 0.0, -15.0, 0.0, 0.0, 0.0, 0.0)

# Distributed member force: (member_list, dir_code, w, d1, d2, d3)
# dir_code: 1..3=local X/Y/Z, 4..6=global X/Y/Z, 7..9=projected X/Y/Z
s.Load.AddMemberUniformForce(list(range(8, 14)), 2, -0.9, 0.0, 0.0, 0.0)

# Second load case (Wind): create -> activate -> add loads
case2 = s.Load.CreateNewPrimaryLoadEx2("WIND FROM LEFT", 3, 2)
s.Load.SetLoadActive(case2)
s.Load.AddMemberUniformForce([1, 2], 4, 0.6, 0.0, 0.0, 0.0)   # 4 = global X

# Load combination: create combination, then attach factors
s.Load.CreateNewLoadCombination("75 PERCENT DL LL WL", 3)
s.Load.AddLoadAndFactorToCombination(3, 1, 0.75)
s.Load.AddLoadAndFactorToCombination(3, 2, 0.75)

# Query load cases
s.Load.GetPrimaryLoadCaseCount()
s.Load.GetPrimaryLoadCaseNumbers()
```

## Saving & Running Analysis

**Critical**: `AnalyzeEx`/`Analyze` launches the solver but does **not** append `PERFORM ANALYSIS`. Call `s.Command.PerformAnalysis(0)` once after all load cases and combinations are built (calling it too early or omitting it fails with `FINISH COMMAND IN LOAD DATA ... ANALYSIS COMMAND MISSING`).

```python
# 1. Insert PERFORM ANALYSIS after all load combinations
s.Command.PerformAnalysis(0)             # 0 = no print

# 2. Save in place before running analysis
s.SaveModel(True)

# 3. Execute solver silently without hiding progress dialog
status = s.AnalyzeEx(1, 0, 1)            # 2=no warnings, 3=warnings, 4=errors
if status < 0:
    print("Solver launch failed:", status)
while s.IsAnalyzing():
    pass

info = s.GetAnalysisStatus()
if info["ReturnValue"] not in (2, 3):
    # Read .ANL output file directly for detailed *** ERROR MESSAGE *** lines
    anl_path = s.GetSTAADFile().rsplit(".", 1)[0] + ".ANL"
    with open(anl_path, encoding="utf-8", errors="ignore") as f:
        errs = [ln.strip() for ln in f if "*** ERROR MESSAGE ***" in ln]
    print("\n".join(errs) or "Check full .ANL file for diagnostics")
```

## Extracting Results (Post-Analysis)

```python
lc = 1  # Load case ID

# Member end forces: (member_id, end 0=start|1=end, load_case, coord_sys 0=local|1=global)
for b in s.Geometry.GetBeamList()[:5]:
    try:
        start_forces = s.Output.GetMemberEndForces(b, 0, lc, 0)
        end_forces   = s.Output.GetMemberEndForces(b, 1, lc, 0)
        print(b, start_forces, end_forces)
    except Exception as e:
        print(f"Failed reading member {b}: {e}")

# Global support reactions: (node_id, load_case) -> [FX, FY, FZ, MX, MY, MZ]
for nid in [1, 2]:
    print(nid, s.Output.GetSupportReactions(nid, lc))

# Nodal displacements: (node_id, load_case) -> [dx, dy, dz, rx, ry, rz]
s.Output.GetNodeDisplacements(16, lc)
```

## Reading User Preselection

```python
sel_beams = s.Geometry.GetSelectedBeams()    # Non-blocking; returns [] if none selected
sel_nodes = s.Geometry.GetSelectedNodes()
if not sel_beams:
    print("Please select target members in STAAD.Pro first.")
```

## Programmatic Selection & Named Groups

```python
from openstaadpy.os_analytical.oserrors import OsGroupAlreadyExists

s.View.SelectMembersParallelTo("X")
beams = s.Geometry.GetSelectedBeams()
if beams:
    try:
        s.Geometry.CreateGroupEx(2, "_ParallelX", beams)   # 2 = member group
    except OsGroupAlreadyExists:
        s.Geometry.UpdateGroup("_ParallelX", 0, beams)     # 0=replace, 1=remove, 2=append
    s.Geometry.ClearMemberSelection()

s.View.SelectGroup("_ParallelX")
s.Geometry.SelectMultipleBeams([1, 2, 3])
```

## Workspace Export

```python
import os

s.SaveModel(True)
csv_path = os.path.join(os.getcwd(), "reactions.csv")
```

## Direct `.std` Text Editing (Only If Explicitly Authorized)

Do **not** edit `.std` files directly unless the user explicitly permits it and specifies the exact edits. If authorized, release the file lock cleanly before modifying and re-open afterward:

```python
import time
from openstaadpy import os_analytical

# 1. Flush memory edits and record model path
s = os_analytical.connect()
std_path = s.GetSTAADFile()
s.SaveModel(True)

# 2. Release file lock (invalidates COM session s)
s.CloseSTAADFile()
time.sleep(2)  # Allow Windows file lock to clear

# 3. Modify UTF-8 .std contents safely
with open(std_path, "r", encoding="utf-8", errors="ignore") as f:
    lines = f.readlines()
# ... apply edits to lines ...
with open(std_path, "w", encoding="utf-8") as f:
    f.writelines(lines)

# 4. Reconnect session and re-open model
s = os_analytical.connect()
s.OpenSTAADFile(std_path)

# 5. Verify load cases / geometry before proceeding
print(s.GetSTAADFile())
print(s.Load.GetPrimaryLoadCaseNumbers())
```
