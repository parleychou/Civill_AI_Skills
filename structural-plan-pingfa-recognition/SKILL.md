---
name: structural-plan-pingfa-recognition
description: End-to-end 16G101-1 structural floor plan (平法施工图) recognition and plan-checking workflow in AutoCAD across multiple projects. Use whenever the user asks to inspect a structural CAD draft, recognize axes/columns/beams/beam-marks/rebar/slabs, parse Pingfa annotations (KL/WKL/KBL/KZL/L/Lg/XL/JZL/LB/WB/XB), generate `_auto` verification layers, check beam sections and slab thicknesses against a YJK `.ydb` model, or check beam and slab reinforcement against calculation-book DWGs (e.g., "识别结构平面图", "平法识别", "梁柱板校审", "梁截面校审", "板厚校审", "梁配筋校审", "板配筋校审").
---

# Structural Plan Pingfa Recognition & Checking Workflow

Follow this exact, deterministic workflow. Every script is self-contained inside this skill directory and driven by a project-specific `pingfa_config.json`. Never hardcode legacy project paths, DWG filenames, block names, or floor numbers.

All commands below assume you run from the **target project folder** and set `$SKILL` to this skill's directory:

```powershell
$SKILL = "E:\2026\20261206_03thape_AI_tutorials\.agents\skills\structural-plan-pingfa-recognition"
```

---

## Core Guardrails (Read Before Starting)

1. **Always inspect before editing or drawing.** Never guess layer names, block names, DWG names, or YDB standard floor numbers.
2. **Every command prints a binary gate line:** `STATUS: OK` or `STATUS: FAILED`. If a stage prints `STATUS: FAILED`, **STOP**, read the JSON error, fix `pingfa_config.json` or AutoCAD state, and re-run that stage before proceeding.
3. **All generated CAD entities live on `*_auto` layers only.** Never delete or modify original drawing layers.
4. **Never skip `beam-runs` before `slabs`.** Slabs are polygonized exclusively from `beam_run_auto` (support-adjusted beam axes), NOT from raw `beam_centerline_auto`.
5. **Apply 16G101-1 priority rules** (details in [pingfa-draft-recognition-guide.md](references/pingfa-draft-recognition-guide.md)):
   - Beam rebar priority: `additional/local detail > in-situ override (原位标注) > concentrated mark (集中标注) > geometry`.
   - **In-situ section beats the concentrated section. Always.** If a span carries an in-situ `b×h` (or `b×h` written on the second line of an annotation block that is NOT the concentrated mark), that value wins for that span, even when the concentrated mark says otherwise. A beam may therefore hold `400×750` in one span and `400×600` in the next — that is 变截面, not an error.
   - **Every in-situ annotation must be bound to a beam span.** An in-situ annotation is drafted *beside the beam edge*, so matching is an active search, never a nearest-point lookup: run the `insitu` stage, and treat any `orphan` it reports as a defect to resolve (widen the search band, add a manual override, or record why it is legitimately unbound). Never let an annotation disappear silently.
   - Slab top support steel = `top through rebar (T:) + support non-through bar`, aligned to the perpendicular span axis (`left/right` edges → X-axis; `top/bottom` edges → Y-axis).
   - Never confuse hanger bars (`吊筋`) or additional stirrups (`8Φ10(2)`) at beam-beam crossings with main longitudinal beam rebar.
6. **Anchor by level, and never rotate the axis.** The axis direction is fixed by the drawn double-line centreline (parallel to the edge lines) — a beam may translate but must never tilt.
   - **Primary beam (`KL`/`WKL`/…)** — the axis must **pass through the column centre**. The centre usually sits a little off the drawn midline (梁偏心), so the whole axis is **translated** sideways by that offset; the endpoints then sit on the column centres. Verify: perpendicular distance from each end column centre to the axis ≈ 0.
   - **Secondary beam (`L`/`LL`/…)** — each endpoint goes to the **centreline of the beam that supports it**, preferring a primary beam, then the wider beam (上一级次梁). Verify: the endpoint lies on that beam's centreline, not on its edge.
   - **Cantilever / free end** — keep the raw geometric end.
   Snapping one endpoint at a time straight onto a column centre (up to half a column off-axis) is what skews X-direction secondary beams; a pure lateral translation of the whole axis is the only allowed correction.
7. **`(Na)` / `(Nb)` are not span counts alone — they declare cantilever ends.** In `KL5(7a)` the `a` means **one end is cantilevered** and `b` means **both ends are cantilevered**; the cantilever is drawn as its own segment outside the last column and is **not** one of the 7 supported spans. Numbering is therefore `<mark>-a1` + `1..7` (+ `<mark>-b1`) for `7a`/`7b`. If the cantilever segment is missing from the run, every label after it shifts one span — so `beam-spans` must actively pull the free-ended segment in (`attach_cantilever_segments`) and then renumber around it (`fix_cantilever_labels`). Verify by checking the group count equals `normal + cantilever`.
8. **A leftover beam line is a lost beam.** Every line parked on `beam_unpaired_auto` must be re-paired by `beam-leftover`; a lost beam also loses its beam number, so `verify-beam-family` will then report a mark with no span.
9. **Only a real support ends a span — an equal-depth crossing never does (十字梁 / 井字梁).** A drawn beam is broken at *every* crossing, but a break is not automatically a span boundary. The joint between two collinear segments ends the span only when:
   - a **column** sits on the joint, **or**
   - the crossing beam is **deeper** than the beam being read (`h_cross − h_current ≥ 50 mm`) — equal depth means the two beams support each other and the span runs straight through, **or**
   - the two sides are drawn with **different sections** (原位标注 wins, so `300×700` next to `300×550` is two different spans).
   A crossing beam only counts when it **actually reaches the joint** (projection parameter inside the drawn segment) — never judge by the infinite extension of a beam that stops short. Never merge across a main beam (`KL`) crossing just to reach a declared count; only crossings with a deeper *secondary* beam may be merged back, weakest first, and only as far as the concentrated mark `(n)` declares.
10. **A segment belongs to exactly one run, and parallel copies are separate beams.** The same mark is often used on two parallel beams (e.g. `L7` drawn twice 2.8 m apart, `L10` twice 2.7 m apart). Cluster each family into physical beam lines (parallel **and** offset > 1 m ⇒ another beam) and give every line its own run and its own span numbering. A bent beam (angle gap > 6°) and small anchoring offsets stay on one line.
11. **A bend of less than 15° is a 折线连续梁, not a new beam.** Two segments whose endpoints meet (gap ≤ `max(b) + 300 mm`) and whose axes differ by **less than 15°** are the *same* continuous beam — the drawing simply kinks it (e.g. `L14` / `L15` / `L16` / `L13` are drawn at 100.9° against a 90° axis). Such a piece:
    - must be collected into the family even when the angle gap exceeds the 10° chain tolerance;
    - must join the **line it physically continues**, never an arbitrary parallel line;
    - may **never be dropped by span trimming** — the bent piece legitimately adds a span beyond the declared `(n)`, so report the extra span instead of silently discarding a real beam segment;
    - but the bend itself is **not** a support — whether the span breaks there is still decided by guardrail 9 (column / deeper crossing / section change).
    The exception: a segment that carries **its own concentrated mark** is its own beam and is never absorbed by a neighbour just because the two meet at a shallow angle.

---

## Step 0: Inspect Project Files & Live AutoCAD Draft

Run the inspector first to discover all structural DWGs, calc DWGs, `.ydb` standard floors, and (when AutoCAD is open with the structural plan active) actual CAD layers, blocks, and Pingfa text samples:

```powershell
# 0A. Scan folder only (works even when AutoCAD is closed)
python "$SKILL\scripts\inspect_draft.py" --project-dir . --init-config .\pingfa_config.json

# 0B. Scan folder + live AutoCAD layers/blocks/Pingfa text samples (RECOMMENDED when AutoCAD is open)
python "$SKILL\scripts\inspect_draft.py" --project-dir . --inspect-cad --init-config .\pingfa_config.json
```

**What to verify in the JSON output:**
- `project_scan.dwgs`: identify `main_dwg`, optional `beam_calc_dwg`, and optional `slab_calc_dwg`.
- `project_scan.ydbs[*].std_floors`: identify which `floor_no` / `stdflr_id` matches the structural plan floor.
- `live_autocad.pingfa_layer_summary`: confirm which normalized layers contain `beam:*`, `slab*`, and `column_mark:*` texts.
- `live_autocad.top_normalized_layers`: confirm axis, column, beam-line, and slab-rebar layers.

---

## Step 1: STOP & CONFIRM `pingfa_config.json`

Open and review the generated `pingfa_config.json` (schema in [config-and-layers.md](references/config-and-layers.md)).

Present a short summary table to the user and **wait for confirmation** before running CAD drawing stages if any of the following is ambiguous:
- `main_dwg` (exact filename open in AutoCAD)
- `layers.axis`, `layers.column`, `layers.beam_line`, `layers.beam_text`, `layers.slab_text`, `layers.slab_rbar`
- `blocks.*` (leave `[]` to scan ModelSpace + all nested blocks recursively; only fill if the DWG has multiple floor plans side-by-side in separate blocks!)
- `ydb_path` and `ydb_floor_no` / `ydb_stdflr_id` (if doing YDB section/thickness checks)
- `beam_calc_dwg` and `slab_calc_dwg` (if doing rebar checks)

Run preflight to confirm AutoCAD connection and open documents:

```powershell
python "$SKILL\scripts\run_pingfa_pipeline.py" --config .\pingfa_config.json --stage preflight
```

**Gate:** Must print `STATUS: OK` and list `main_dwg` inside `open_documents`.

---

## Step 2: Run Structural Plan Recognition Stages (In Exact Order)

For weakest-model reliability, run **stage by stage** (or run `--stage all-recognize` once `pingfa_config.json` is verified) and check the gate after each stage:

| Order | Command `--stage` | What It Recognizes & Draws | Gate / Expected Check |
| --- | --- | --- | --- |
| 2.1 | `clear` | Deletes all `*_auto` entities in target DWGs | `STATUS: OK` |
| 2.2 | `axes` | Extracts grid lines → clusters X (`1,2,3...`) & Y (`A,B,C...`) → `grid_axis_auto`, `grid_axis_id_auto` | `vertical_count > 0` and `horizontal_count > 0` |
| 2.3 | `columns` | Extracts closed column polylines & `KZ/ZHZ/XZ/LZ/QZ` marks → `column_outline_auto`, `column_mark_auto`, `column_id_auto` | `column_count > 0` |
| 2.4 | `column-index` | Computes `beam_support_point` (axis intersection if inside column, else column center) → `column_index_for_beams.json` | `column_count` matches Step 2.3 |
| 2.5 | `beam-centerlines` | Pairs parallel double beam lines (`width_min..width_max`) → `beam_centerline_auto`, `beam_id_auto`, `beam_unpaired_auto` | `centerline_count > 0`; inspect `unpaired_count` if high |
| 2.6 | `beam-leftover` | Re-pairs every line parked on `beam_unpaired_auto` (angle ≤2°, offset inside width range, overlap ≥45%) and appends the recovered beams to `beam_centerline_result.json`; consumes the lines it used | `paired > 0` when `unpaired_count > 0`; `unresolved_lines == 0` (or explained) |
| 2.7 | `beam-texts` | Extracts 16G101-1 beam marks (`KL/WKL/KBL/KZL/TZL/L/Lg/XL/LL/JZL/JZLg`), sections, stirrups, rebar & attaches leaders → `beam_texts_result.json` | `mark_count > 0` |
| 2.8 | `insitu` | Binds **every** in-situ annotation to its beam span (staged widening: span+offset → widened → nearest) → `insitu_match_result.json` | `orphan_count == 0`; review `weak_count` |
| 2.9 | `beam-spans` | Rebuilds beam families & span labels (`KL1-1`, `KL1-a1`, `L5-2`) by leader anchor + column/main-beam supports; **consumes the `insitu` bindings first** (`原位 > 集中标注`); attaches the free-ended cantilever segment for `(Na)`/`(Nb)` and numbers `a1 / 1..n / b1` around it → `beam_span_rule_rebuild_result.json` | `formal_segment_count / total_segment_count`; group count per run == `normal + cantilever`; per-span sections may legitimately differ (变截面) |
| 2.10 | `beam-labels` | Draws span labels + sections on `beam_segment_mark_auto` | `drawn_label_count > 0` |
| 2.11 | `beam-runs` | Extends/clamps beam endpoints to real column or deeper-beam supports → `beam_run_auto`, `beam_run_id_auto`, `beam_run_rebuild_result.json` | `drawn_run_count == total_segment_count` |
| 2.12 | `beam-anchor` | Re-anchors every endpoint **along the beam's own axis** (column centre projected onto the axis / supporting beam centreline), rewrites `beam_run_rebuild_result.json` and redraws `beam_centerline_auto` + `beam_run_auto` | `re-anchored > 0`; afterwards check the axis deviation is `0 mm` |
| 2.13 | `beam-marks` | Merges concentrated + in-situ top/bottom/stirrup/side-torsion rebar + borrows symmetric support bars → `beam_segment_mark_result.json` | Check `待确认` count |
| 2.14 | `beam-annotations` | Groups same-span cross/T-beam segments into one span-level multiline MText on `beam_annotation_auto` | `annotation_group_count > 0` |
| 2.15 | `slabs` | Polygonizes `beam_run_auto`, matches `LB/WB/XB` marks, parses slab schedule + inline marks + support negative bars → `slab_*_auto` | `slab_count > 0` |

Run individually:
```powershell
python "$SKILL\scripts\run_pingfa_pipeline.py" --config .\pingfa_config.json --stage axes
```
Or run all 15 recognition stages in one shot:
```powershell
python "$SKILL\scripts\run_pingfa_pipeline.py" --config .\pingfa_config.json --stage all-recognize
```

---

## Step 3: Run Model & Calculation-Book Checks (Optional per Available Inputs)

Only run checks whose inputs exist in `pingfa_config.json` (the runner automatically skips unconfigured checks when using `--stage all-check`):

| Order | Command `--stage` | Requires | What It Checks & Draws |
| --- | --- | --- | --- |
| 3.1 | `ydb-align` | `ydb_path` + `ydb_floor_no` | Column-based translation `(tx, ty)` from YDB to DWG → `ydb_align_*_auto` |
| 3.2 | `beam-section-check` | Step 3.1 | Matches YDB `tblBeamSeg` to DWG beams (≥70% overlap), compares `b×h` (±20 mm) → `beam_section_check_*_auto` |
| 3.3 | `slab-align-check` | Step 3.1 + Step 2.12 | Matches YDB `tblSlab` center/polygon to DWG slabs, compares thickness (ignoring `0`/`9999`) → `slab_align_*_auto`, `slab_check_*_auto` |
| 3.4 | `beam-rebar-check` | `beam_calc_dwg` open in AutoCAD | Aligns calc columns (`砼柱`), compares `Gx-y` stirrups & `L-M-R` top/bottom rebar areas (cm²) → `beam_rebar_check_*_{pass,fail}_auto` |
| 3.5 | `slab-rebar-check` | `slab_calc_dwg` open in AutoCAD | Aligns calc columns, compares bottom X/Y (`12`), support top (`13` vs `T: + support`), and bar extension length (`≥ L_short/4`) → `slab_rebar_check_*_{pass,fail}_auto` |

```powershell
python "$SKILL\scripts\run_pingfa_pipeline.py" --config .\pingfa_config.json --stage all-check
```

---

## Step 4: Run Verification Gates & Report Results

Always run the 3 verification checks before claiming completion:

```powershell
python "$SKILL\scripts\run_pingfa_pipeline.py" --config .\pingfa_config.json --stage verify
```

Verify and report these exact metrics to the user:
1. From `verify-auto-layers`: confirm non-zero entity counts on expected `*_auto` layers.
2. From `verify-beam-family`: report `formal_segment_count / total_segment_count`, `family_count`, and list any `problems`.
3. From `verify-beam-supports`: report `unsupported_endpoint_count` (should be `0` or only legitimate cantilevers/wall ends).
4. From Step 3 JSONs (if run): report `section_mismatch_count`, `thickness_mismatch_count`, `beam_rebar` `mismatch_count`, and `slab_rebar` `mismatch_count`, listing top failed marks with concrete numbers.

---

## Quick Troubleshooting Decision Tree

| Symptom | Most Likely Cause | Exact Fix |
| --- | --- | --- |
| `raw_line_count: 0` in `axes` or `beam-centerlines` | Layer token mismatch or XREF layer name not in `layers.*` | Re-run Step 0B (`inspect_draft.py --inspect-cad`), copy exact normalized layer names into `pingfa_config.json`, re-run stage |
| `unpaired_count` > 0 and some beam numbers have no segment | Beam lines left unpaired — each leftover line is half a lost beam | Run `--stage beam-leftover`; it re-pairs them and appends the recovered beams, then re-run `beam-spans` |
| X-direction secondary beams look skewed / not parallel to the drawing | Endpoint snapped to a raw column centre instead of the projection on the beam axis | Run `--stage beam-anchor`; it re-anchors every endpoint along the original centreline (`source_centerline_*`) and redraws `beam_centerline_auto` |
| A span shows the neighbouring beam's section (e.g. a 300-wide 次梁 reported as 400×600) | In-situ annotation bound to the wrong span: `rotation` in `beam_texts_result.json` is **radians**, and a bare section line of a concentrated mark was treated as in-situ | Confirm `beam-spans` compares `math.degrees(rotation)`; run `--stage insitu` so binding is geometric (span containment + width match), then re-run `beam-spans` |
| `insitu` reports `orphan_count > 0` | Annotation sits farther from the beam than `insitu_perp_max`, or its width does not match any drawn beam | Raise `tolerances.insitu_perp_max`, check the orphan coordinates on the drawing, or add a `manual_overrides.beam_section` entry and record why |
| Whole-plan statistics polluted by a layer table or detail fragments | The DWG mixes the plan with a layer table and detail drawings (lines on `S-BEAM-I` too) | Restrict recognition to the plan bbox before trusting counts; delete `*_auto` entities outside it (`tools_clean_stray`-style pass) and re-check `column_count` / `segment_count` |
| `column_count: 0` | Columns drawn as lines/hatches instead of closed polylines, or layer excluded | Check `layers.column` / `layers.column_exclude` and `tolerances.column_min_size..max_size` |
| `mark_count: 0` in `beam-texts` | Beam labels live on a non-standard text layer | Inspect `pingfa_layer_summary` from Step 0B, add that layer to `layers.beam_text` and `layers.beam_leader` |
| `formal_segment_count < total_segment_count` | Missing leader or ambiguous secondary beam span | Inspect unassigned segment IDs in `beam_span_rule_rebuild_result.json`; optionally add project-local `manual_overrides.segment_assignments` in `pingfa_config.json` |
| `slab_count: 0` | `beam-runs` not run yet, or beam endpoints fail to close | Run `--stage beam-runs` then `--stage verify-beam-supports`; ensure `beam_run_auto` has closed loops |
| `ydb-align` fails ("No translation candidates") | Wrong `ydb_floor_no` or shear-wall building with very few columns | Inspect `project_scan.ydbs[*].std_floors` from Step 0A; pick the floor with matching column count |
| `beam-rebar-check` / `slab-rebar-check` says DWG not open | Calc DWG is closed in AutoCAD | Open `beam_calc_dwg` / `slab_calc_dwg` in AutoCAD alongside `main_dwg` and re-run |

---

## Reference Library (Read When Needed)

- **16G101-1 Structural Draft Recognition Rules**: [references/pingfa-draft-recognition-guide.md](references/pingfa-draft-recognition-guide.md)
- **Exact Step-by-Step Algorithms & Formulas**: [references/step-by-step-algorithms.md](references/step-by-step-algorithms.md)
- **Config Schema & Layer Mapping**: [references/config-and-layers.md](references/config-and-layers.md)
- **Bundled Script Map**: [references/script-map.md](references/script-map.md)
