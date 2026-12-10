# Step-by-Step Shear-Wall Layout Algorithms & Output Specification

Retrieved from `scripts/engine/` modules. Every stage follows strict structural load-path order: **Shear Walls & Columns → Link Beams & Main Beams → Cantilever Beams → Edge Beams → Infill Walls → Recursive Slab-Driven Sub-Beams & Slabs → NSMcp NSModel**.

---

## Stage 1: Shear-Wall & Column Retrieval (`scripts/engine/shear_wall_extractor.py`)

1. **Axes (`LINE` + `LWPOLYLINE`) & Structural Boundary**:
   - Reads both `LINE` and open/2-point `LWPOLYLINE` segments on `axis` layers, deduplicates unordered endpoints, numbers `AX-001`….
   - Computes monotone-chain convex hull of axis + shear-wall endpoints, simplifies near-collinear vertices, and offsets outward by `2000 mm` (`project_boundary_auto`).
2. **Column Classification (`L / B < 4.0`), Short Thick Limbs (E1) & Embedded End-Columns (`端柱`)**:
   - Standalone rectangular piers with `L / B < 4.0` (`min_dim ≥ 150 mm`, `max_dim ≤ 2000 mm`) are classified as RC columns (`C001`…), NOT shear walls.
   - Short thick stair/core limbs (`L ≤ 1000 mm`, `T ≥ 400 mm`, `L / T ≤ 2.0`, e.g., `Q450×800`) are promoted to RC columns (`promoted_from_short_thick_limb`), while thin doorway stubs (`T = 200 mm`) remain shear walls.
   - Enlarged end-columns (`端柱`) fused into wall contours are extracted, structural axes (`SWAX-###`) are derived along shear walls, every column's location point (`center`) is adapted to hosting axes with exact `EccX`/`EccY`, wall endpoints meeting end-columns are reset to those adapted location points, and connected wall assemblies are classified as `I / L / T / U / Z / + / core`.
3. **Arbitrary Shear-Wall Polygon Decomposition (`decompose_shear_wall_polygon`)**:
   - Cleans duplicate closing vertices, orients CCW so inward normal of `p1→p2` is `(-uy, ux)`.
   - Pairs anti-parallel edges (`dot ≤ -0.995`) facing inward at thickness `t ∈ [120, 450] mm` whose overlap centerline samples (`20%, 50%, 80%`) lie strictly inside the polygon (preventing false pairing across hollow elevator/stair shafts).
   - Handles straight `I`, `L` (6-vertex), `T`/`Z`/`C` (8-vertex), and complex `U`/`H`/20-vertex core walls uniformly.
   - Falls back to raw parallel double-line pairing (`_pair_raw_shear_wall_lines`) if shear walls are drawn as unclosed lines.
4. **Watertight Junction Closure & Deduplication**:
   - Extends limb endpoints by up to `min(260 mm, 1.15 * max(t_a, t_b))` to intersect perpendicular/adjacent limbs inside the same wall contour, closing L/T/+ corners into exact FE nodes.
   - Deduplicates overlapping source layers (e.g., `0-S_WALL` + `AI-剪力墙`), splits intersecting shear walls at T/+ junctions, and numbers `<floor>-SW-###` with `Q<thickness>`.
   - Builds unified `support_nodes` (`wall_end`, `wall_junction`, `column`).

---

## Stage 2: Link Beams (连梁) & Main Beams (主梁) (`scripts/engine/shear_primary_beams.py`)

### 2.1 Link / Coupling Beams (`LL-###`)
- Pairs collinear shear-wall limb endpoints facing each other (`dot(out_a, out_b) ≤ -0.99`, lateral offset `≤ max(120 mm, 0.5*t)`, span `400–3800 mm`).
- Rejects candidates overlapped/crossed by another shear wall or penetrating the strict interior of an opening/stair (boundary-aligned doorway coupling beams along shaft/stair edges ARE kept).
- **Section (`assign_link_beam_section`)**: width `b = max(t_a, t_b)` rounded to `50 mm` (`≥ 200`), depth `h`: `≤1200 → 700`, `≤1800 → 600`, `≤2500 → 550`, `≤3500 → 500`, `>3500 → 550`.

### 2.2 Main Beams (`MB-###`) & Validation Repair Beams (`MBV-###`)
1. **Grid-axis hosted main beams**: connects adjacent vertical supports (`support_nodes` within `250 mm` of each axis) not already connected by a shear wall or link beam.
2. **Wall-extension & orthogonal framing main beams**: casts rays from each wall end / column along collinear wall continuation and orthogonal directions (`±90°`) to the nearest opposite shear-wall segment or support node (`800–9000 mm`), rejecting overlaps with shear walls (`≤ 180 mm`) or existing beams (`≤ 250 mm`), crossings, and hole/stair interiors.
3. **Mutual nearest-support repair (`MBV-###`)**: closes remaining mutual-reverse orthogonal support pairs (`≤ 6600 mm`).
- **Section (`assign_shear_main_beam_section`)**: `≤3600 → bx400`, `≤4800 → bx450`, `≤6000 → bx550`, `≤7200 → 250x650`, `≤8400 → 300x700`, `>8400 → 300x750`.

---

## Stage 3: Cantilever Beams (悬挑梁) (`scripts/engine/shear_cantilever_edge.py`)

- Anchors on free shear-wall limb ends AND primary-beam end supports extending collinearly outward to exterior `look_lines` (`700–3500 mm`), bounded by the structural boundary and blocked by any closer opposite shear wall/beam or hole/stair interior.
- **Section (`assign_cantilever_section`)**: `≤1500 → bx450`, `≤2100 → bx550`, `≤2700 → 250x650`, `>2700 → 300x700`.

---

## Stage 4: Edge Beams (封边梁) (`scripts/engine/shear_cantilever_edge.py`)

- Subtracts look-line intervals parallel (`≤ 10°`) and within `950 mm` of shear walls, link beams, or main beams.
- Splits remaining perimeter look lines at cantilever tips and wall/beam intersections.
- Keeps segments bridging cantilever tips to supports (`cantilever_edge_beam`, depth `+50 mm`) and long supported perimeter boundaries (`≥ 3500 mm`, `perimeter_edge_beam`).
- Rejects segments entering hole/stair interiors or strictly crossing primary members.

---

## Stage 5: Infill / Partition Wall Centerlines (`scripts/engine/infill_wall_centerline.py`)

- Extracts non-structural partition wall centerlines (`80–320 mm` thick) from closed polylines (`0-AE-WALL`) or double-line pairs (`建-结构-砌体`, `AI-墙线`).
- Merges collinear fragments (`offset ≤ 20 mm`, `gap ≤ 250 mm`), iteratively bridges across `door_window` openings (`≤ 2300 mm`), and subtracts any intervals already covered by structural shear walls (`lateral ≤ 160 mm`).

---

## Stage 6: Recursive Slab-Driven Sub-Beams & Slabs (`scripts/engine/shear_secondary_beams.py`, `scripts/engine/slab_topology.py`)

1. **Planar Slab Generation**: splits `shear_walls + link_beams + main_beams + validation_beams + cantilever_beams + edge_beams + secondary_beams` at all intersections (with `2 mm` endpoint snap and degree-1 dangling branch pruning) and traces minimal closed slab faces.
2. **Recursive Function (`layout_slab_subbeams_recursive`)**:
   - Inspects elements on each slab (`inspect_slab_elements`): holes, stairs, and infill walls.
   - **Full Hole (`coverage ≥ 85%`) or Full Stair (`coverage ≥ 85%`)**: STOP immediately — lay ZERO beams inside.
   - **Partial Hole or Stair**: surround unsupported boundary edges with trimmer beams (`hole_perimeter_beam` / `stair_perimeter_beam`, extended to slab boundary supports without entering any forbidden interior), rebuild child slabs, and recurse.
   - **Infill Walls Present**: place ONE highest-priority wall-aligned secondary beam (thickest `5 mm` bucket → longest overlap → longest span; short-span preferred, long-span fallback; clearance `≥ 900 mm` from parallel primary supports; span `≥ 1500 mm`), rebuild child slabs, and recurse strictly into child slabs.
   - **Open Clear Slab**: apply `slab_beam_layout` (`auto` | `one_way` | `double` | `one_way_multi` | `cross` | `grid` | `none`) when span exceeds `trigger_span_mm` (default `5400 mm`, target `3900 mm`).
3. **Final Slab Annotation**:
   - Thickness by short span: `≤3600 → 110` (`120` on roof), `≤4200 → 120`, `≤4800 → 130`, `≤5400 → 140`, `≤6000 → 150`, `>6000 → 180 mm`.
   - Computes guaranteed `interior_point` (safe for non-convex L/U/ring slabs), sets `room_is_hole` and `is_stair` (including landing-aware stair bay containment).

---

## Stage 7: Joint Review, Overlap Prevention, E2 Unification, Loop Closure & Section Harmonization (`joint_review.py`)

1. **Overlap Prevention (`prevent_overlapping_beams_and_walls`)**: trims or removes any beam parallel within `< 350 mm` of a shear wall or higher-priority beam (`LL > MB > MBV > EB > CB > SB`).
2. **Close-Joint Review & Merge (`review_and_merge_close_joints`)**: merges close beam/wall endpoints within `< 2 × max(col_w, col_h)` of a column's location point via axial extension or parallel track alignment (preserving element directions and recording `beam_ecc`/`wall_ecc`).
3. **Strict Column-Node Unification (E2, `unify_column_nodes`) & Axis-Parallel Hard Rule (`< 5°`, `enforce_axis_parallel_alignment`)**: snaps any beam endpoint within `0.5 < d ≤ 300 mm` onto the column center (shifting the other end parallel when not pinned to another column), then aligns every shear wall and beam whose angle to the closest building axis is `< 5.0°` strictly parallel (`0.000°`) to that building axis (co-aligning perpendicular wall/beam endpoints and collinear walls within `0.5 × thickness`, preserving intentional diagonals `≥ 5.0°`, enforcing `axis_parallel_violations == 0`).
4. **Disconnected-Joint Loop Closure & Slab-Area Coverage (`close_disconnected_slab_loops`, `evaluate_slab_area_coverage`)**: repairs remaining open degree-1 beam endpoints (axial T-extension, two-way corner closure with column co-alignment, collinear bridge, small-angle snap) with an escalated `600 mm` recovery pass if `slab_area_coverage_ratio < 0.85` or `closed_frame_length_ratio < 0.80`; prunes orphan unclosed floating cantilevers.
5. **Section Harmonization (`harmonize_structural_sections`)**: enforces `h_primary ≥ h_secondary + 50 mm` where secondary beams frame into primary/edge/cantilever beams, `L_cb / h_cb ≤ 6.0`, slab `l_0 / h ≤ 35`, and roof slab `h ≥ 120 mm`.

---

## Stage 8: Roof Lower-Wall Review, Gravity Loads & Engineering Audit (`floor_propagation.py`, `load_assignment.py`)

1. **Roof Lower-Wall Review (`review_lower_walls_for_roof`)**: on `is_roof: true`, places `roof_beam_above_lower_shear_wall` above discontinued lower shear walls; when no walls exist above roof level, aligns roof sub-beams above `lower_layout` wall distributions (without charging lower-floor partition weight onto the roof slab), or falls back to `十字梁` / `单次梁` / `双次梁` / `auto`.
2. **Gravity Load Assignment (`assign_floor_loads`)**: prunes exterior orphan walls outside the slab footprint; runs 3-way collinear beam-vs-partition dedup (`both-endpoints perp ≤ 300 mm, |angle| ≤ 12°`); assigns beam line loads (`partition_loads` + `--export-beam-loads-csv`) and slab `dead`/`live` loads (`roof_finish_kpa = 2.5` on roof, `finish_kpa = 1.5` on floors, stairs `live = 3.5 kPa`).
3. **Engineering Self-Check (`run_engineering_design_audit`)**: outputs `secondary_deeper_than_primary_count`, beam `L/h` ranges, max slab `l_0/h`, average dead/live `kN/m²`, and total floor gravity load `kN`.
