---
name: structural-plan-layout-workflow
description: End-to-end AutoCAD structural floor plan layout and NSMcp live-YJK / direct-NSModel build workflow across single or multiple floors and multiple project folders. Use whenever the user asks to inspect CAD layers, pick axes/columns, lay out main/cantilever/edge/secondary beams, choose slab secondary-beam patterns (单向次梁, 双梁, 单向多次梁, 十字梁, 井字梁, 自适应), draw wall centerlines or slabs, validate/clear auto layers, batch-generate multi-floor structural plans, or build the live YJK model via NSMcp (or NSModel directly when YJK is absent) (e.g., "布置结构平面", "拾取轴网和柱子", "生成主梁/次梁/封边梁/悬挑梁", "布置单向次梁/双梁/十字梁/井字梁", "批量生成各层平面", "通过NSMcp生成YJK模型", "直接生成NSModel").
---

# Structural Plan Layout Workflow

Generate and validate AutoCAD structural floor plans across any project folder, then build the **live YJK model through NSMcp** (when YJK is running) or **build `NSModel` directly through NSMcp** (when YJK is unavailable). Always use the bundled CLI scripts below instead of writing ad-hoc COM or C# scripts from scratch.

## Quick Command Map

Run commands from the workspace root with a Python 3.10+ interpreter that has `ezdxf` installed (plus `pyautocad` when using live AutoCAD COM; see `requirements.txt` — on Windows with multiple Pythons, prefer e.g. `py -3.12` or the interpreter containing `ezdxf`/`pyautocad`):

| Phase | Purpose | Command |
|---|---|---|
| 0. Inspect | Scan project DWG/IFC/YDB & AutoCAD layers, write starter config | `python .agents/skills/structural-plan-layout-workflow/scripts/inspect_project.py --project-dir "<dir>" --inspect-cad --init-config layout_config.json` |
| 1. Preflight | Validate config, DWG files, and AutoCAD connection (no edits) | `python .agents/skills/structural-plan-layout-workflow/scripts/run_layout.py --config "<dir>/layout_config.json" --stage preflight` |
| 2. Plan Layout | Generate full or single-stage CAD layout + loads + save aligned JSON/CSV | `python .agents/skills/structural-plan-layout-workflow/scripts/run_layout.py --config "<dir>/layout_config.json" --stage all --slab-beam-mode auto --export-json outputs/aligned_layout.json --export-beam-loads-csv outputs/beam_loads.csv` |
| 3. Validate CAD | Check wall alignment, stair/opening clearance, section labels | `python .agents/skills/structural-plan-layout-workflow/scripts/run_layout.py --config "<dir>/layout_config.json" --stage validate` |
| 4. Build Model | Build **live YJK model** via NSMcp (or **NSModel** directly without YJK) | `python .agents/skills/structural-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/aligned_layout.json" --mode auto` |

## Required Workflow Sequence

### Step 0: Inspect the Project (Zero Guessing)

Run `inspect_project.py` on the target project folder (e.g., `"框架结构"` or `"剪力墙结构"`):

```powershell
python .agents/skills/structural-plan-layout-workflow/scripts/inspect_project.py --project-dir "<project_dir>" --init-config layout_config.json
```

Add `--inspect-cad` (and optionally `--dwg "<file.dwg>"`) when AutoCAD COM is reachable, or `--dxf "<file.dxf>"` to inspect an exported DXF offline (including `$0$`/`|` XREF layer stripping and floor-title detection).

Check two mandatory gates before proceeding:
1. **Combined vs. split floor DWGs**: If `DWG_FILES` only contains one combined multi-floor architectural sheet (e.g., `A10-2#楼平面图.dwg`), either crop/split each floor (`2F.dwg` / `2F.dxf`) OR configure per-floor `"region_bbox": [xmin, ymin, xmax, ymax]` (or `--region-bbox xmin,ymin,xmax,ymax`) so only one floor is extracted at a time.
2. **Structural system (Frame vs. Shear-Wall / Frame-Shear-Wall)**: If `system=shear_wall` OR the architectural plan contains **both columns and shear walls** (框剪结构, e.g., `0-S_WALL` holds both rectangular columns and L/T/I shear-wall cores), switch to the dedicated sibling skill `shear-wall-plan-layout-workflow`, which retrieves shear walls & columns together, generates shear-wall axes alongside architectural axes, and uses both as vertical supports for beams. Only continue here for pure column-supported frame structures.
3. **AutoCAD COM unavailable (`MK_E_UNAVAILABLE`)**: If running inside an isolated CLI desktop where `GetActiveObject("AutoCAD.Application")` cannot reach interactive AutoCAD, export the floor via AutoCAD `WBLOCK`/`DXFOUT` to `.dxf` and run `inspect_project.py --dxf` + `run_layout.py --dxf ... --out-dxf ... --export-json ...` (outputs open directly in AutoCAD with all `*_auto` layers).

### Step 1: STOP AND CONFIRM Configuration

Review `<project_dir>/layout_config.json` with the user and confirm:
- **Layer mapping** (`axis`, `column`, `look_lines`, `opening`, `stair`, `wall`, `door_window`, optional `roof_look_lines`)
- **Floors (low → high)** (`name`, `dwg`, `height` in mm, shared `std_flr`, and `is_roof: true` on the roof)
- **Open-slab secondary-beam pattern** (`slab_beam_layout.mode`: `auto` | `one_way` 单次梁/单向次梁 | `double` 双次梁/双梁 | `one_way_multi` 单向多次梁 | `cross` 十字梁 | `grid` 井字梁 | `none`)

See [references/config-and-layers.md](references/config-and-layers.md) for the full JSON schema and layer tables.

### Step 2: Preflight Check

```powershell
python .agents/skills/structural-plan-layout-workflow/scripts/run_layout.py --config "<project_dir>/layout_config.json" --stage preflight
```

**Gate**: Must print `"autocad_running": true` and `STATUS: OK` with empty `"errors"`.

### Step 3: Execute CAD Layout Stages (Algorithm & Output Summary)

Follow strict top-down dependency order. Full formulas, tolerances, and output schemas retrieved from every engine script are in [references/step-by-step-algorithms.md](references/step-by-step-algorithms.md).

| Stage | Core Algorithm (Retrieved from Engine Scripts) | Output Design (CAD Layers & Payload) |
|---|---|---|
| 1. `axes-columns` | Deduplicate axis lines (`AX-###`); convex hull + `2000 mm` outward offset boundary; detect 4-edge rectangles (`tol=2 mm`) from lines/closed polylines; filter inside boundary; propagate missing columns low→high with `EccX`/`EccY` (`tol=50 mm` or bbox overlap). | `project_boundary_auto`, `grid_axis_auto`, `grid_axis_id_auto`, `column_outline_auto`, `column_mark_auto`, `column_id_auto` (`C001`…) |
| 2. Main + Repair Beams | Host columns onto axes (`dist ≤ 250 mm`); connect adjacent hosted columns (`span ≥ 1000 mm`, `MB-###`); run mutual nearest-column axis-validation repair (`±30°`, no opening/look-line crossing, `MBV-###`); assign span-based section (`250x450`–`300x800`). | `main_beam_line_auto`, `main_beam_id_auto`, `beam_name_auto`, `main_beam_validation_auto`, `main_beam_validation_id_auto`, `beam_validation_name_auto` |
| 3. Cantilever Beams | At each column, cast rays along collinear reverse of existing main beams (`±5°`) where no beam exists; hit nearest look line inside boundary (`span > 1000 mm`, no opening/beam intersection, `CB-###`); section `250x500`–`300x700`. | `cantilever_beam_line_auto`, `cantilever_beam_id_auto`, `beam_name_auto` |
| 4. Edge Beams | Split look lines at intersections & cantilever tips; subtract segments parallel within `1000 mm` of main beams; keep cantilever-supported components (pruning dead ends) + long boundary segments (`≥ 5000 mm`); reject interior/stair/opening/crossing (`EB-###`); section `200x350`–`250x550`. | `edge_beam_line_auto`, `edge_beam_id_auto`, `beam_name_auto` |
| 5. `walls` | Merge collinear wall lines (`offset ≤ 5 mm`); pair opposite faces (`80–300 mm` thickness); iteratively bridge across door/window openings (up to 6 passes, span `≤ 2300 mm`) into continuous wall centerlines (`WALL-###`). | `wall_centerline_auto`, `wall_id_auto` |
| 6. `secondary-beams` & Slabs | Split primary beams at all intersections & trace planar faces into root slabs; first **surround unframed holes (`opening_regions`) and stairs (`stair_regions`) with perimeter trimmer beams** (`hole_perimeter_beam` / `stair_perimeter_beam`) while strictly forbidding beams inside hole/stair interiors; recursively place wall-aligned beams (forbidden-trimmed → short-span → long-span, thick wall priority, `span ≥ 2000 mm`, clearance `≥ 1000 mm` from parallel primary beams); on remaining open slabs, apply configured **slab beam layout pattern** (table below); rebuild final broken-beam slabs and assign thickness (`120–180 mm` by short span) + `room_is_hole` (`≥ 90%` opening coverage). | `secondary_beam_line_auto`, `secondary_beam_id_auto` (`SB-###`), `beam_name_auto` (`200x350`–`300x650`), `slab_outline_auto`, `slab_id_auto` (`SLAB-###`), `slab_thickness_auto` (`h=…`) |

#### Supported Slab Beam Layout Patterns (`--slab-beam-mode` / `slab_beam_layout.mode`)

| Mode (Alias) | Placement Rule on Open Slabs | Default Direction & Trigger |
|---|---|---|
| `one_way` (`单次梁` / `单向次梁`) | 1 beam at midpoint (`1/2`) | Spans `short_span` (divides `long_span > trigger_span_mm`) |
| `double` (`双次梁` / `双梁`) | 2 parallel beams at `1/3`, `2/3` | Spans `short_span` (divides `long_span > trigger_span_mm`) |
| `one_way_multi` (`单向多次梁`) | `n = ceil(span / target_slab_span_mm) - 1` equally spaced beams | Spans configured `direction` (`short_span`/`long_span`/`x`/`y`) |
| `cross` (`十字梁`) | 1 beam along `short_span` + 1 along `long_span` (2×2 sub-slabs) | Both spans `> trigger_span_mm` (legacy default if unconfigured) |
| `grid` (`井字梁`) | `nx × ny` orthogonal grid beams (default `2×2` → 3×3 sub-slabs) | Either/both spans `> trigger_span_mm`, configurable via `--slab-grid 2x2` |
| `auto` (`自适应`) | `≤ trigger` → none; elongated (`ratio ≥ 1.5`) or 1-axis oversized → `one_way`/`double`/`multi`; square oversized → `cross` (1×1) or `grid` (`nx×ny`) so sub-slabs `≤ target_slab_span_mm` | Recommended for multi-bay projects |
| `none` (`无`) | Wall-aligned secondary beams only (no open-slab fallback beams) | Disables open-slab beam placement |

Run the narrowest `--stage` requested (`all`, `preflight`, `axes-columns`, `primary-beams`, `walls`, `secondary-beams`, `validate`, `clear-secondary`, `clear-all`). Always pass `--export-json "<project_dir>/outputs/aligned_layout.json"` (and optionally `--export-beam-loads-csv`) on `--stage all` so Step 5 can build the structural model with loads without re-reading AutoCAD.

#### Roof Floor Principle (`is_roof: true` / `is_top_floor: true`)

On the roof level (`top_floor_beam_inheritance.py` + `floor_layout_pipeline.py`):
- **Review structural walls below**: Any structural walls in `lower_layout` inside the roof boundary receive roof main beams directly above them (`roof_beam_above_lower_structural_wall`).
- **No walls above roof level → align above lower wall distribution**: When no walls stand on the roof itself, review `lower_layout`'s wall distribution (`wall_centerlines + replaced_wall_centerlines`) and align roof secondary beams directly above the walls below (`roof_wall_below_reference`, without adding lower-floor partition dead load onto the roof slab).
- **No reference walls at all**: Fall back cleanly to **`十字梁` (`cross`)**, **`单次梁` (`one_way`)**, **`双次梁` (`double`)**, or **`auto`** (selecting among `单次梁`/`双次梁`/`十字梁`) on open roof bays.

#### Principle of Slab-Area Coverage & Disconnected-Joint Loop Closure (Mandatory)

Generated closed slabs MUST cover the majority of the architectural plan surrounded by boundary beams (`slab_closure_review.py`):
- **Coverage Confirmation**: Compares generated `slab_area_m2` against `reference_enclosed_area_m2` (virtual gap-bridged framing envelope) and checks `closed_frame_length_ratio` (fraction of non-cantilever beam length bounding at least one closed slab). Validation requires **`slab_area_coverage_ratio ≥ 0.85`**, **`closed_frame_length_ratio ≥ 0.80`**, and **`slab_coverage_passed: true`**.
- **Automatic Disconnected-Joint Repair & Axis-Parallel Hard Rule (`< 5°`)**: Before final slab topology, every beam whose angle to the closest building axis is **`< 5.0°`** is strictly aligned parallel (`0.000°`) to that building axis (`enforce_frame_axis_parallel_alignment`, preserving intentionally diagonal beams `≥ 5.0°`, co-moving perpendicular beam endpoints and recording `beam_ecc`/`ecc_x`/`ecc_y`). Open degree-1 beam endpoints are then closed in direction-preserving priority order (with an escalated `600 mm` recovery pass if needed) without re-introducing `(0.05°, 5.0°)` tilts or entering hole/stair interiors. Validation enforces **`"axis_parallel_violations": 0`**.

#### Principles of Adding Gravity Loads (Mandatory — GB 50009 / YJK)

Every floor layout automatically computes and validates gravity loads (`loads` section in `layout_config.json`):
- **Slab Dead Load (`dead`, kN/m²)**: `γ_c × (thickness_mm / 1000) + finish_kpa + ceiling_kpa + partition_equiv_kpa` (default `γ_c = 25.0 kN/m³`, `finish = 1.5`, `ceiling = 0.4`; `0.0` on hole slabs).
- **Slab Live Load (`live`, kN/m²)**: Stair slabs (`is_stair == true`) receive `3.5 kPa` (`RoomIsHole = false`); room-text matches pick the highest matching GB 50009 live load (`卧室/客厅/厨房/卫生间: 2.0`, `阳台/走道/门厅: 2.5`, `楼梯间/电梯厅/前室: 3.5`, `设备: 5.0`, `机房: 7.0`, `屋面: 2.0`); exterior cantilevered balconies outside column bbox (`> 500 mm`) fall back to `2.5 kPa`; default habitable floor is `2.0 kPa`.
- **Partition-Wall vs. Beam 3-Way Deduplication**: Uses strict collinear projection overlap (`|angle| ≤ 12°` AND both beam endpoints within `≤ 300 mm` perpendicular distance of the wall line):
  1. `covered / L ≥ 0.90` (`allow_beam_replacing_wall: true`): beam replaces the partition wall (`replaced_wall_centerlines`, no duplicate wall+beam) and carries line load `q = partition_unit_kpa × max(0.5, H_story − h_beam)` kN/m.
  2. `0 < covered / L < 0.90`: covered portion applies line load `q` to the beam; uncovered portion converts to equivalent area dead load `q_eq` on the host slab.
  3. `covered == 0`: entire partition wall converts to equivalent area dead load `q_eq` on the host slab.
- **Beam Line-Load Export**: Stored per beam (`partition_load_kn_m`), in floor JSON (`partition_loads[]`, `load_summary`), and exported to CSV via `--export-beam-loads-csv` (`wall_id,beam_id,overlap_mm,q_kN_per_m,total_kN`). This CSV is the audit trail; the loads themselves are authored into the model with one of the two modes below.

#### Load Authoring into the Model (Two Modes — see [references/load-authoring.md](references/load-authoring.md))

The engine computes loads; the model needs them written in. Two verified modes exist:

| Mode | Mechanism | Requires | Traceability |
|---|---|---|---|
| **1. Direct authoring (default)** | `NSBeam.Load = new List<NSBWLoad> { new DistributedLoad { Q = q } }` for 梁间荷载; `NSSlabCurveLoad` (`Curves` + `LoadSection = new SlabLineLoadDef { Q, B }`) added **after `SplitElements()`** (canonical slot: after `GenerateSlabs()`, before `GenerateFloorElements()`), or post-build `update_yjk_loads` → `AddSlabLineLoads` for 板上线荷载 | layout JSON only | per-beam / per-wall, exact |
| **2. `ConvertLoadFromOtherModel`** | `nsModel.ConvertLoadFromOtherModel(archiModel, loadParam)` derives 梁/板荷载 from architectural rooms + partition walls | a complete `NSArchiModel`: every room as an `NSSlab` outline, every partition as an `NSWall`, aligned to the structural grid/elevation (or an IFC via `NSIFCParser.ConvertIfcModel`) | derived inside NS, opaque |

Rules for mode 1 (mandatory):
- `q` for a beam = `Σ(partition_loads[].total_kn) / span_m` (full-span equivalent, because `DistributedLoad` is uniform over the whole span).
- The base class `NSBWLoad` has **no numeric property** (`Load`/`Q`/`Value` all fail to compile); the value lives on the derived class — use `DistributedLoad.Q` for beams and `SlabLineLoadDef.Q` / `.B` for slab curve loads.
- When a wall's equivalent area load (`partition_equiv_kpa`, already inside that slab's `dead`) is converted to a real line load, subtract it from slab `dead` in the same step — never count a wall twice.
- Slab line loads added through `update_yjk_loads` are erased by the next model rebuild; re-apply them after every push (in-model `NSSlabCurveLoad` authoring survives rebuilds).
- Host-slab matching has no geometry from NSMcp: match on the `(dead, live, thickness)` triple; skip (and report) duplicated signatures instead of guessing.
- `nsModel.BWloads` / `SlabLoadDefs` / `ColumnLoads` / `JointLoads` exist as model-level lists, but per-member authoring goes through `NSBeam.Load` and `NSSlabCurveLoad`.
- **Pre-YJK Structural Design Harmonization & Self-Check (`engineering_checks`)**: Automatically enforces column-node unification (`≤ 300 mm`), primary-vs-secondary beam depth hierarchy (`h_primary ≥ h_secondary + 50 mm`), cantilever span-to-depth (`L_cb / h ≤ 6.0`), slab span-to-thickness (`l_0 / h ≤ 35`), and roof slab minimums (`h ≥ 120 mm`, `roof_finish_kpa = 2.5 kPa`), exporting `engineering_checks` in validation and JSON reports.

### Step 4: Verify CAD Output

```powershell
python .agents/skills/structural-plan-layout-workflow/scripts/run_layout.py --config "<project_dir>/layout_config.json" --stage validate
```

**Gate**: `STATUS: OK`, `"passed": true`, non-empty layout (`axes >= 2`, `columns >= 1`, `main_beams >= 1`, `slabs >= 1`, `"validation_errors": []`), `"wall_aligned_failures": 0`, `"stair_intersections": 0`, `"opening_intersections": 0`, `"beams_missing_section": 0`, `"column_node_unification_violations": 0`, **`"axis_parallel_violations": 0`**, `"slab_coverage_passed": true` (`slab_area_coverage_ratio >= 0.85`, `closed_frame_length_ratio >= 0.80`), `"slabs_missing_loads": 0`, `"stair_live_mismatches": 0`, `"loads_passed": true`.

### Step 5: Build Live YJK Model via NSMcp (or Direct `NSModel` Without YJK)

Do **not** default to exporting an offline `.ydb` file. Build the structural model through **NSMcp** using `build_nsmodel.py`:

```powershell
python .agents/skills/structural-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<project_dir>/outputs/aligned_layout.json" --mode auto
```

What `--mode auto` does automatically (following NSMcp 5.0 contract, see [references/nsmcp-model-build.md](references/nsmcp-model-build.md)):
1. Queries `get_runtime_capabilities` on NSMcp (`http://127.0.0.1:52312/mcp`).
2. Generates a single nullable-safe, zero-reflection C# `NSModel` builder script (`using NSFramework.NSModel;`, `BasePlane`/`ZeroPlane` → `NSStdFloor` with `referencePlane`/`relatedPlane` → `AddElement(NSColumn/NSBeam/NSSlabDetails { Thickness, Dead, Live, RoomIsHole })` → `ClassifyFloorByTower() == 1` → `NSModel.SplitElements` → `GenerateSlabs()` → `GenerateFloorElements()`). When the payload carries `beams[].line_load_q`, the beam is emitted as `var b = new NSBeam { ... }; b.Load = new List<NSBWLoad> { new DistributedLoad { Q = q } }; nsModel.AddElement(b);` (see [references/load-authoring.md](references/load-authoring.md)).
3. Runs isolated **`stage="pretest"`** (`confirm: true`, `pretestPolicy: "required"`, never calls `NSYJKBuilder` in pretest) to obtain `PretestToken` (from `PretestToken` or `PretestReport.PretestToken`).
4. **If live YJK is available (`YjkHost == "available"` and `OpenProjectValid == true`)**: refreshes host project identity (`refresh_host_project_identity` + `get_active_project_context`), verifies `YjkRibbon.Group == "YJK_A1"` (建模), commits with `confirm: true`, `pretestPolicy: "required"`, `expectedHostProjectPath`/`expectedHostProjectGeneration`, and `hostUsings` + `hostCode` (`AbortCurrentCmdYJKBlocking2023` → `ExecuteFunctionInYJK(BuildYJKModelForAllProduct)` → `CommandYJKSave`), and verifies with `read_yjk_model(AllowNativeRefresh=true, expectedOpenProjectRoot=...)`.
5. **If YJK is NOT available (`YjkHost == "unavailable"`)**: commits the pure `NSModel` script card directly onto the Y-GAMA canvas (no host push) and verifies with `validate_card_output`.

If the calling agent talks to NSMcp via MCP tool calls instead of local HTTP, generate the ready-to-send MCP payloads offline and pass them to `compile_and_execute_script`:

```powershell
python .agents/skills/structural-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<project_dir>/outputs/aligned_layout.json" --mode emit-only --emit-cs "<project_dir>/outputs/build_nsmodel.cs" --emit-request-json "<project_dir>/outputs/nsmcp_requests.json"
```

**Gate**: `STATUS: OK`, `commit_phase == "succeeded"`, and verification (`read_yjk_model` or `validate_card_output`) succeeds. *(Only use legacy `scripts/export_ydb.py` when the user explicitly requests an offline `.ydb` file.)*

## References

- Exact step-by-step algorithms, thresholds, and output schemas: [references/step-by-step-algorithms.md](references/step-by-step-algorithms.md)
- NSMcp live-YJK and direct-NSModel build contract & recovery: [references/nsmcp-model-build.md](references/nsmcp-model-build.md)
- Load authoring into the model (direct `NSBeam.Load` / `NSSlabCurveLoad` vs `ConvertLoadFromOtherModel`): [references/load-authoring.md](references/load-authoring.md)
- `layout_config.json` schema, slab beam patterns, and layer tables: [references/config-and-layers.md](references/config-and-layers.md)
- Complete preserved script & module map: [references/tool-map.md](references/tool-map.md)
- Detailed wall-centerline and secondary-beam geometric rules: [references/wall-centerline-rules.md](references/wall-centerline-rules.md), [references/secondary-beam-rules.md](references/secondary-beam-rules.md)
- Troubleshooting, COM/DXF failure modes, and hard rules: [references/rules-and-troubleshooting.md](references/rules-and-troubleshooting.md)

## Required Final Report

Always report:
1. Target project folder, floor(s) processed, and confirmed layer mapping + slab beam pattern (`mode` & breakdown by `generation_source`)
2. Stage(s) executed and member counts (axes, columns + inherited count, main/validation/cantilever/edge/secondary beams, walls, slabs)
3. CAD validation result (`passed`, failure counts)
4. Model output mode (`live-yjk` vs direct `nsmodel` vs `emit-only`), card name/GUID, and NSMcp verification result
5. Load delivery mode (`direct` = `NSBeam.Load` + 板上线荷载, or `convert` = `ConvertLoadFromOtherModel`), how many 梁间荷载 / 板线荷载 were written, and the verification evidence (e.g. `.ymd` `tblLoadSect`/`tblLoadSeg` counts, `inspect_yjk_element_ids(ElementType='slablineload')`)
