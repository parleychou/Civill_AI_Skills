# Script Map

All paths below are relative to this skill directory (`.agents/skills/structural-plan-pingfa-recognition/`).

## Top-Level Weak-Model-Friendly CLIs

| Script | Purpose |
| --- | --- |
| `scripts/inspect_draft.py` | Scans project folder DWGs & YDB standard floors, optionally inspects live AutoCAD layers/blocks/Pingfa text samples (`--inspect-cad`), and writes a starter config (`--init-config`) |
| `scripts/run_pingfa_pipeline.py` | Unified stage runner (`--config`, `--stage ...`) printing structured JSON + binary `STATUS: OK` / `STATUS: FAILED` |

## Core Engine (`scripts/engine/`)

| Script | Stage / Role |
| --- | --- |
| `scripts/engine/pingfa_config.py` | Multi-project config loader, `$0$`/`XREF|` layer matcher, recursive WCS block entity iterator, AutoCAD COM retry & layer helpers |
| `scripts/engine/pingfa_parser.py` | Enhanced 16G101-1 structural draft parser (beam/column/slab marks, CAD rebar symbol decoder, stirrup & longitudinal area calculators, alternating slab bar calculator, circled support bar parser) |
| `scripts/engine/clear_generated_entities.py` | `clear` — deletes all `*_auto` entities in target DWGs |
| `scripts/engine/axis_recognition.py` | Pure axis clustering & numbering algorithm |
| `scripts/engine/recognize_and_draw_axes.py` | `axes` — extracts grid lines & draws `grid_axis*_auto` |
| `scripts/engine/column_recognition.py` | Pure column geometry, nearest-axis & sorting algorithm |
| `scripts/engine/recognize_and_draw_columns.py` | `columns` — extracts columns & `KZ` marks, draws `column_*_auto` |
| `scripts/engine/generate_column_index.py` | `column-index` — builds `column_index_for_beams.json` & `.md` |
| `scripts/engine/beam_recognition.py` | Pure parallel double-line beam pairing algorithm |
| `scripts/engine/recognize_and_draw_beam_centerlines.py` | `beam-centerlines` — pairs beam lines & draws `beam_centerline_auto` |
| `scripts/engine/pair_leftover_beam_lines.py` | `beam-leftover` — re-pairs lines parked on `beam_unpaired_auto` and appends recovered beams |
| `scripts/engine/extract_beam_texts.py` | `beam-texts` — extracts 16G101-1 beam annotations & leaders |
| `scripts/engine/match_insitu_annotations.py` | `insitu` — binds every in-situ annotation to its span (staged widening, width/rotation guards) → `insitu_match_result.json` |
| `scripts/engine/rebuild_beam_span_mapping.py` | `beam-spans` — rebuilds beam families & span labels (`KL1-1`, `KL1-a1`, etc.); consumes the `insitu` bindings first |
| `scripts/engine/draw_rebuilt_beam_labels.py` | `beam-labels` — draws `beam_segment_mark_auto` |
| `scripts/engine/draw_beam_runs_from_rebuilt_spans.py` | `beam-runs` — extends/clamps beam ends to supports & draws `beam_run_auto` |
| `scripts/engine/anchor_beam_endpoints.py` | `beam-anchor` — re-anchors endpoints on the beam's own axis (column projection / support centreline) and redraws both axis layers |
| `scripts/engine/rebuild_beam_segment_marks.py` | `beam-marks` — merges concentrated + in-situ beam rebar & symmetric support borrowing |
| `scripts/engine/reconnect_beam_annotations.py` | `beam-annotations` — groups cross-beam same-span notes on `beam_annotation_auto` |
| `scripts/engine/recognize_and_draw_slabs.py` | `slabs` — polygonizes `beam_run_auto`, binds `LB/WB/XB` & support bars |
| `scripts/engine/build_ydb_to_dwg_column_alignment.py` | `ydb-align` — YDB-to-DWG column translation `(tx, ty)` |
| `scripts/engine/beam_section_check.py` | `beam-section-check` — compares YDB `tblBeamSeg` sections vs DWG beams |
| `scripts/engine/slab_alignment_check.py` | `slab-align-check` — compares YDB `tblSlab` thicknesses vs DWG slabs |
| `scripts/engine/beam_rebar_check.py` | `beam-rebar-check` — checks beam longitudinal & stirrup rebar vs calc DWG |
| `scripts/engine/slab_rebar_check.py` | `slab-rebar-check` — checks slab bottom, top support (`T: + support`), and `L/4` bar length vs calc DWG |
| `scripts/engine/verify_auto_layers.py` | `verify-auto-layers` — counts entities on all `*_auto` layers |
| `scripts/engine/verify_beam_family_rules.py` | `verify-beam-family` — verifies beam span numbering completeness |
| `scripts/engine/verify_beam_run_supports.py` | `verify-beam-supports` — verifies every non-cantilever beam endpoint has a real support |
| `scripts/engine/run_full_plan_check_workflow.py` | One-click full workflow script |

## Unit Tests (`scripts/engine/tests/`)

| Script | Coverage |
| --- | --- |
| `scripts/engine/tests/test_axis_recognition.py` | Axis clustering, alpha labels, coordinate ordering |
| `scripts/engine/tests/test_column_recognition.py` | Nearest axis, rectangle geometry, numbering sort |
| `scripts/engine/tests/test_beam_recognition.py` | Horizontal, vertical, diagonal beam pairing & column snapping |
| `scripts/engine/tests/test_beam_run_support_logic.py` | Column bbox clamping, deeper-beam support selection, backtrack & overrides |
| `scripts/engine/tests/test_pingfa_enhancements.py` | 16G101-1 parser (`Lg/JZLg/KBL/TZL`, haunches, dual-leg & end-count stirrups, non-anchoring `2(-2)/4`, alternating slab bars `Φ10/12@100`, `X/Y` bottom & `T: + support` axis mapping, `$0$`/`XREF|` layer matching, config loading) |
