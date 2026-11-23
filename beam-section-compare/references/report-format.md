# Output Report Specification

Three files are written inside `report.output_dir`:

## `comparison.json`

```text
title
drawing           {name, beam_count, column_count}
reference         {name, beam_count, column_count}
translation       [dx, dy]                # reference coords -> drawing coords
alignment         {column_count, matched_columns, mean_mm, median_mm, max_mm}
tolerance_mm
matching          {angle_tol, perp_tol, overlap_min}
status_reference  {PASS, FAIL, REVIEW, UNMATCHED}
status_drawing    {PASS, FAIL, REVIEW, UNMATCHED, CONFLICT}
section_conflicts [{ref_section, target_section, target_source, count}]
families          [{family, target[{section,count}], reference[{section,count}]}]
rows              # Per reference beam
per_drawing       # Aggregated per drawing beam
```

`rows[]` fields:

| Field | Meaning |
|---|---|
| `ref_id` / `ref_mark` / `ref_section` | Reference beam ID, mark, and section (`Y12` for model beams without marks) |
| `ref_start` / `ref_end` | Reference endpoints transformed into drawing coordinates |
| `status` | Verdict for this reference beam |
| `match.target_id` / `target_mark` | Matched drawing beam |
| `match.target_section` / `target_source` | Drawing section and annotation source (`in_situ` / `centralized`) |
| `match.delta` | `[width_delta_mm, depth_delta_mm]` |
| `match.overlap` / `perp_mm` / `pieces` | Coverage ratio, perpendicular distance, and matched drawing segment count |

## `comparison.csv`

Excel-friendly UTF-8 BOM CSV with columns:

```text
RefMark, RefSection, DrawingMark, DrawingSection, Source, WidthDelta_mm, DepthDelta_mm, Status, Coverage, PosX, PosY
```

## `comparison.md`

1. Basis (sources, translation vector, column residuals, tolerances)
2. Summary (reference-side and drawing-side status counts)
3. Section Discrepancy List (including `REVIEW`)
4. Discrepancy Type Breakdown (`drawing section -> reference section -> count`)
5. Beam Family Section Matrix
6. Drawing Beams Missing Section Labels
7. Actionable Recommendations

## Naming Convention

`target_*` refers to the `drawing` side and `ref_*` refers to the `reference` side; report prose uses "Drawing / Reference" uniformly because `reference` may be either an analysis model or an earlier drawing revision.
