# Structural Plan Layout Tool Map

All paths are relative to `.agents/skills/structural-plan-layout-workflow/`.

## Primary CLI Entrypoints (Use These First)

| Script | Role |
|---|---|
| `scripts/inspect_project.py` | Scan project folder (DWG/DXF/IFC/YDB), inspect live AutoCAD layers (`--inspect-cad`) or offline DXF layers (`--dxf`, incl. nested blocks, `$0$`/`|` XREF prefixes & floor titles), and generate starter `layout_config.json`. |
| `scripts/run_layout.py` | Single-floor and multi-floor AutoCAD / offline DXF (`--dxf`, `--out-dxf`, `--region-bbox`) layout runner (`--stage preflight\|axes-columns\|primary-beams\|walls\|secondary-beams\|all\|validate\|clear-secondary\|clear-all`), supports all slab beam patterns (`--slab-beam-mode`) and `--export-json`. |
| `scripts/build_nsmodel.py` | **Primary model output builder**: builds live YJK model via NSMcp (`--mode live-yjk`), builds `NSModel` directly without YJK (`--mode nsmodel`), auto-detects (`--mode auto`), or emits standalone C# + MCP JSON payloads (`--mode emit-only`). Authors member loads too: `beams[].line_load_q` -> `NSBeam.Load = { new DistributedLoad { Q } }`, `floors[].slab_line_loads[]` -> `NSSlabCurveLoad.AddSlabLoad(curves, new SlabLineLoadDef { Q, B })` (see `references/load-authoring.md`). |
| `scripts/export_ydb.py` | *(Optional fallback only when offline `.ydb` is explicitly requested)* Exports single/multi-floor `.ydb` and runs bundled validator. |

## Bundled Self-Contained Engine (`scripts/engine/`)

### Core Pure-Python Layout Modules (All 15 Modules Preserved & Upgraded)
- `project_config.py` — Multi-project JSON config loader, `connect_autocad()` multi-version ProgID fallback, `strip_layer_prefix()` (`$0$`/`|`), layer & slab-beam normalization, floor specs (incl. optional `region_bbox`).
- `dxf_cad_io.py` — Offline `ezdxf` geometry extractor & `*_auto` DXF writer with recursive `INSERT` block expansion, `$0$`/`|` XREF prefix stripping, floor-title detection, and `region_bbox` cropping.
- `autocad_open.py` — Connect to running AutoCAD (`25`, `24.3`, `24.2`, `24.1`, `24`, `23.1`, `23`, `22`) and open target DWG.
- `floor_naming.py` — Normalizes floor prefixes (`1F`, `F1`, `B1F`, `R1F`, `RF`, `18层`, `2F2.dwg`).
- `cad_axes_columns.py` — Axis normalization, convex-hull boundary (`+2000 mm`), column detection, region detection.
- `main_beam_layout.py` — Main beams from hosted axes, mutual nearest-column validation repair, span-based sections.
- `cantilever_layout.py` — Collinear cantilever beam ray-cast (configurable look-line layers) and section assignment.
- `edge_beam_layout.py` — Look-line edge beams (configurable layers), main-beam overlap subtraction, cantilever pruning, sections.
- `wall_centerline.py` — Raw wall merge, parallel face pairing (`80–300 mm`), iterative door/window bridging.
- `slab_topology.py` — Beam intersection splitting, planar face tracing, short/long span direction inference.
- `secondary_beam_layout.py` — Recursive wall-aligned secondary beams + multi-pattern open-slab beams (`one_way`, `double`, `one_way_multi`, `cross`, `grid`, `auto`, `none`).
- `floor_alignment.py` — Axis-based `(dx, dy)` translation alignment across floors.
- `floor_column_propagation.py` — Recursive low-to-high column inheritance and eccentricity (`EccX`/`EccY`).
- `top_floor_beam_inheritance.py` — Roof column inheritance, lower-floor secondary-beam projection, and configurable slab-pattern fallback.
- `floor_layout_pipeline.py` — End-to-end single-floor pipeline assembly (`build_floor_layout`).

### Preserved AutoCAD Draw / Clear / Inspect / Export Scripts (`scripts/engine/tools/`)
- **Draw & Run**: `draw_axes_and_columns.py`, `draw_primary_main_beams.py`, `draw_primary_with_edge_beams.py`, `draw_main_beams.py`, `draw_secondary_beams.py`, `draw_wall_centerlines.py`, `draw_slab_wall_debug.py`, `redraw_without_edge_beams.py`, `run_plan_layout_workflow.py`, `run_multi_floor_layout.py`
- **Clear**: `clear_secondary_beams.py`, `clear_auto_beams.py`, `clear_generated_plan_artifacts.py`
- **Validate & Inspect**: `validate_secondary_beams.py`, `inspect_layer_entity_counts.py`, `inspect_axis_boundary.py`, `inspect_lookline_regions.py`, `inspect_wall_sources.py`, `inspect_wall_centerline_ids.py`, `inspect_secondary_beams.py`, `inspect_slab_secondary_hits.py`, `inspect_slab_wall_candidates.py`, `inspect_root_slab_recursive_chain.py`, `inspect_7f_vs_6f_secondary.py`, `inspect_ydb_schema.py`
- **Optional Offline YDB Export**: `export_plan_to_ydb.py`, `export_multi_floor_ydb.py`, plus `ydb/yjk_db.py`, `ydb/validate_yjk_db.py`, and `assets/mini.ydb`.
