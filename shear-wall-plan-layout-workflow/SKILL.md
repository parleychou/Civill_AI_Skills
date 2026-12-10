---
name: shear-wall-plan-layout-workflow
description: End-to-end AutoCAD and offline DXF shear-wall structural floor plan layout and NSMcp live-YJK / direct-NSModel build workflow for shear-wall and frame-shear-wall buildings across single or multiple floors. Use whenever the user asks to design or lay out a shear-wall structural plan, retrieve shear walls and end columns, generate link/coupling beams (连梁 LL), main beams (主梁), cantilever beams (悬挑梁), edge beams (封边梁), or recursive slab-driven secondary beams (次梁: 洞口/楼梯封边次梁、墙下次梁、单向次梁/双梁/十字梁/井字梁/自适应), surround architectural holes and stairs with perimeter beams without placing beams inside, validate/clear auto layers, or build the live YJK / NSModel shear-wall model via NSMcp (e.g., "布置剪力墙结构平面", "识别剪力墙", "生成连梁/主梁/悬挑梁/封边梁/次梁", "剪力墙平面布置", "剪力墙建模").
---

# Shear-Wall Plan Layout Workflow

Generate and validate structural floor plans for **shear-wall and frame-shear-wall structures** (AutoCAD COM or offline DXF via `ezdxf`), then build the **live YJK model through NSMcp** (or **direct `NSModel`** when YJK is absent). Always use the bundled CLI scripts below instead of writing ad-hoc COM or C# scripts from scratch.

> For pure column-supported frame structures (`structural_system: "frame"`), use sibling skill `structural-plan-layout-workflow`.

## Quick Command Map

Run commands from the workspace root with a Python 3.10+ interpreter that has `ezdxf` installed (plus `pyautocad` when using live AutoCAD COM; see `requirements.txt` — on Windows with multiple Pythons, prefer e.g. `py -3.12` or the interpreter containing `ezdxf`/`pyautocad`):

| Phase | Purpose | Command |
|---|---|---|
| 0. Inspect | Scan project DWG/DXF/YDB & layers, write starter config | `python .agents/skills/shear-wall-plan-layout-workflow/scripts/inspect_project.py --project-dir "<dir>" --dxf "<file.dxf>" --init-config shear_layout_config.json` |
| 1. Preflight | Validate config and AutoCAD COM connectivity | `python .agents/skills/shear-wall-plan-layout-workflow/scripts/run_shear_layout.py --config "<dir>/shear_layout_config.json" --stage preflight` |
| 2. Plan Layout | Generate shear walls, link/main/cantilever/edge/sub-beams, slabs & loads + JSON/CSV | `python .agents/skills/shear-wall-plan-layout-workflow/scripts/run_shear_layout.py --config "<dir>/shear_layout_config.json" --dxf "<file.dxf>" --stage all --slab-beam-mode auto --export-json outputs/shear_aligned_layout.json --export-beam-loads-csv outputs/beam_loads.csv` |
| 3. Validate | Verify zero interior hole/stair violations, wall alignment, sections | `python .agents/skills/shear-wall-plan-layout-workflow/scripts/run_shear_layout.py --config "<dir>/shear_layout_config.json" --dxf "<file.dxf>" --stage validate` |
| 4. Build Model | Build live YJK (`NSWall` + `NSBeam` + `NSColumn` + `NSSlabDetails`) via NSMcp | `python .agents/skills/shear-wall-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/shear_aligned_layout.json" --mode auto` |

## Required Workflow Sequence

### Step 0: Inspect Project & Confirm Layer Mapping

Run `inspect_project.py` (with `--dxf` and optional `--region-bbox xmin,ymin,xmax,ymax` for multi-floor combined sheets). XREF prefixes (`$0$` / `|`) are stripped automatically, and both `LINE` and `LWPOLYLINE` axes are supported.

Confirm with the user in `<project_dir>/shear_layout_config.json` before layout:
- **Layer mapping**: `axis`, `shear_wall`, `column`, `look_lines`, `opening`, `stair`, `infill_wall`, `door_window`, optional `roof_look_lines` and `room_text`.
- **Floors (low → high)**: `name`, `dwg`/`dxf`, `height` (mm), `std_flr`, `is_roof`, `region_bbox`.
- **Open-slab sub-beam mode**: `auto` | `one_way` (单次梁 / 单向次梁) | `double` (双次梁 / 双梁) | `one_way_multi` (单向多次梁) | `cross` (十字梁) | `grid` (井字梁) | `none`.

See [references/config-and-layers.md](references/config-and-layers.md) for the full JSON schema and layer tables.

### Step 1: Execute 6-Stage Shear-Wall Layout (Strict Dependency Order)

Full formulas, tolerances, and output schemas are in [references/step-by-step-algorithms.md](references/step-by-step-algorithms.md).

| Stage | Core Algorithm | Output Layers (`*_auto`) |
|---|---|---|
| 1. **Shear Walls, End-Columns & Wall Axes** (`shear-walls`) | Retrieve shear walls & RC columns FIRST: decompose I/L/T/Z/U/C/core closed polylines (and double-line pairs) into centerline limbs (`120–450 mm`), classify any standalone pier with **`L / B < 4.0`** (`min_dim >= 150 mm`) OR short thick stair/core limb (**`L ≤ 1000 mm, T ≥ 400 mm, L/T ≤ 2.0`**) as a **column** (not a wall) AND detect **embedded end-columns (`端柱`)** fused at shear-wall ends, generate **structural shear-wall axes (`SWAX-###`)** alongside architectural axes, **adapt every column's structural location point (`center`) to hosting axes/beam lines** (recording `EccX`/`EccY`), and **reset shear-wall endpoints that meet end-columns to those columns' adapted location points**. | `project_boundary_auto`, `grid_axis_auto`, `shear_wall_outline_auto`, `shear_wall_centerline_auto`, `shear_wall_id_auto`, `column_*_auto` |
| 2. **Link Beams & Main Beams** (`primary-beams`) | **Link beams (`LL-###`)**: couple collinear shear-wall limb ends across openings (`400–3800 mm`, width = wall thickness, depth `500–700 mm`). **Core-shaft auto-detection**: detect concrete elevator/MEP shaft pockets enclosed `>= 60%` by shear walls + link beams before main beams. **Main beams (`MB-###` / `MBV-###`)**: host BOTH columns, wall nodes, and **exact mid-wall intersections of non-parallel shear walls** onto architectural + shear-wall axes (so beams perpendicular to a wall terminate straight in the wall's body rather than bending to its end), plus dedicated wall-end↔column coupling (`800–9000 mm`) without penetrating holes, core shafts, or stairs. | `link_beam_line_auto`, `link_beam_id_auto`, `main_beam_line_auto`, `main_beam_id_auto`, `main_beam_validation_auto`, `beam_name_auto` |
| 3. **Cantilever Beams** (`primary-beams`) | Extend collinearly outward from free shear-wall ends and primary-beam supports to exterior `look_lines` (`700–3500 mm`, `CB-###`), avoiding holes/stairs and opposite supports. | `cantilever_beam_line_auto`, `cantilever_beam_id_auto`, `beam_name_auto` |
| 4. **Edge Beams** (`primary-beams`) | Subtract look-line segments parallel within `950 mm` of shear walls/main/link beams; split at cantilever tips & wall/beam hits; keep cantilever-supported chains and long perimeter edges (`EB-###`). | `edge_beam_line_auto`, `edge_beam_id_auto`, `beam_name_auto` |
| 5. **Infill Wall Centerlines** (`infill-walls`) | Extract non-structural partition/infill wall centerlines (`WALL-###`), bridge across `door_window` openings (`≤ 2300 mm`), and exclude segments already covered by shear walls. | `infill_wall_centerline_auto`, `infill_wall_id_auto` |
| 6. **Recursive Slab-Driven Sub-Beams, Joint Unification & Loads** (`sub-beams`) | Generate closed slabs from `shear_walls + primary_beams + sub_beams`. Recursively per slab: inspect **holes**, **stairs**, and **infill walls** → (a) skip full hole/stair slabs (ZERO beams inside), (b) surround unframed holes/stairs with perimeter trimmer beams (`hole_perimeter_beam` / `stair_perimeter_beam`) and recurse, (c) place highest-priority wall-aligned sub-beam (`wall_centerline`) and recurse, (d) apply open-slab pattern (`auto`/`one_way`/`double`/`cross`/`grid`) on clear oversized slabs. Run **Stage 7 Joint Review, Overlap Prevention & Column-Node Unification** (`joint_review.py`): merge close wall/beam joints within `< 2 × max(col_w, col_h)` of a column's location point while preserving element directions and aligning offsets (`ecc_x`/`ecc_y`, `beam_ecc`/`wall_ecc`), eliminate/trim overlapped or too-close parallel beams & walls (`< 350 mm` clearance), and run strict final **column-node unification (`≤ 300 mm`)** before rebuilding final slabs (`SLAB-###`, thickness `110–180 mm`, `room_is_hole`, `is_stair`). Finally run **Stage 8 Gravity Load Assignment** (`load_assignment.py`) to assign every slab's `dead`/`live` loads and deduplicate/assign partition-wall loads. | `secondary_beam_line_auto`, `secondary_beam_id_auto`, `beam_name_auto`, `slab_outline_auto`, `slab_id_auto`, `slab_thickness_auto` |

> **Hole & Stair Perimeter Rule (Mandatory)**: Every architectural hole (`opening_regions`) and stairwell (`stair_regions`) MUST be surrounded by walls/beams along its perimeter edges (`hole_perimeter_beam` / `stair_perimeter_beam` where unsupported), and **NO beam may ever pass inside a hole or stairwell interior**. See [references/recursive-subbeam-rules.md](references/recursive-subbeam-rules.md).
>
> **Axis-Parallel Hard Rule (`< 5°`, Mandatory)**: For EVERY shear wall and beam axis, if the angle between the element axis and the closest building axis is **`< 5.0°`**, the element MUST be aligned strictly parallel (`0.000°`) to that building axis (`enforce_axis_parallel_alignment` in `joint_review.py`, co-aligning perpendicular endpoints and collinear wall/column offsets within `0.5 × dim`, and blocking loop-closure snaps from re-introducing `(0.05°, 5.0°)` tilts). Elements intentionally angled `≥ 5.0°` are preserved. Validation enforces **`"axis_parallel_violations": 0`**.

### Roof Floor Principle (`is_roof: true` / `is_top_floor: true`)

When laying out the roof structural plan (`review_lower_walls_for_roof` in `floor_propagation.py` + `shear_layout_pipeline.py`):
1. **Review structural walls below the roof level**: For every structural shear wall in `lower_layout` inside the roof boundary that does not continue above the roof level, place a **roof structural beam directly above that lower wall** (`roof_beam_above_lower_shear_wall`, width `≥ wall_thickness`) and register its endpoints as vertical support nodes so roof primary beams connect cleanly.
2. **No walls above roof level → align roof beams above lower wall distribution**: When the roof plan has no infill/partition walls standing on the roof, review `lower_layout`'s wall distribution (`infill_wall_centerlines + replaced_infill_wall_centerlines`, aligned via axes) as reference walls so roof secondary beams align above the walls below (`roof_wall_below_reference`) — **without** charging lower-floor partition dead load onto the roof slab/beams.
3. **No reference walls at all → open-slab options**: When neither roof walls nor lower reference walls exist (or on remaining clear roof bays without walls below), lay out open-slab roof beams using **`十字梁` (`cross`)**, **`单次梁` (`one_way`)**, **`双次梁` (`double`)**, or **`auto`** (which automatically selects among `单次梁`/`双次梁`/`十字梁` by span and aspect ratio).

### Principle of Slab-Area Coverage & Disconnected-Joint Loop Closure (Mandatory)

Generated closed slabs MUST cover the majority of the architectural plan enclosed by the boundary beams and shear walls:
1. **Coverage Audit (`evaluate_slab_area_coverage`)**: Compare `slab_area_m2` against `reference_enclosed_area_m2` (the enclosed area obtained by virtually bridging any near-gaps `≤ 800 mm` in the framing network, with a framing-hull floor when `slabs == 0`) AND measure `closed_frame_length_ratio` (fraction of non-cantilever beam length bounding at least one closed slab). Gate: **`slab_area_coverage_ratio ≥ 0.85`**, **`closed_frame_length_ratio ≥ 0.80`**, and **`slab_coverage_passed: true`**.
2. **Automatic Disconnected-Joint Repair (`close_disconnected_slab_loops`)**: Whenever joint merges, column-node unification, overlap trimming, or exterior look-line offsets leave open/dangling degree-1 beam endpoints close to another beam/wall/column, repair them in strict direction-preserving priority order (iterating up to 3 passes, never entering hole/stair interiors and never tilting shear walls):
   - **Priority 1 — Axial T-Extension & Two-Way Axial Corner Closure (`0°` tilt)**: extend a dangling beam axially onto a crossing wall/beam (or extend two orthogonal boundary beams axially to their exact corner intersection). If the beam endpoint was pinned to a non-wall-locked column whose cross-section encompasses the intersection, co-relocate the column's location point and update `EccX`/`EccY` so column + beams stay unified on one FE node.
   - **Priority 2 — Collinear Facing-Endpoint Bridge (`0°` tilt)**: bridge collinear facing endpoints within `gap_tol` (`lateral ≤ 40 mm`).
   - **Priority 3 — Small-Angle Snap**: snap remaining tiny gaps (`≤ snap_tol`) onto the nearest segment/node when angle distortion `≤ max_angle_deg`.
   - **Adaptive Recovery Pass**: if coverage is still `< 0.85` or disconnected joints remain after the initial pass (`gap_tol = 350 mm`), escalate automatically to a recovery pass (`gap_tol = 600 mm`, `snap_tol = 300 mm`, `max_angle_deg = 8°`) and rebuild slabs. If coverage still fails, fail validation and report the exact `remaining_disconnected_joints`.

### Principles of Adding Gravity Loads (Mandatory — GB 50009 / YJK)

Every floor layout and exported JSON MUST compute and validate complete floor gravity loads (`loads` config section in `shear_layout_config.json`):

1. **Slab Dead Load (`dead`, kN/m²)** on every non-hole slab (`room_is_hole == false`):
   `dead = γ_c × (thickness_mm / 1000) + finish_kpa + ceiling_kpa + partition_equiv_kpa`
   Default residential parameters: `γ_c = 25.0 kN/m³`, `finish_kpa = 1.5`, `ceiling_kpa = 0.4` (so a 110 mm slab has base `dead ≥ 4.65 kPa`; holes get `0.0`).
2. **Slab Live Load (`live`, kN/m²)** priority order (per GB 50009-2012):
   - **Stair slab (`is_stair == true`)**: `RoomIsHole = false`, `live = 3.5 kPa` (never leave stair slabs unloaded or zero-live unless `--stair-as-hole` is explicitly requested).
   - **Room text match (`room_texts`)**: highest-value matching keyword inside slab polygon (`卧室/客厅/厨房/卫生间: 2.0`, `阳台/走道/门厅: 2.5`, `楼梯间/电梯厅/前室: 3.5`, `设备: 5.0`, `机房: 7.0`, `不上人屋面: 0.5`, `上人屋面/屋面: 2.0`).
   - **Exterior cantilever / balcony fallback**: slab centroid outside vertical-support core bbox by `> 500 mm` → `2.5 kPa` (`balcony_live_kpa`).
   - **Default habitable floor**: `2.0 kPa` (`default_live_kpa`).
3. **Partition-Wall vs. Beam 3-Way Deduplication & Line Loads**:
   - Compute strict **collinear projection overlap** between each infill partition wall and every structural beam (`|angle| ≤ 12°` AND **both** beam endpoints within `≤ 300 mm` perpendicular distance of the wall line — never midpoint distance, so orthogonal/crossing walls are never misclassified).
   - **Full beam coverage (`covered / L ≥ 0.90`, `allow_beam_replacing_wall: true`)**: beam replaces the partition wall (wall moves to `replaced_infill_wall_centerlines` so no duplicate wall+beam exists; `wall_aligned_failures` validates against active + replaced walls). Covering beam(s) receive line load `q = partition_unit_kpa × max(0.5, H_story − h_beam)` kN/m (default `partition_unit_kpa = 2.2 kPa`).
   - **Partial beam coverage (`0 < covered / L < 0.90`)**: covered portion assigns line load `q` to the beam; uncovered portion converts to equivalent slab dead load `q_eq = (partition_unit_kpa × max(0.5, H_story − h_slab) × L_rem) / A_slab` added to the host slab's `dead`.
   - **No beam underneath (`covered == 0`)**: entire partition wall weight converts to equivalent slab dead load `q_eq` on the host slab.
4. **Beam Line-Load Export (YJK/NSMcp Fallback)**:
   - Because NSMcp `NSBWLoad` does not publicly expose numeric `Q/Q1/X/X1` properties, every beam stores `partition_load_kn_m`, every floor JSON stores `partition_loads[]` + `load_summary`, and `--export-beam-loads-csv` writes `wall_id,beam_id,overlap_mm,q_kN_per_m,total_kN` for YJK batch import.
5. **Pre-YJK Structural Design Harmonization & Self-Check (`engineering_checks`)**:
   - Before load assignment, `harmonize_structural_sections()` enforces primary-vs-secondary beam depth hierarchy (`h_primary ≥ h_secondary + 50 mm`), cantilever span-to-depth ratio (`L_cb / h ≤ 6.0`), slab span-to-thickness ratio (`l_0 / h ≤ 35`), and roof slab minimum thickness (`≥ 120 mm`, with `roof_finish_kpa = 2.5 kPa`).
   - Validation and JSON export include `engineering_checks` (`secondary_deeper_than_primary_count`, beam `L/h` ranges, max slab `l_0/h`, average dead/live `kN/m²`, and total floor gravity load `kN`).

### Step 2: Validate Layout & Regression Tests

Run `--stage validate`. **Gate**: `STATUS: OK`, `"passed": true`, non-empty layout (`axes >= 2`, `shear_walls + columns >= 1`, `beams >= 1`, `slabs >= 1`, `"validation_errors": []`), `"stair_interior_violations": 0`, `"opening_interior_violations": 0`, `"wall_interior_violations": 0`, `"beam_wall_overlap_violations": 0`, `"beam_beam_overlap_violations": 0`, `"column_node_unification_violations": 0`, **`"axis_parallel_violations": 0`**, `"wall_aligned_failures": 0`, `"beams_missing_section": 0`, **`"slab_coverage_passed": true` (`slab_area_coverage_ratio >= 0.85`, `closed_frame_length_ratio >= 0.80`)**, **`"slabs_missing_loads": 0`, `"stair_live_mismatches": 0`, `"loads_passed": true`**. Also reports `slab_area_m2`, `reference_enclosed_area_m2`, `closed_loop_repairs_count`, `remaining_disconnected_joints_count`, `loaded_slab_area_ratio`, `partition_walls_replaced_by_beam`, `beam_load_count`, `beam_load_total_kn`, `unclosed_perimeter_beams`, `merged_joints_count`, and `remaining_close_joints_count`. Multi-floor DXF runs propagate lower-floor columns upward, report `wall_continuity_ratio`, and project sub-beams to roof slabs when `is_roof: true`.

Engine regression suite: `python .agents/skills/shear-wall-plan-layout-workflow/scripts/engine/tests/test_shear_wall_layout.py -v`

### Step 3: Build Live YJK / Direct NSModel via NSMcp (5.0 Contract)

Run `scripts/build_nsmodel.py --layout-json "<dir>/outputs/shear_aligned_layout.json" --mode auto` (or `--mode emit-only --emit-cs ... --emit-request-json ... --export-beam-loads-csv ...` when NSMcp is offline). Emits `using NSFramework.NSModel;`, `NSWallSection` + `NSWall` (top-edge `LineCurve` at `z_top`), `NSColumn(true)` (with `Eccx`/`Eccy`), `NSBeam`, and `NSSlabDetails` (at guaranteed `interior_point`, with `Thickness`, `Dead`, `Live`, and `RoomIsHole`), using NSMcp 5.0 `confirm: true`, `pretestPolicy: "required"`, `refresh_host_project_identity`, and `expectedHostProjectPath`/`expectedHostProjectGeneration`. See [references/nsmcp-model-build.md](references/nsmcp-model-build.md).

## References

- Step-by-step algorithms, formulas, and section tables: [references/step-by-step-algorithms.md](references/step-by-step-algorithms.md)
- Recursive slab-driven sub-beam & hole/stair framing rules: [references/recursive-subbeam-rules.md](references/recursive-subbeam-rules.md)
- Config JSON schema, CAD input layers, and `*_auto` output layers: [references/config-and-layers.md](references/config-and-layers.md)
- NSMcp `NSWall` + `NSBeam` + `NSSlabDetails` contract: [references/nsmcp-model-build.md](references/nsmcp-model-build.md)
