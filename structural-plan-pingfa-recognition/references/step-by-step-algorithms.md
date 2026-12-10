# Step-by-Step Algorithms, Tolerances, and Output Schemas

Detailed algorithmic reference retrieved directly from every bundled engine script so weaker agents can understand exact inputs, matching logic, tolerances, and outputs without guessing.

---

## Stage 2.1 — Clear Generated Entities (`clear`)
- **Script:** `scripts/engine/clear_generated_entities.py`
- **Algorithm:** Connects to running AutoCAD via COM, scans all open documents matching `main_dwg` / `main_dwg_match` / `beam_calc_dwg` / `slab_calc_dwg` (or `ActiveDocument` if none configured), deletes every `ModelSpace` entity whose layer name ends with `_auto` (case-insensitive).
- **Safety:** Original project layers are never modified.

---

## Stage 2.2 — Axis Recognition (`axes`)
- **Scripts:** `axis_recognition.py`, `recognize_and_draw_axes.py`
- **Algorithm:**
  1. Recursively traverses `ModelSpace` and nested `AcDbBlockReference` entities (applying full 2D affine transforms to WCS), filtering layers via `layers.axis` (excluding `layers.axis_exclude`) and optional `blocks.axis`.
  2. Extracts `AcDbLine` and polyline segments with length `≥ 200 mm`.
  3. Separates vertical lines (`|x1 - x2| <= tol`) and horizontal lines (`|y1 - y2| <= tol`).
  4. Clusters coordinates via `cluster_sorted(..., tol=axis_cluster_tol)` (default `120 mm`), merging spans `[min, max]` per cluster.
  5. Numbers vertical axes left-to-right (`1, 2, 3...`) and horizontal axes bottom-to-top (`A, B, C... Z, AA...`).
- **CAD Outputs:** `grid_axis_auto` (blue lines), `grid_axis_id_auto` (bubbles + centered text at both ends, radius `460 mm`, offset `900 mm`).
- **JSON Output:** `axis_recognition_result.json` (`vertical_axes`, `horizontal_axes`).

---

## Stage 2.3 & 2.4 — Column Recognition & Support Index (`columns`, `column-index`)
- **Scripts:** `column_recognition.py`, `recognize_and_draw_columns.py`, `generate_column_index.py`
- **Algorithm:**
  1. Recursively extracts closed polylines (`len >= 4`) on `layers.column` (excluding `layers.column_exclude`), filtered by `column_min_size <= w, h <= column_max_size` (default `180..3000 mm`) and deduplicated by `(center/10, size/10)`.
  2. Computes oriented width/height & angle (`infer_column_geometry`), nearest X/Y axes (`nearest_axis`), and binds nearest `KZ/ZHZ/XZ/LZ/QZ` text within `2500 mm`.
  3. Sorts top-to-bottom (`-y`), then left-to-right (`+x`) and assigns `C01, C02...`.
  4. `generate_column_index.py` computes `beam_support_point`:
     - If nearest `(x_axis.coord, y_axis.coord)` lies inside `column.bbox` → `source = "axis_intersection"`.
     - Otherwise → `source = "column_center"`.
- **CAD Outputs:** `column_outline_auto`, `column_mark_auto`, `column_id_auto`.
- **JSON Outputs:** `column_recognition_result.json`, `column_index_for_beams.json`, `column_index_for_beams.md`.

---

## Stage 2.5 — Beam Centerline Pairing (`beam-centerlines`)
- **Scripts:** `beam_recognition.py`, `recognize_and_draw_beam_centerlines.py`
- **Algorithm:**
  1. Recursively extracts lines & polyline segments (`length >= 150 mm`) on `layers.beam_line` (excluding `layers.beam_line_exclude`), deduplicated at `5 mm` grid.
  2. Pairs parallel double beam lines via `pair_beam_lines`:
     - Angle difference `≤ 2.0°`
     - Perpendicular spacing within `[beam_width_min, beam_width_max]` (default `120..1200 mm`)
     - Longitudinal projection overlap ≥ 100 mm (with endpoint tolerance `tol_len = 120 mm`)
     - Greedy optimal pairing by minimum width/overlap mismatch; produces centerline midpoint segment with exact geometric `width` and `angle_deg`.
  3. Sorts horizontal → vertical → angled and assigns geometric IDs `B001, B002...`.
  4. Keeps `beam_centerline_auto` purely geometric (never shifted by supports!).
- **CAD Outputs:** `beam_centerline_auto` (red), `beam_id_auto`, `beam_unpaired_auto` (magenta).
- **JSON Output:** `beam_centerline_result.json`.

---

## Stage 2.6 — Beam Text & Leader Extraction (`beam-texts`)
- **Scripts:** `extract_beam_texts.py`, `pingfa_parser.py`
- **Algorithm:**
  1. Recursively extracts all `AcDbText` / `AcDbMText` on `layers.beam_text`, transforming insertion points and rotations to WCS.
  2. Parses every string with `parse_beam_annotation`:
     - Normalizes CAD symbols (`%%130-134`, `A/B/C/E`, `朴`, `¦µ`, `℅`, `×`).
     - Detects beam marks `KL/KBL/WKL/KZL/TZL/L/Lg/XL/LL/JZL/JZLg` + `(n)/(nA)/(nB)`, sections `b×h` (including `Yc1×c2`, `PYc1×c2`, `b×h1/h2`), elevation diffs `(-0.100)`, stirrups, side/torsion bars (`G`/`N`), additional stirrups (`8Φ10(2)`), and longitudinal bars.
  3. Collects leader candidates (`AcDbLine`, `AcDbPolyline`, `AcDbLeader`, `AcDbMLeader`, length `120..16000 mm`) on `layers.beam_leader`.
  4. Attaches leaders to mark texts (`max_text_dist = 1200 mm`, plus segment-proximate fallback `900 mm`), resolves `leader_target` to the nearest centerline segment (`max_dist = 900 mm`, `-0.15 <= t <= 1.15`), and collects collinear neighbor texts (`max_dist = 1800 mm`, angle diff `≤ 15°`) as `leader_related_items`.
- **JSON Output:** `beam_texts_result.json`.

---

## Stage 2.6 — Leftover Beam Line Pairing (`beam-leftover`)

`beam-centerlines` parks lines it cannot pair on `beam_unpaired_auto`. Each leftover line is
usually half of a real beam (partner on another layer prefix, shorter span, or clipped by a
detail block), so dropping it also drops a beam **and its beam number**.

Pair leftovers with:

| Check | Value |
| --- | --- |
| angle difference | ≤ 2° |
| perpendicular offset | inside `beam_width_min .. beam_width_max` |
| longitudinal overlap | ≥ `beam_leftover_overlap` (45 % of the shorter line) |

Emit one centreline per pair (midline of the two edges), append to
`beam_centerline_result.json` with fresh ids (`added_by_leftover_pairing: true`), and delete
the consumed lines so re-runs stay idempotent.

**Gate:** after this stage every beam number must resolve to at least one segment; a mark
with no span means a line is still unpaired.

---

## Stage 2.8 — In-Situ Annotation Binding (`insitu`)

See [pingfa-draft-recognition-guide.md §5](pingfa-draft-recognition-guide.md). Output
`insitu_match_result.json`:

```json
{
  "insitu_total": 477, "bound": 453, "orphan_count": 24, "weak_count": 9,
  "bindings": [{"text_index": 12, "kind": "section_override", "text": "400x600",
                "segment_id": "B046", "method": "widened", "weak": false,
                "perp": 1255.3, "t": 0.519}],
  "orphans": [{"text_index": 40, "kind": "longitudinal", "text": "3Φ18", "point": [11748484, 7998397]}]
}
```

`beam-spans` consumes `bindings` for any span carrying a section annotation, so the binding
decision is made **once** and both stages agree.

**Gate:** `orphan_count == 0` (or each orphan explained); review `weak_count`.

---

## Stage 2.12 — Beam Axis Anchoring (`beam-anchor`)

Axis = `source_centerline_start → source_centerline_end` (the drawn double-line midline,
parallel to the edge lines). Direction is **never** changed.

1. **Supports per end.** Columns whose lateral offset from the axis is ≤ `anchor_perp_tol`
   (460 mm) and whose axial position is inside `[-anchor_back_tolerance, +anchor_search_radius]`.
   Crossing beams (angle difference > 23°) whose intersection falls on the support's own
   extent; rank them `primary (> non-primary)`, then `wider`, then `closer`.
2. **Primary beam** — if either end has a column, translate the axis laterally by the mean
   column offset so it passes through the column centre(s). Endpoints = column axial
   positions on the translated axis.
3. **Secondary beam** — no translation; endpoints = intersection with the supporting beam's
   centreline (primary preferred, then wider).
4. **Free end** — keep `0` / `length` on the axis.
5. **Collapse guard** — if `end − start < 300 mm`, restore the drawn extent.

**Gates:**
- `max_axis_angle_deviation_deg == 0` (axis still parallel to the edge lines);
- primary beam end columns sit on the axis (perpendicular distance ≈ 0);
- `collapsed_guarded` should be 0, or explained.

---

### Cantilever attachment inside `beam-spans`

For a run whose span descriptor is `(Na)` / `(Nb)`:

1. Fold the run's segment angles into one half-plane (0/180 wrap) and take the mean axis —
   never average raw `0` and `180`, it yields `90` and every projection collapses.
2. From each extreme, look outward for a segment that is collinear (angle ≤ 8°), of matching
   width (±80 mm), touching the extreme end (gap ≤ 1200 mm) and whose **far** end has no
   column bbox. Attach one per declared cantilever end.
3. Renumber: `-a1` on the start cantilever, `-b1` on the end cantilever, `1..n` on the rest.
4. Gate: `len(span_groups) == normal + cantilever`.

---

## Stage 2.9 & 2.10 — Beam Span Rebuild & Label Redraw (`beam-spans`, `beam-labels`)
- **Scripts:** `rebuild_beam_span_mapping.py`, `draw_rebuilt_beam_labels.py`
- **Algorithm:**
  1. Builds family-level fallback tables (`section`, `span_text`) so repeated bare marks (e.g., `KL1(4)` without section) inherit from the full concentrated mark per 16G101-1 §4.2.1.
  2. Processes marks in strict priority order: `main` (`KL/WKL/KBL/KZL/TZL`) before `secondary` (`L/Lg/XL/LL/JZL/JZLg`), wider sections first, more spans first.
  3. From each mark's `leader_target`, BFS-expands collinear segments (`width_tol = 80 mm`, `angle_tol = 25°` main / `15°` secondary):
     - Main beams chain across shared column bboxes (`pad = 420 mm`).
     - Secondary beams chain across shared secondary endpoints (`tol = 100 mm`), cross-same-span junctions (`gap <= width + 180 mm` without hitting a main beam), shared main-beam support pairs, collinear chains (`angle <= 10°`, `gap <= width + 220 mm`), or a **折线连续梁** bend (`angle < 15°`, `gap <= max(b) + 300 mm`, and the other segment carries no concentrated mark of its own).
  4. Splits into span groups (`split_same_span_groups`) using the joint rule below, reconciles to `expected_groups = normal + cantilever`, and labels spans `mark-a1, mark-1..n, mark-b1`.
  5. Detects in-situ `section_override` texts near a span's midpoint (`dist <= max(900, 0.35 * length)`).
  6. Runs iterative `attach_unassigned_segments_to_runs`, then applies optional project-configured `manual_overrides.segment_assignments`.

### Joint rule — when does a drawn break really end the span? (十字梁 / 井字梁)
A beam is drawn broken at every crossing, so "collinear + small gap" alone must never merge, and "there is a crossing" alone must never split. `joint_ends_span(prev, current, …)` splits only when one of these holds:

| Test | Implementation |
|---|---|
| column on the joint | `joint_has_column(joint, columns)` |
| crossing beam is deeper | `crossing_is_support` — `h_cross − h_current ≥ 50 mm`; equal depth ⇒ 十字梁, span continues |
| section change between the two sides | `segment_section()` both sides (原位标注 > 集中标注 > run section > width table); `Δb ≥ 50` or `Δh ≥ 50` ⇒ different spans |

Supporting details that make the rule trustworthy:
- **Real section per segment** (`segment_section`): 原位标注 binding (`insitu_match_result.json`) wins, then the concentrated mark that points at that segment (`load_mark_sections`), then the run section, then the width→height table. Never assume "300 wide ⇒ 550 deep": `b = 300` legitimately covers 550 / 700 / 750 on one floor.
- **A crossing beam must reach the joint** (`beam_reaches_point`): `point_to_segment_distance` measures against the *infinite line*, so a beam that merely points at the joint from far away would look like a crossing. Require the projection parameter `t ∈ [−0.05, 1.05]` as well as the perpendicular distance.
- **Hard vs soft joints** (`joint_is_hard`, `joint_soft_score`): a column, a section change, or a **main beam** (`KL`) crossing is *hard* and may never be merged back. Only a deeper **secondary** crossing is *soft*, and `merge_weak_joints_to_expected` merges those weakest-first, down to — never below — the declared `(n)`.
- **Physical beam lines** (`cluster_collinear_lines`): a family is clustered into lines; a segment that is parallel to an existing line **and** offset > 1 m starts a new line and therefore a new run. Bent beams and anchoring offsets stay on the same line.
- **折线连续梁** (`share_bent_continuous`): two segments whose closest endpoints are within `max(b) + 300 mm` and whose axes differ by **less than 15°** are the *same* continuous beam. This is wider than the 10° chain tolerance, so it is evaluated separately in `family_segments` (a bent piece bypasses the family angle tolerance), in `cluster_collinear_lines` (it joins the line it physically continues, never an arbitrary parallel line), in `split_same_span_groups` (the bend is *touching*, so `joint_ends_span` — not the angle — decides whether the span breaks), and in `attach_unassigned_segments_to_runs`. A segment carrying **its own concentrated mark** (`marked_targets`) is never absorbed this way.
- **Trimming never drops a bent piece**: when a family over-collected, only the straight groups are trimmed down to the declared `(n)`; bent groups are kept on top and the extra span is reported instead of silently discarding a real beam segment.
- **One segment, one run**: `assigned_ids` prevents a later mark from re-collecting segments an earlier run already took (this removed the old `L16`/`L17` overlap).
- **Trimming drops, it does not mislabel**: when a family over-collected a neighbouring beam, the extra groups are trimmed back to the declared count and handed back to the unassigned pool (never relabelled onto this mark).

Worked example (2#楼五层): `L15(4)` is drawn as 6 pieces broken at `L4`, `KL4`, `L5`, `KL5`, `L7`. Equal-depth crossings (`L4`, `L5`) merge; `KL4`/`KL5` (400×600/750) split; `B110` carries 原位标注 `300×700` next to `300×550`, so it is its own span ⇒ **4 spans**, and model `no132` + `no152` land in the same span `L15-2`.
- **CAD Output:** `beam_segment_mark_auto` (yellow).
- **JSON Output:** `beam_span_rule_rebuild_result.json`.

---

## Stage 2.11 — Support-Adjusted Beam Runs (`beam-runs`)
- **Script:** `draw_beam_runs_from_rebuilt_spans.py`
- **Algorithm:**
  1. For each segment centerline endpoint:
     - If inside a column bbox (`pad = 450 mm`) → clamp strictly inside column bbox (`column_support_target`, preferring `beam_support_point`).
     - Else if already touching (`≤ 5 mm`) or near (`≤ 260 mm`) a beam with `depth >= current_depth` → snap onto that supporting beam.
     - Else search forward along the beam axis (`-320 mm <= forward <= 2200 mm`, lateral `≤ 260 mm` for columns / `≤ 180 mm` for beams) for nearest column or deeper/equal-depth beam.
  2. Secondary beams run an extra pass prioritizing `main` beams (sorted by depth descending) before deeper `secondary` beams.
- **CAD Outputs:** `beam_run_auto` (yellow polylines, width `50 mm`), `beam_run_id_auto`.
- **JSON Output:** `beam_run_rebuild_result.json`.

---

## Stage 2.13 & 2.14 — Beam Rebar Marks & Span Annotations (`beam-marks`, `beam-annotations`)
- **Scripts:** `rebuild_beam_segment_marks.py`, `reconnect_beam_annotations.py`
- **Algorithm:**
  1. Builds family concentrated rebar base (`through_top_rebar`, `bottom_rebar` after `;`, `stirrup`, `side_or_torsion_rebar`) from both multiline MText marks and `leader_related_items` (ignoring additional stirrups `8Φ10(2)`).
  2. Extracts in-situ support top rebars near span ends (`line_dist <= 420 mm`, `end_dist <= 2000 mm`) and in-situ midspan bottom rebar (`line_dist <= 520 mm`, `0.2 <= t <= 0.8`), filtering out `G/N` side bars, `(Y...)` haunch bars, and additional stirrups.
  3. Shares attributes across multi-segment same-span groups.
  4. Borrows missing support top rebar across shared intermediate supports from adjacent spans (`16G101-1 §4.2.4.1(3)` symmetric omission rule).
  5. Normalizes left/right orientation to canonical beam direction (`+X` for horizontal, `+Y` for vertical), falls back remaining missing support top bars to `through_top_rebar`, applies in-situ bottom override, and applies optional config `manual_overrides.beam_rebar` / `beam_section`.
  6. `reconnect_beam_annotations.py` groups all segments sharing the same `assigned_mark` into one span-level multiline MText on `beam_annotation_auto`.
- **JSON Outputs:** `beam_segment_mark_result.json`, `beam_annotation_reconnect_result.json`.

---

## Stage 2.15 — Slab Recognition (`slabs`)
- **Script:** `recognize_and_draw_slabs.py`
- **Algorithm:**
  1. Reads all lines/polylines on `beam_run_auto`, runs `shapely.ops.unary_union` + `polygonize`, keeping polygons with `1,000,000 mm² <= area <= 500,000,000 mm²` (`1 m² .. 500 m²`).
  2. Extracts all `layers.slab_text` texts recursively (WCS), filters `LB/WB/XB` labels within `beam_bbox + 10,000 mm`, and binds each polygon to the inside label closest to `representative_point()` (fallback: drawing default note `图中未注明楼板均为 LB1`).
  3. Parses **both** in-plan concentrated marks (`LB5 h=150 B: XΦ10@135; YΦ10@110`) **and** outside tabular slab schedules (handling `B:`, `T:`, and `B&T:`).
  4. Extracts support negative bar lines on `layers.slab_rbar`, matches each polygon edge (`left/right/top/bottom`) to overlapping beam run (`≥ 300 mm`) and crossing rebar line (`inside_len >= 600 mm`), and binds nearest bar spec (including circled-number catalog reuse `⑦(2) -> ⑦Φ12@100`) and extension length (`300..3500 mm`).
- **CAD Outputs:** `slab_outline_auto`, `slab_id_auto`, `slab_point_auto`, `slab_annotation_auto`.
- **JSON Output:** `slab_recognition_result.json`.

---

## Stage 3.1, 3.2, 3.3 — YDB Alignment, Beam Section & Slab Thickness Checks
- **Scripts:** `build_ydb_to_dwg_column_alignment.py`, `beam_section_check.py`, `slab_alignment_check.py`
- **YDB Column Alignment:** Queries `tblColSeg + tblJoint + tblColSect` for `ydb_floor_no` / `ydb_stdflr_id`, clusters size-compatible (`±250 mm`) `(dx, dy)` translations into `50 mm` buckets, picks global best translation `(tx, ty)` maximizing matched column count (`≤ 500 mm`, fallback `≤ 2600 mm`) and minimizing average distance.
- **Beam Section Check:** Transforms `tblBeamSeg` by `(tx, ty)`, matches each YDB segment to DWG beams (`angle <= 18°`, `perp <= 450 mm`, `overlap / ydb_len >= 70%`, with continuous-run fallback `perp <= 600 mm`), aggregates dominant YDB section per DWG beam, flags mismatch if `|b_ydb - b_dwg| > 20 mm` or `|h_ydb - h_dwg| > 20 mm`.
- **Slab Alignment & Thickness Check:** Transforms `tblSlab` (ignoring `RoomIsHole=1` and placeholder thicknesses `0` / `9999`), matches by center-inside-polygon (primary) + DWG-inside-YDB-polygon (1-to-many split pass), flags `thickness_ok == False` when DWG thickness differs from matched YDB thickness(es).

---

## Stage 3.4 & 3.5 — Beam & Slab Rebar Checks Against Calculation DWGs
- **Scripts:** `beam_rebar_check.py`, `slab_rebar_check.py`
- **Alignment:** Uses `calc_column` (default `砼柱`) centers vs DWG `column_index_for_beams.json` centers via 50 mm voting + median refinement (`≤ 500 mm`).
- **Beam Rebar Formulas (`beam_rebar_check.py`):**
  - Longitudinal steel (`cm²`): `A_s = Σ (n × π × d² / 4 / 100)` (ignoring `(-k)` non-anchoring markers, trailing `4/2` row splits, and `G/N` side bars).
  - Stirrups (`mm²/mm`, matches YJK `Gx-y`): `A_sv/s = (π × d² / 4) × legs / spacing` for dense and normal zones independently (supports dual legs `Φ8@100(4)/150(2)` and end-count prefixes `13Φ10@150/200(4)`).
  - Checks: `left_top >= req_top_left`, `through_top >= req_top_mid`, `right_top >= req_top_right`, `bottom >= max(req_bottom_L,M,R)`, `stirrup_dense >= req_dense`, `stirrup_normal >= req_normal`.
  - Tolerances: Longitudinal `max(0.4 cm², 3%)`; Stirrup `max(0.03, 5%)`.
- **Slab Rebar Formulas (`slab_rebar_check.py`):**
  - Single bar (`cm²/m`): `(π × d² / 4) × 1000 / s / 100`.
  - Alternating bar `Φd1/d2@s` (`cm²/m`): `((π × d1² / 4 + π × d2² / 4) / 2) × 1000 / s / 100`.
  - Calc demand (`12` bottom, `13` top): raw text value (`mm²/m`) ÷ `100` → `cm²/m`; bottom axis inferred from text rotation (`≈0° -> X`, `≈90° -> Y`).
  - Support top total: `A_top_through(X) + A_support` on `left`/`right` edges; `A_top_through(Y) + A_support` on `top`/`bottom` edges.
  - Extension length check: `L_actual >= L_clear_short / 4`, where `L_clear_short` = short-direction beam centerline spacing minus `½` beam width on each side.
  - Tolerances: Area `max(5.0, 3%)`; Length `max(100 mm, 5%)`.
