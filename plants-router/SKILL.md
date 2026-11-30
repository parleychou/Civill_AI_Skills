---
name: plants
version: 1.0.6
display_name: PlantS
display_name_en: PlantS
description: Automates 3D industrial plant structures through PlantS MCP tools—covering structural framing, bracing, sections, materials, isolated footings, and parametric steel conveyor corridors.
description_zh: Automates 3D industrial plant structures through PlantS MCP tools—covering structural framing, bracing, sections, materials, isolated footings, and parametric steel conveyor corridors.
description_en: Automates 3D industrial plant structures through PlantS MCP tools—covering structural framing, bracing, sections, materials, isolated footings, and parametric steel conveyor corridors.
license: Apache-2.0
---

# PlantS Structural Modeling & Conveyor Corridor Automation

Use the PlantS MCP execution environment to inspect, construct, and update 3D industrial plant frames—beams, columns, bracings, cross-sections, material grades, isolated foundations, and multi-bay conveyor trusses.

## Prerequisites & Graceful Fallback

- **Required Runtime**: Live modeling calls require a Windows workstation with **PlantS** installed (`PlantS.exe`) and an active **`plantsmcp` MCP runtime** injecting `connect_to_plants`, `function_search`, and `is_server_connected`.
- **Pre-Flight Check**: Before invoking modeling APIs, check `callable(globals().get("connect_to_plants"))` in Python (or run `python scripts/conveyor_corridor.py --self-check` for standalone contract verification).
- **Degraded Offline Delivery**: If `plantsmcp` or `PlantS.exe` is unavailable in the current environment, **stop live session calls immediately** and inform the user that a live PlantS MCP host is required—never fabricate `DataKeyRef` (`class_id`/`data_id`) entity handles. For conveyor corridor tasks, you can still run `python scripts/conveyor_corridor.py ... --output corridor.json` to deliver the verified 3D truss coordinates, sections, and isolated footing schedule offline for later live replay.

## Standard Three-Phase Workflow

Operate exclusively in three ordered phases: **Connect -> Discover API -> Execute**.

### 1. Open or Attach to a Session

Establish the MCP bridge before issuing any PlantS call:

```python
connected = connect_to_plants()
print(connected)  # Expect True
```

- **Default attach / launch**: Calling `connect_to_plants()` without arguments reuses any active PlantS instance exposing an MCP endpoint, or locates the installed executable and opens a workspace copy of `Interface\P3DTemplate\temp.p3d`.
- **Explicit target paths**:

```python
connected = connect_to_plants(
    exe_path=r"C:\Program Files\PlantS\PlantS.exe",
    project_path=r"C:\Projects\sample.p3d",
)
print(connected)
```

Passing only `exe_path` attaches to a running process of that binary when present; passing only `project_path` launches the discovered binary with that `.p3d` file. Once `connect_to_plants()` succeeds, PlantS tool functions are bound into global scope and `MCP_Connected` summarizes injected categories (`func_type`) and call signatures.

### 2. Discover Available Functions (`function_search`)

Inspect live function categories and signatures with the injected `function_search` helper before writing modeling calls:

```python
# Enumerate registered functional categories from MCP_Connected / GetType
func_types = function_search(action="GetType")
print(func_types)

# List function names within a target category (Create, Modify, Query, Section, Isolated Foundation)
print(function_search(action="GetName", func_type=create_category))

# Retrieve exact parameter schemas for planned calls
print(function_search(action="GetDescription", func_type=create_category, func_names=["CreateBeam"]))
```

Query needed contracts up front once per task rather than polling inside tight loops. If three consecutive lookups do not expose a required capability, stop and report the missing MCP operation rather than inventing undocumented APIs.

### 3. Build and Run Geometry Scripts

- **No imports for injected calls**: Discovered MCP functions are pre-bound in the global namespace.
- **Explicit output**: Only `print()` output is returned back from the runtime.
- **Coordinate system & units**: Coordinates are 3D millimeter lists `[x, y, z]`.
- **Entity references (`DataKeyRef`)**: Returned handles are plain Python `dict` objects shaped as `{"class_id": "...", "data_id": "..."}`—use key lookup (`beam["beam_key"]["data_id"]`), never attribute access (`.beam_key` or `.model_dump()`).

```python
beam_res = CreateBeam(start_point=[0, 0, 0], end_point=[6000, 0, 0])
beam_ref = beam_res["beam_key"]
print(beam_ref["class_id"], beam_ref["data_id"])

rect_sec = Generate_BarSectionData_Rectangle(width=300, height=300)
sec_ref = Find_Or_Add_BeamSection(section=rect_sec)
print(sec_ref)
```

### Connection Troubleshooting

If `plantsmcp` stops responding mid-session, verify socket liveness first and reconnect only when `False`:

```python
if not is_server_connected("plantsmcp"):
    connect_to_plants()
```

---

## Parametric Conveyor Corridor Generator (`scripts/conveyor_corridor.py`)

For pipe racks, belt galleries, coal trestles, inclined trusses, or steel conveyor corridors, run `scripts/conveyor_corridor.py` directly instead of re-implementing truss geometry.

### CLI Invocation

```bash
# Verify standalone builder logic and output schema (no CAD process required)
python scripts/conveyor_corridor.py --self-check

# Generate a custom corridor from endpoints and save JSON topology
python scripts/conveyor_corridor.py --start 0 0 6000 --end 36000 0 14000 --width 3000 --height 3800 --bay-length 3500 --output corridor.json
```

Supported flags: `--start X Y Z`, `--end X Y Z`, `--length MM`, `--bay-length MM`, `--width MM`, `--height MM`, `--slope DEG`, `--ground-z MM`, `--output FILE`, `--self-check`.

### In-Process Configuration (`INDUSTRY_CORRIDOR_PARAMS`)

When running via `exec` inside a live PlantS MCP Python session, populate `INDUSTRY_CORRIDOR_PARAMS` with overrides (omitted entries retain defaults):

| Field | Accepted Aliases | Default | Meaning |
| :--- | :--- | :--- | :--- |
| `total_length` | `length`, `total_len` | `None` | Horizontal span length in mm (auto-computes uniform bays from `bay_length`) |
| `bay_length` | `bay_spacing`, `panel_length` | `3500.0` | Nominal bay panel length in mm |
| `num_bays` | `bay_count`, `panel_count` | `12` | Bay count when `total_length` is omitted |
| `width` | — | `3000.0` | Clear truss centerline width in mm |
| `truss_height` | `height` | `3800.0` | Side truss center-to-center depth in mm |
| `slope_angle_deg` | `slope`, `slope_deg` | `14.0` | Longitudinal elevation slope angle (degrees) |
| `origin` | — | `[0.0, 0.0, 6000.0]` | Start centerline node `[x, y, z]` (mm) |
| `side_v_apex` | — | `"bottom"` | V-web apex direction (`"bottom"` or `"top"`) |
| `reverse_end_diagonals` | — | `True` | Flip diagonal bracing in end panels adjacent to supports |
| `support_span_m` | `support_span` | `30.0` | Target spacing between support bents in meters (range `20–36`, cap `60`) |
| `support_indices` | — | `None` | Explicit pier node indices (`None` = auto spacing, `[]` = disable piers) |
| `ground_z` | — | `0.0` | Pier base / stepped footing top elevation in mm |
| `create_foundations` | — | `True` | Create stepped isolated footings beneath support piers |
| `foundation_type` | — | `"StepCast"` | Footing catalog type identifier |
| `foundation_steps` | — | 2-tier rectangular | Stepped pad sizes (`2200x2200x500`, `1400x1400x400` mm) |
| `chord_section` / `web_section` / `support_section` | — | `HM294X200` / `HN150X75` | Standard steel profile designation (`GB Hot-Rolled H-Section`) |
| `material` | — | `"Q345B"` | Structural steel material grade |

### Live Session Snippet

```python
from pathlib import Path

INDUSTRY_CORRIDOR_PARAMS = {
    "length": 36000,
    "bay_length": 3500,
    "width": 3000,
    "height": 3800,
    "slope": 14,
}
# Optional session overrides (keep machine-specific paths out of permanent files):
# INDUSTRY_CORRIDOR_EXE_PATH = r"C:\Program Files\PlantS\PlantS.exe"
# INDUSTRY_CORRIDOR_PROJECT_PATH = r"C:\Projects\sample.p3d"

script_file = Path("scripts/conveyor_corridor.py")
exec(compile(script_file.read_text(encoding="utf-8"), str(script_file), "exec"), globals())
```
