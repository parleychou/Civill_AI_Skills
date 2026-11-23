# Benchmark Layer & Block Mapping Example

Sample drawing: 5th-floor structural plan (`2#-5F-LB` / `2#-2F~6F-KZ`), measured 2026-11-23.

## Blocks

| Content | Block Name | Notes |
|---|---|---|
| Beam lines / openings / stairs | `2#-5F-LB` | Insertion `(0,0)`, no shift needed; beam lines on `2#-5F-LB$0$S-BEAM-I` |
| Columns | `2#-2F~6F-KZ` | Insertion `(0,-652252.5)` **requires transform**; 41 closed polylines on layer `0` |
| Beam flat-method text | `b-5f` | Layer `b-5f$0$S-BEAM-TEXT-*`, text already in world coordinates |
| Slab text / rebar | `s-5f` | Layer `s-5f$0$S-SLAB-TEXT`, includes slab rebar annotations |
| Grid + slab thickness table | `2#-GRID-100` | Axis bubbles, dimensions, part of `S-SLAB-TEXT` |
| Roof columns | `2#-RoofKZ` | Unused on this storey |

Block insertion point, rotation, and scale all participate in coordinate transformation; layer `0` entities inside a block inherit the block's structural role.

## Layer Families

| Family | Layer Keyword | Measured Count |
|---|---|---|
| Beam edges | `S-BEAM-I` | 406 lines -> 203 centerlines |
| Beam text | `S-BEAM-TEXT` | 522 texts (incl. rebar): 54 beam marks, 34 in-situ sections |
| Columns | `S-COLS` (layer `0` inside block) | 41 polygons |
| Slab text | `S-SLAB-TEXT` | 360+ texts, 4 slab thickness table rows |
| Openings | Opening layer | 39 polylines/lines (currently not deducted from slabs) |

## Flat-Method Text Patterns

- Centralized labels: `KL5(7a) 400x750`, `L6(3a) 250x600` on `...-KL-N` / `...-CL-N`;
- In-situ sections: standalone `400x580`, often paired nearby with `(-0.150)` slab drop notes and `5Φ25` rebar;
- Marks like `L23(1)` without section dimensions represent drawing omissions and are flagged for review.

## Slab Thickness Table

`LB1=120`, `LB2=120`, `LB3=150`, `LB4=300`, with general note `"Unmarked slabs are LB1"` (all 119 slabs modeled at `120 mm`).

## Coordinates & Building Geometry

- World coordinates approx. `x = 11,693,000..11,753,000 mm`, `y = 7,960,000..8,000,000 mm`.
- Subtracting auto origin `(11,693,000, 7,960,000)` keeps canvas coordinates within `0..60,000 mm`.
- Main tower is orthogonal with a `10.08 deg` skewed east wing (column angles `10.08` / `-79.92`). Skewed wing beams showed `~0.45 m` offset vs. model, requiring `match_perp = 700 mm` during section audit.
