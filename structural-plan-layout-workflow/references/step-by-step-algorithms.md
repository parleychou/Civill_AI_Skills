# Step-by-Step Algorithms & Output Design Specification

Retrieved directly from the bundled engine scripts under `scripts/engine/`. Use this specification to understand, audit, debug, or extend any stage of the structural plan layout pipeline.

---

## Step 1: CAD Extraction, Axes, Structural Boundary & Column Propagation

**Scripts**: `scripts/engine/tools/draw_axes_and_columns.py`, `scripts/engine/cad_axes_columns.py`, `scripts/engine/floor_column_propagation.py`, `scripts/engine/floor_alignment.py`

### Algorithm
1. **Recursive Block Traversal (`iter_block_entities`)**:
   - Traverses `doc.ModelSpace` and nested `AcDbBlockReference` blocks recursively, composing affine transforms `(tx, ty, rotation, sx, sy)` and resolving `layer == "0"` to the parent block's effective layer (`entity_effective_layer`).
   - Collects `AcDbLine`, `AcDbPolyline`/`AcDb2dPolyline` (with `GetBestInterface` fallback), and `AcDbArc` (discretized into 8 chords on `door_window` layers).
2. **Axis Normalization (`normalize_axis_segments`)**:
   - Rounds endpoints to 3 decimals, deduplicates unordered `(start, end)` pairs, assigns `AX-001`, `AX-002`, ….
3. **Structural Boundary (`build_axis_boundary_polygon`)**:
   - Computes monotone-chain 2D convex hull of all axis endpoints, removes near-collinear vertices (`distance_tol = 50 mm`, `area_tol = 50000 mm²`), and offsets every hull edge outward by `offset = 2000.0 mm`.
4. **Column Detection (`detect_column_rectangles`, `detect_columns_from_polylines`)**:
   - From line entities: builds endpoint graph (`tol = 1.0 mm`), finds 4-segment / 4-vertex connected components; checks opposite edge lengths match within `2.0 mm` and area `> 1.0 mm²`.
   - From closed polylines: extracts 4 unique vertices and runs the same rectangle validation.
   - Deduplicates by center rounded to `0.1 mm`, filters columns whose center lies inside the axis boundary polygon, and numbers `C001`, `C002`, ….
5. **Upward Cross-Floor Column Propagation (`propagate_columns_upward`)**:
   - Runs strictly low → high across floors.
   - Computes median axis-midpoint translation `(dx, dy)` (`compute_axis_alignment_translation`) from lower floor to current floor.
   - Matches lower & current columns if center distance `≤ 50.0 mm` **or** bounding-box overlap area `> 1.0 mm²`.
   - For matched columns with size-induced center shifts: keeps `center` aligned to the lower floor model center and records physical offset as `ecc_x`, `ecc_y` (exported to `NSColumn.Eccx`/`Eccy`).
   - Unmatched lower columns are cloned upward (`inherited_column = True`) recursively; columns are sorted by `(x, y)` and renumbered `C001`….
6. **Roof Scope & Opening Rules**:
   - On floors flagged `is_roof = True`, `roof_look_lines` defines roof scope (not openings) and `stair_regions` are merged into `opening_regions`; columns inside opening polygons are removed (`_filter_columns_for_openings`).

### Output Design
- **Data payload**: `axes[]` (`id`, `start`, `end`, `layer`), `columns[]` (`id`, `center`, `actual_center`, `width`, `height`, `outline`, `ecc_x`, `ecc_y`, `inherited_column`), `boundary_polygon`, `look_lines[]`, `opening_regions[]`, `stair_regions[]`.
- **CAD layers**: `project_boundary_auto` (color 3), `grid_axis_auto` (color 5), `grid_axis_id_auto` (color 5), `column_outline_auto` (color 1), `column_mark_auto` (color 1, R=120), `column_id_auto` (color 2).

---

## Step 2: Main Beams & Axis-Validation Repair Beams

**Script**: `scripts/engine/main_beam_layout.py`

### Algorithm
1. **Column-to-Axis Hosting (`build_axis_hosting`)**:
   - Associates a column with an axis if perpendicular distance `≤ 250.0 mm` and projection ratio `∈ [-0.001, 1.001]`. Sorts hosted columns along each axis by projection ratio.
2. **Primary Main Beams (`build_main_beams_from_axes`)**:
   - Connects every adjacent pair of hosted columns along each axis if span `≥ 1000.0 mm` (`MIN_MAIN_BEAM_SPAN`), deduplicating unordered column pairs.
   - Assigns ID `<floor>-MB-###` (drawing label `MB-###`).
3. **Axis-Validation Repair Beams (`build_axis_validation_repair_beams`)**:
   - For every column, forms its 4 local orthogonal directions (`θ, θ+90°, θ+180°, θ+270°` from hosting axes, deduplicated within `5°`).
   - In any local direction lacking an existing main beam within `±30°` (`VALIDATION_ANGLE_TOL`), finds the nearest unconnected column within `±30°` (`span ≥ 1000 mm`).
   - Accepts the pair **only on mutual reverse match** (A's nearest in `θ` is B, and B's nearest in `θ+180°` is A), midpoint not in `opening_regions`, segment does not cross `look_lines`, and angle differs by `≥ 30°` from existing beams at both ends.
   - Assigns ID `<floor>-MBV-###` (`generation_source = "axis_validation_repair"`).
4. **Span-Based Section Rule (`assign_main_beam_section`)**:

| Main Beam Span (mm) | Section (`width × depth`) |
|---|---|
| `≤ 4200` | `250x450` |
| `4200 – 5400` | `250x500` |
| `5400 – 6600` | `250x600` |
| `6600 – 7800` | `300x650` |
| `7800 – 9000` | `300x750` |
| `> 9000` | `300x800` |

### Output Design
- **Data payload**: `main_beams[]`, `validation_beams[]` (`id`, `beam_type="main_beam_body"`, `column_ids`, `start`, `end`, `centerline`, `span`, `section={width, depth, label}`).
- **CAD layers**: `main_beam_line_auto` (color 1, width 50), `main_beam_id_auto` (color 4), `beam_name_auto` (color 2); validation beams on `main_beam_validation_auto`, `main_beam_validation_id_auto`, `beam_validation_name_auto` (color 6).

---

## Step 3: Cantilever Beams

**Script**: `scripts/engine/cantilever_layout.py`

### Algorithm
1. **Candidate Directions (`cantilever_direction_set`)**:
   - Starts from each column's local hosting-axis directions plus the exact reverse (`angle + 180°`) of every incident main/validation beam.
2. **Collinear Continuation Rule (`build_cantilever_beams`)**:
   - Skips any direction that already has an incident main beam (`±30°`).
   - Requires a reverse main beam within `±5.0°` (`COLLINEAR_TOL`) to anchor cantilever bending continuity.
3. **Look-Line Ray Cast (`nearest_valid_lookline_hit`)**:
   - Casts a ray from the column center in `direction_deg` up to `boundary_limit_distance`.
   - Finds the nearest intersection with configured architectural `look_lines` (configurable via `layer_config["look_lines"]`).
   - Requires `span > 1000.0 mm` (`MIN_CANTILEVER_SPAN`), midpoint outside `opening_regions`, and no crossing with existing main or cantilever beams.
4. **Span-Based Section Rule (`assign_cantilever_section`)**:

| Cantilever Span (mm) | Section |
|---|---|
| `≤ 1500` | `250x500` |
| `1500 – 2100` | `250x600` |
| `2100 – 2700` | `300x650` |
| `> 2700` | `300x700` |

### Output Design
- **Data payload**: `cantilever_beams[]` (`id="<floor>-CB-###"`, `beam_type="cantilever_beam"`, `source_beam_id`, `start`, `end`, `span`, `section`).
- **CAD layers**: `cantilever_beam_line_auto` (color 6, width 50), `cantilever_beam_id_auto` (color 6), `beam_name_auto` (color 2).

---

## Step 4: Edge Beams

**Script**: `scripts/engine/edge_beam_layout.py`

### Algorithm
1. **Candidate Collection & Splitting**:
   - Collects configured `look_lines` (`edge_lookline_layers`), detects closed look-line regions, splits segments at all T-junctions and collinear overlap boundaries (`SUPPORT_TOL = 1.0 mm`), and deduplicates.
2. **Main-Beam Overlap Subtraction (`subtract_main_beam_overlap_segments`)**:
   - Subtracts any sub-interval parallel (`≤ 10°`) and within `1000.0 mm` (`MAIN_OVERLAP_DISTANCE`) of an existing main/validation beam.
3. **Cantilever Split & Engineering Merge**:
   - Splits remaining segments at cantilever endpoints, then merges collinear degree-2 junctions (never merging across cantilever split points).
4. **Component Selection & Filtering**:
   - Keeps segments belonging to connected components touching **≥ 2** cantilever beams, pruning degree-1 dead-end branches (`prune_component_branches`), **union** long region-boundary segments (`≥ 5000.0 mm`, `LONG_BOUNDARY_SEGMENT`).
   - Rejects segments inside `stair_regions` or `opening_regions`, outside `boundary_polygon`, strictly inside region interiors, shorter than `50.0 mm`, or having disallowed crossings with existing beams.
   - Sorts descending by span and numbers `<floor>-EB-###`.
5. **Span-Based Section Rule (`assign_edge_beam_section`)**:
   - `≤ 3300`: `200x350`; `≤ 4200`: `200x400`; `≤ 5100`: `200x450`; `≤ 6000`: `250x500`; `> 6000`: `250x550` (`+50 mm` depth if cantilever-supported).

### Output Design
- **Data payload**: `edge_beams[]` (`id="<floor>-EB-###"`, `beam_type="edge_beam"`, `start`, `end`, `span`, `section`).
- **CAD layers**: `edge_beam_line_auto` (color 3, width 50), `edge_beam_id_auto` (color 3), `beam_name_auto` (color 2).

---

## Step 5: Wall Centerlines

**Scripts**: `scripts/engine/wall_centerline.py`, `scripts/engine/tools/draw_wall_centerlines.py`

### Algorithm
1. **Collinear Raw Line Merge (`merge_connected_collinear_lines`)**:
   - Filters raw wall lines (`length > 50 mm`) and merges collinear connected fragments (`offset ≤ 5 mm`, gap `≤ 5 mm`, `dot ≥ 0.995`).
2. **Parallel Face Pairing (`analyze_wall_geometries`)**:
   - Iterates longest lines first; finds opposite parallel faces at perpendicular spacing `80.0 – 300.0 mm` (`MIN_MATCH_DISTANCE` – `MAX_MATCH_DISTANCE`), grouped in `5 mm` buckets; selects maximum overlap & total length, constructing the wall centerline and `thickness`.
3. **Collinear Centerline Merge & Iterative Opening Bridging (`build_wall_centerlines`)**:
   - Merges collinear centerlines within `offset ≤ 12 mm` (`18 mm` for short `≤ 300 mm` pieces), `thickness Δ ≤ 6 mm` (`12 mm` short), gap `≤ 300 mm`.
   - Up to `6` iterations (`OPENING_BRIDGE_MAX_ITERATIONS`), bridges aligned walls across door/window openings (gap `≤ 2300 mm`, track offset `≤ 80 mm`) using 3 complementary detectors: opening bands, perpendicular edge markers, and wall end-cap pairs.
4. **Boundary Filter (drawing)**: keeps centerlines whose midpoint lies inside the structural boundary polygon and numbers `WALL-001`….

### Output Design
- **Data payload**: `wall_centerlines[]` (`start`, `end`, `thickness`, `direction`).
- **CAD layers**: `wall_centerline_auto` (color 6, width 120), `wall_id_auto` (color 6).

---

## Step 6: Slab Topology & Secondary Beams (Wall-Aligned + Multi-Pattern Open-Slab Layouts)

**Scripts**: `scripts/engine/slab_topology.py`, `scripts/engine/secondary_beam_layout.py`, `scripts/engine/top_floor_beam_inheritance.py`

### Algorithm
1. **Planar Slab Topology (`build_slab_topology`)**:
   - Splits all input beam segments at every pairwise intersection (`_split_segments`), builds a planar graph with angularly sorted neighbors, traces minimal interior faces (`signed_area > 1.0 mm²`), removes collinear vertices, computes centroid, and infers orthogonal `short_span_direction` & `long_span_direction`.
2. **Root-Slab Local Recursion & Hole/Stair Perimeter Framing (`build_secondary_beams`)**:
   - Skips any root slab that is already a framed hole or stairwell interior (ZERO beams inside holes or stairs).
   - **Surrounds unframed holes and stairs (`_surround_holes_and_stairs_in_slab`)**: for any `stair_regions` or `opening_regions` partially inside a root slab, places trimmer secondary beams (`stair_perimeter_beam` / `hole_perimeter_beam`) along unsupported boundary edges of the hole/stair (extended to anchor on slab boundary beams without entering any hole/stair interior), rebuilds child slabs, and excludes the framed hole/stair interior from further sub-beam recursion.
   - Pre-splits remaining root slabs by `stair_regions` boundaries parallel to `short_span_direction` (never placing beams inside holes or stairs).
   - Within each slab, prioritizes wall-aligned beams in 3 tiers:
     1. Forbidden-trimmed wall-direction fallback (for local stair/opening-constrained bays)
     2. Short-span wall-aligned candidates (thickest wall bucket `5 mm` → longest overlap → longest span)
     3. Long-span wall-aligned candidates (only when walls still overlap the slab and short-span yielded none)
   - Every wall beam must: align with a wall centerline (`length ≥ 1000 mm`), connect both ends to existing beams (`SUPPORT_ALIGN_TOL = 1 mm`), span `≥ 2000 mm`, stay outside `stair_regions`/`opening_regions`, and stay `≥ 1000 mm` from parallel primary beams.
   - Adds **one** beam, rebuilds child slabs, and recurses strictly into child slabs inside the parent.
3. **Multi-Pattern Open-Slab Beam Layouts (`_build_slab_pattern_beams`)**:
   - Once a slab has **no remaining wall-beam candidates** and does not intersect forbidden regions, lays out secondary beams along the slab's oriented `(short_span_direction, long_span_direction)` frame according to `slab_beam_layout`:
     - **`one_way` (单向次梁)**: 1 beam at midpoint (`t = 1/2`), spanning `direction` (default `short_span`) when `divided_span > trigger_span_mm`. Tag: `slab_one_way_beam`.
     - **`double` (双梁)**: 2 parallel beams at `t = 1/3, 2/3` (`double_count = 2`), spanning `direction` when `divided_span > trigger_span_mm`. Tag: `slab_double_beam`.
     - **`one_way_multi` (单向多次梁)**: `n = ceil(divided_span / target_slab_span_mm) - 1` (or explicit `count`) equally spaced parallel beams at `t = k/(n+1)`. Tag: `slab_one_way_beam` / `slab_double_beam` / `slab_multi_one_way_beam`.
     - **`cross` (十字梁)**: 1 beam along `short_span` + 1 along `long_span` when both spans `> trigger_span_mm`. Tag: `cross_beam`.
     - **`grid` (井字梁)**: `nx` beams parallel to `short_span` + `ny` beams parallel to `long_span` (`grid_counts = [nx, ny]`, default `[2, 2]`). Tag: `slab_grid_beam`.
     - **`auto` (自适应)**: `long_span ≤ trigger_span_mm` → none; `short_span ≤ trigger_span_mm` or `long_span / short_span ≥ 1.5` → one-way (`n = ceil(long_span / target_slab_span_mm) - 1`, yielding 单向次梁 / 双梁 / 单向多次梁); nearly square oversized → `cross` (1×1) or `grid` (`nx × ny` computed from `target_slab_span_mm`).
     - **`none` (无)**: no open-slab beams.
   - All generated slab beams are clipped to the slab polygon and forbidden regions, verified against `min_beam_length_mm` (default `2000 mm`) and `min_beam_spacing_mm` (default `1000 mm`) from parallel primary beams, and sized automatically.
4. **Roof Secondary-Beam Projection (`apply_top_floor_secondary_beam_projection`)**:
   - On `is_roof = True`, aligns lower-floor secondary beams onto roof primary slabs (accepting full-segment or midpoint containment); slabs with no projected lower beams fall back to `_build_slab_pattern_beams`.
5. **Secondary Beam Section Rule (`assign_secondary_beam_section`)**:

| Secondary Beam Span (mm) | Section |
|---|---|
| `≤ 4200` | `200x350` |
| `4200 – 5400` | `200x400` |
| `5400 – 6600` | `250x450` |
| `6600 – 7800` | `250x500` |
| `7800 – 9000` | `250x600` |
| `> 9000` | `300x650` |

6. **Final Slab Reconstruction & Thickness (`annotate_slabs`)**:
   - Rebuilds final slabs from the complete broken beam network (`main + validation + cantilever + edge + secondary`).
   - Short-span thickness table: `≤ 3600 → 120`, `≤ 4200 → 130`, `≤ 4800 → 140`, `≤ 5400 → 150`, `≤ 6000 → 160`, `> 6000 → 180 mm`.
   - Marks `room_is_hole = True` whenever an opening polygon inside the slab covers `≥ 90%` of the slab area.

### Output Design
- **Data payload**: `secondary_beams[]` (`id="<floor>-SB-###"`, `generation_source`, `start`, `end`, `span`, `section`), `broken_beam_segments[]`, `slabs[]` (`id="SLAB-###"`, `polygon`, `center`, `short_span`, `long_span`, `thickness`, `room_is_hole`).
- **CAD layers**: `secondary_beam_line_auto` (color 5, width 50), `secondary_beam_id_auto` (color 5), `beam_name_auto` (color 2), `slab_outline_auto` (color 141), `slab_id_auto` (color 141), `slab_thickness_auto` (color 2).

---

## Step 7: Structural Model Output (NSMcp Live YJK / Direct NSModel)

**Script**: `scripts/build_nsmodel.py` (see [nsmcp-model-build.md](nsmcp-model-build.md) for full NSMcp contract)

### Algorithm
1. Aligns all floors to floor 1 via `compute_axis_alignment_translation` + `translate_floor_layout` (whole-floor `(dx, dy)` translation).
2. Computes cumulative floor elevations `z_bottom`, `z_top` from `base_elevation_mm` and per-floor `height`; sets `BasePlane` and `ZeroPlane` (`ZeroPlane ≥ BasePlane`).
3. Groups repeated natural floors sharing `std_flr` into a single `NSStdFloor` (`referencePlane` at primary `z_top`, extra storeys in `relatedPlane[]`).
4. Emits nullable-safe, zero-reflection C# constructing `RectangleSection`, `NSColumn(true)` (vertical `z_bottom → z_top`, `Eccx`, `Eccy`, `Rotation`), `NSBeam` (at `z_top`, `Rotation = 0.0`), and `NSSlabDetails` (`CenterPoint`, `Thickness`, `RoomIsHole`).
5. Executes `ClassifyFloorByTower() == 1` → `NSModel.SplitElements(nsModel)` → `GenerateSlabs()` → `GenerateFloorElements()`.
6. Routes automatically via `get_runtime_capabilities`:
   - **YJK running (`YjkHost == "available"`)**: pretests standalone C#, then commits with `AbortCurrentCmdYJKBlocking2023()` + `ExecuteFunctionInYJK(BuildYJKModelForAllProduct(nsModel))` + `CommandYJKSave()`, verified via `read_yjk_model`.
   - **No YJK (`YjkHost == "unavailable"`)**: pretests and commits pure `NSModel` script card directly on Y-GAMA canvas, verified via `validate_card_output`.
