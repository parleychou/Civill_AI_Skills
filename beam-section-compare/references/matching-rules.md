# Matching and Verdict Rules

## 1. Side Roles

- `drawing`: construction drawing, **authoritative side**. Comparison checks reference sections against drawing sections.
- `reference`: comparison side—either a YJK standard floor (via GAMA dump) or another drawing revision.
- The engine iterates over **every reference beam**, locates corresponding drawing beam segments, and compares `drawing section` vs. `reference section`.

## 2. Alignment

1. Collect columns from both sides, keep pairs with matching sections (`±25 mm`), and generate candidate translations.
2. Select the translation maximizing matched columns within `120 mm`.
3. Compute column residuals (mean / median / max) and record them in the report.

When median residual `> 150 mm` or max residual `> 600 mm`, warn that alignment may not be pure rigid translation (e.g., an inclined `10.08 deg` wing with `~0.45 m` offset).

## 3. Beam Matching

For each reference beam:

| Criterion | Default | Description |
|---|---|---|
| Angle delta | `<= 2.5 deg` | Minimal angle after normalizing to `0..180 deg` |
| Perpendicular dist. | `<= 700 mm` | Midpoint to drawing centerline; accommodates wing offsets |
| Overlap ratio | `>= 70%` | Projected overlap fraction along reference beam axis |

One reference beam may cover multiple drawing segments (split at column faces), and one long drawing segment may receive multiple reference beams.
Candidate ranking prioritizes **width compatibility** (`|ref_width - dwg_width| <= 60 mm`), then overlap length, then perpendicular distance—preventing dense secondary beams from stealing girder matches.

## 4. Drawing Section Selection

1. Pick the nearest in-situ annotation near the reference beam midpoint (a single drawing segment can hold multiple in-situ notes).
2. Fall back to the segment's centralized label if no in-situ candidate matches.
3. If the drawing segment has no section -> `REVIEW`.

## 5. Statuses

| Status | Criterion |
|---|---|
| `PASS` | Width and depth each within tolerance (default `20 mm`) |
| `FAIL` | Either width or depth exceeds tolerance |
| `REVIEW` | Drawing or reference lacks section dimension |
| `UNMATCHED` | Insufficient overlap coverage (`< 70%`) |
| `CONFLICT` | Grouping by drawing beam finds multiple differing reference sections |

## 6. Per-Drawing Aggregation (Optional View)

Aggregates reference beam verdicts onto their primary matched drawing segment:

- Missing drawing section -> `REVIEW`;
- Multiple reference sections on one drawing segment:
  - All agree with drawing -> `PASS`;
  - Any differs -> `CONFLICT`;
- Single matched reference section -> `PASS` / `FAIL`.

## 7. Tolerance Tuning Guide

| Scenario | Recommended Adjustment |
|---|---|
| Large alignment residual (skewed/mirrored wings) | Set `perp_tol` to `600–800 mm` |
| Dense beam framing (spacing `< 1.5 m`) | Reduce `perp_tol` to `400–500 mm` and keep width-compatibility priority |
| Depth-only audit | Inspect `delta[1]` or filter `comparison.csv` |
| Mixed units | Normalize both inputs to `mm` beforehand (no internal unit conversion) |
