# Beam Section Audit Rules

Comparison target: drawing beam segments (`04_beam_segments.json`) vs. YJK standard-floor beams dumped via GAMA.

## 1. Alignment

- Search translation using **same-section column centers** only: candidate shifts = `drawing column center - YJK column center`, selecting the shift maximizing column hits within `120 mm`.
- Refine the translation vector by averaging across all matched column pairs.
- Record column residuals (mean / median / max). When residuals show systematic wing offset (e.g., `0.4–0.5 m` on an inclined wing), do not assume pure rigid translation is exact—widen `match_perp` and document it in the audit report.
- **Never** use beam lines or text labels as primary alignment anchors.

## 2. Matching

For each YJK beam segment:

1. Direction difference `<= 2.5 deg` (minimal angle after normalizing to `0..180 deg`);
2. Perpendicular distance from midpoint to drawing beam line `<= match_perp` (default `700 mm` to handle wing offsets without false-matching typical `>= 2 m` beam spacing);
3. Project along the YJK beam axis and compute overlap length with candidate drawing segments;
4. **One YJK beam may span multiple drawing segments** (split at column faces); total coverage `>= 70%` counts as matched, with the highest-overlap segment designated as the primary segment.

## 3. Drawing Section Selection

Prefer in-situ annotations, falling back to centralized beam labels:

- In-situ section width must match drawn beam width (`±60 mm`), otherwise the label belongs to an adjacent beam;
- Select the closest in-situ candidate to the YJK segment midpoint within the beam span;
- Missing section -> `REVIEW` (drawing omission), never mark `PASS`.

## 4. Verdict Rules

| Status | Condition |
|---|---|
| `PASS` | Width and depth each differ by `<= 20 mm` |
| `FAIL` | Either dimension differs by `> 20 mm` |
| `REVIEW` | Drawing lacks section, or match relies on inheritance/inference |
| `UNMATCHED` | Coverage `< 70%` (no corresponding drawing beam) |

When grouping by drawing beam, if one drawing beam maps to multiple distinct model sections, flag `CONFLICT` for manual review.

## 5. Benchmark Case Study (2026-11-23)

203 drawing segments vs. 325 YJK 4th-standard-floor beams (`z=17400`):

- `PASS`: 181, `FAIL`: 8, `CONFLICT`: 4, `REVIEW`: 7, `UNMATCHED`: 3;
- Major discrepancies found:
  - `KL5/KL7`: model `400x580`, drawing `400x750` (local beam depth drop);
  - `KL11~KL14`: drawing `400x600`, model mixes `400x600` and `400x750` along the same beam line;
  - `L10/L17`: model `300x600`, drawing `300x550` (systematic `+50 mm`);
  - `L23` series: 6 segments missing section labels on the drawing.
- 14 model-side beams had no drawing counterpart (opening trimmers, cantilever tips, etc.).

## 6. Report Requirements

Each row must include: drawing beam mark, drawing section & source, model section, delta, verdict, and coordinates;
Summary must include status counts, discrepancy breakdowns (`drawing section -> model section -> count`), and a dedicated manual-review checklist.
