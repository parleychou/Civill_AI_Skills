---
name: plants
version: 1.0.6
display_name: PlantS
display_name_en: PlantS
description: Controls 3D industrial plant and structural design environments via MCP channels. Supports automated modeling, querying, and batch updates for beams, columns, bracings, isolated foundations, and multi-span industrial conveyor corridors.
description_zh: Controls 3D industrial plant and structural design environments via MCP channels. Supports automated modeling, querying, and batch updates for beams, columns, bracings, isolated foundations, and multi-span industrial conveyor corridors.
description_en: Controls 3D industrial plant and structural design environments via MCP channels. Supports automated modeling, querying, and batch updates for beams, columns, bracings, isolated foundations, and multi-span industrial conveyor corridors.
license: Apache-2.0
---

# PlantS Structural Modeling & Automation Guide

Controls 3D industrial building and plant structural engineering environments through MCP channels to create, inspect, and update structural beams, columns, bracings, sections, materials, foundations, and multi-bay conveyor corridors.

## Core Execution Workflow: Connect -> Lookup -> Execute

Always follow this three-stage sequence strictly:

### Step 1: Connect to PlantS MCP

Before calling any PlantS modeling operation, establish the MCP connection inside the Python execution environment:

```python
result = connect_to_plants()
print(result)
```

Returning `True` indicates an active connection.
- **Auto-Discovery & Reuse**: If no executable or project path is specified, the runtime reuses an already running PlantS instance with an active MCP channel; otherwise, it discovers the local PlantS installation and copies `Interface\P3DTemplate\temp.p3d` into the current workspace before launching.
- **Explicit Executable or Project Path**:

```python
result = connect_to_plants(
    exe_path=r"C:\Program Files\PlantS\PlantS.exe",
    project_path=r"C:\Projects\sample.p3d",
)
print(result)
```

- If only `exe_path` is provided, an already running instance of that executable is reused if available.
- If only `project_path` is provided, the discovered executable opens that project file.

Once connected:
1. All PlantS MCP modeling functions are injected directly into the active Python execution namespace.
2. A connection summary (`MCP_Connected`) lists available function categories (`func_type`) and injected parameter schemas.

### Step 2: Dynamic Function Lookup (`function_search`)

After connecting, query available functions with the injected `function_search` helper. First inspect the exact `func_type` strings listed in the `MCP_Connected` connection brief or returned by `function_search(action="GetType")`. Common PlantS functional groups cover:
- Element Creation (Create category from `GetType()`)
- Element Modification (Modify category from `GetType()`)
- Element Query (Query category from `GetType()`)
- Cross-Section Definitions (Section category from `GetType()`)
- Isolated Footing Profiles & Sections (Isolated foundation categories from `GetType()`)

**Discover Categories and List Function Names**:
```python
categories = function_search(action="GetType")
print(categories)
# Use the matching create/modify/section category string returned by GetType()
print(function_search(action="GetName", func_type=create_category))
```

**Inspect Detailed Parameter Signatures**:
```python
print(function_search(action="GetDescription", func_type=create_category, func_names=["CreateBeam"]))
```

**Lookup Strategy**:
- Retrieve required function contracts upfront during task planning; avoid repetitive micro-queries inside loops.
- If 3 consecutive lookups fail to uncover needed capability, report the MCP gap clearly instead of guessing API names.

### Step 3: Script Assembly and Execution

- Functions discovered via `function_search` are already injected into the global execution namespace; **never** import them manually.
- Only values printed via `print()` are returned to the caller.
- Default geometric units are millimeters (`mm`), with 3D points expressed as `[x, y, z]`.
- `DataKeyRef` references follow the dictionary structure `{"class_id": "...", "data_id": "..."}` with string identifiers.

```python
result = CreateBeam(start_point=[0, 0, 0], end_point=[6000, 0, 0])
print(result)
```

## `DataKeyRef` Dictionary Access Rules

Returned `DataKeyRef` entities in the Python execution environment are standard Python `dict` objects—never attribute-based Pydantic models:

```python
# Correct: dictionary indexing
beam = CreateBeam(start_point=[0, 0, 0], end_point=[6000, 0, 0])
beam_key = beam["beam_key"]
print(beam_key["class_id"], beam_key["data_id"])
```

Avoid invalid attribute access patterns such as `beam.beam_key`, `beam_key.class_id`, or `beam_key.model_dump()`.

Standard section creation helpers:
```python
section_data = Generate_BarSectionData_Rectangle(width=300, height=300)
section_key = Find_Or_Add_BeamSection(section=section_data)
```

## Connection Health Verification

If the session indicates `plantsmcp` is already connected but a call fails unexpectedly, probe the connection state before reconnecting:

```python
print(is_server_connected("plantsmcp"))
```

Only call `connect_to_plants()` again if the probe returns `False`.

## Automated Conveyor Corridor Generator (`scripts/conveyor_corridor.py`)

When asked to model or parametrically update industrial conveyor corridors, pipe racks, belt galleries, coal trestles, or steel truss walkways, run `scripts/conveyor_corridor.py` directly rather than writing truss generation code from scratch.

### Command-Line Usage

```bash
# Run self-check contract
python scripts/conveyor_corridor.py --self-check

# Generate a 12-bay corridor using standalone or live MCP mode and export JSON topology
python scripts/conveyor_corridor.py --start 0 0 6000 --end 36000 0 14000 --width 3000 --height 3800 --bay-length 3500 --output corridor.json
```

### Parameter Dictionary (`INDUSTRY_CORRIDOR_PARAMS`)

When invoking in-process via `exec`, pass extracted parameters inside `INDUSTRY_CORRIDOR_PARAMS` (unmentioned keys keep defaults):

| Parameter | Alias | Default | Description |
| :--- | :--- | :--- | :--- |
| `total_length` | `length`, `total_len` | `None` | Total corridor horizontal length in mm (auto-derives uniform bays from `bay_length`) |
| `bay_length` | `bay_spacing`, `panel_length` | `3500.0` | Target truss bay spacing in mm |
| `num_bays` | `bay_count`, `panel_count` | `12` | Bay count (ignored when `total_length` is explicitly specified) |
| `width` | — | `3000.0` | Corridor transverse width in mm |
| `truss_height` | `height` | `3800.0` | Side truss center-to-center height in mm |
| `slope_angle_deg` | `slope`, `slope_deg` | `14.0` | Longitudinal corridor incline angle in degrees |
| `origin` | — | `[0.0, 0.0, 6000.0]` | Corridor start point `[x, y, z]` in mm |
| `side_v_apex` | — | `"bottom"` | Side truss V-bracing apex orientation (`"bottom"` or `"top"`) |
| `reverse_end_diagonals` | — | `True` | Reverse diagonal orientation near span supports |
| `support_span_m` | `support_span` | `30.0` | Support bent spacing in meters (recommended `20–36`, max `60`) |
| `support_indices` | — | `None` | Explicit node index list for support columns (`None` = auto, `[]` = none) |
| `ground_z` | — | `0.0` | Support column base / isolated footing top elevation in mm |
| `create_foundations` | — | `True` | Automatically generate stepped isolated footings beneath piers |
| `foundation_type` | — | `"StepCast"` | Footing type identifier |
| `foundation_steps` | — | 2-step rectangular | Step list (`2200x2200x500`, `1400x1400x400` in mm) |
| `chord_section` / `web_section` / `support_section` | — | `HM294X200` / `HN150X75` | Steel section names from catalog |
| `material` | — | `"Q345B"` | Steel grade identifier |

### In-Process Execution Template

```python
from pathlib import Path

INDUSTRY_CORRIDOR_PARAMS = {
    "length": 36000,
    "bay_length": 3500,
    "width": 3000,
    "height": 3800,
    "slope": 14,
}

# Optional explicit PlantS paths (do not hardcode user-specific paths persistently)
# INDUSTRY_CORRIDOR_EXE_PATH = r"C:\Program Files\PlantS\PlantS.exe"
# INDUSTRY_CORRIDOR_PROJECT_PATH = r"C:\Projects\sample.p3d"

script_path = Path("scripts/conveyor_corridor.py")
exec(compile(script_path.read_text(encoding="utf-8"), str(script_path), "exec"), globals())
```
