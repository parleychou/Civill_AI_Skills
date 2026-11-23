---
name: dwg-floor-to-gama-model
version: 1.0.0
display_name: DWG Floor to GAMA Model
display_name_en: DWG Floor to GAMA Model
description: Convert an open AutoCAD structural floor plan (DWG) into a GAMA canvas NSModel (columns, beams, and slabs) without mutating the YJK project, mark beam segments back onto the DWG, and optionally audit drawing beam sections against a YJK standard floor.
description_zh: Convert an open AutoCAD structural floor plan (DWG) into a GAMA canvas NSModel (columns, beams, and slabs) without mutating the YJK project, mark beam segments back onto the DWG, and optionally audit drawing beam sections against a YJK standard floor.
description_en: Convert an open AutoCAD structural floor plan (DWG) into a GAMA canvas NSModel (columns, beams, and slabs) without mutating the YJK project, mark beam segments back onto the DWG, and optionally audit drawing beam sections against a YJK standard floor.
license: Apache-2.0
---

# DWG Structural Floor Plan -> GAMA Canvas Model

## Purpose

Turn an **open structural floor-plan DWG** into two deliverables:

1. Verifiable **beam segment annotations** on the drawing (`B001...Bnnn` + beam mark + section);
2. A single-storey **NSModel** (columns + beams + slabs) on the GAMA canvas, emitted strictly at the card outlet **without writing to the YJK project**.

Optional third deliverable: compare model or YJK standard-floor beam sections against the drawing beam by beam and export a discrepancy report.

## Applicability & Non-Goals

Suitable when:

- Construction drawings represent beams with double lines and annotate sections using flat-method text (e.g., `KL5(7a) 400x750`, in-situ `400x580`);
- You need a rapid "as-drawn" model for design review, comparison, or scheme demos;
- You want beam segment IDs written back onto the DWG to cross-reference against the model or calculation sheets.

Not suitable when:

- You need full flat-method rebar reconstruction (exact span counts, top support bars, continuous bars);
- You need direct `.ydb` generation or direct YJK project modification;
- Input drawings are PDFs/images, or beams are not drawn as double lines.

## Prerequisites

| Item | Requirement |
|---|---|
| AutoCAD | Target drawing is open and active in AutoCAD (verified by `drawing.name_contains`) |
| Python | Python 3.10+ environment with `pyautocad` installed (`pip install pyautocad`) |
| GAMA | GAMA plugin active inside YJK with MCP reachable (`get_runtime_capabilities` returns `codeExec=supported`) |
| Permissions | Reading an existing YJK model requires YJK to be in Modeling or Pre-processing & Analysis mode |

## Workflow Steps

### 1. Create Configuration

Copy `config.example.json` into your working directory and set three key fields: `drawing.name_contains`, `blocks`, and `storey.height`.
When `blocks` are left empty, `scan_drawing.py` recommends blocks automatically based on layer families (picking the block with the most beam lines and the block with the most column polylines).

See `references/configuration.md` for all schema fields and tolerances.

### 2. Run the Extraction Pipeline

```bash
python scripts/run_pipeline.py --config my_config.json
```

Individual stages (re-runnable independently):

| Script | Artifact(s) | Purpose |
|---|---|---|
| `scripts/scan_drawing.py` | `01_inventory.json` / `02_raw_entities.json` | Recursively explodes block references and exports world-coordinate entities and layer inventory |
| `scripts/extract_members.py` | `03_members.json` | Pairs beam double lines into centerlines (`width` = spacing) and converts column polygons to centers/sections/angles |
| `scripts/beam_sections.py` | `04_beam_segments.json` | Matches centralized + in-situ labels; in-situ section width must match drawn beam width (`±60 mm`) |
| `scripts/build_slabs.py` | `05_slabs.json` | Extends beam ends -> traces closed planar faces -> slab regions; reads slab thickness table |
| `scripts/emit_model_csv.py` | `model_data.csv` / `model_meta.json` | Normalizes coordinates for runtime consumption inside the GAMA canvas card |

### 3. Mark Beam Segments on the DWG (Optional, Recommended)

```bash
python scripts/mark_beams.py --config my_config.json
```

Creates three auto-layers: `BEAM_SEG_auto` (centerlines), `BEAM_SEG_END_auto` (end ticks), and `BEAM_SEG_ID_auto` (`B001 KL5-1 400x750`).
Only those three layers are cleared on re-run. **The script does not save the DWG**—save manually after reviewing.

### 4. Submit the GAMA Card

Replace `__CSV_PATH__` and `__STOREY_HEIGHT__` in `assets/gama_model_card.cs`, then call:

```text
compile_and_execute_script(
  stage="commit",
  code=<substituted C# card body>,
  usings=["System","System.Collections.Generic","System.Globalization",
          "NSFramework.NSElement","NSFramework.NSModel","NSGeo.Geometry"],
  cardName="<Adjective> <Noun>",     # e.g., Detailed Beam Plan
  placement="final",
  mode="compile_and_execute",
  pretestPolicy="required",          # First submission: obtain token via pretest before commit
  pretestToken=<token from pretest>, # Re-runs refreshing data only may use skip + reason
  confirm=true,
  expectedHostProjectPath=..., expectedHostProjectGeneration=...)
```

Key rules (see `references/gama-card-rules.md` for full caveats):

- Assign `model = nsModel;` only—**never call `NSYJKBuilder`**, which mutates the YJK project directly.
- `System.IO` is allowed inside the card `code` body, **forbidden** inside `hostCode`.
- Wrap all host API calls inside `UnsafeNativeFunctions.ExecuteFunctionInYJK(obj => ...)` lambdas.
- Nullable warnings are treated as errors and `!` is disallowed: assign `as` results to `var` and check for `null`.
- Inspect the generated `NSModel` at card outlet `floor_model` directly on the canvas.

### 5. Verify Model Counts

Compare `model_meta.json` against the card `Print` log: column count, beam segment count, and slab seed count should match (`GenerateSlabs` may produce slightly fewer slabs where rooms are unclosed).

Cross-reference drawing labels to model beams using `04_beam_segments.json` `id` values or the `B001...` tags written in Step 3.

### 6. Optional: Audit Beam Sections Against YJK

1. Run `assets/gama_dump_floor.cs` inside GAMA to `Print` beams/columns (`B|...` / `C|...` lines) of the target standard floor and save them to two text files;
2. Run:

```bash
python scripts/audit_sections.py --config my_config.json \
    --beams-dump yjk_beams.txt --columns-dump yjk_columns.txt
```

Outputs `06_section_audit.json` and `06_section_audit.md`. See `references/audit-rules.md` for matching and judgment rules.

## Key Conventions

- **Layer families** match by substring keyword (defaults: `S-BEAM-I`, `S-BEAM-TEXT`, `S-SLAB-TEXT`, `S-COLS`), matching nested block layers like `Block$0$S-BEAM-I`; see `references/layer-families.md` for benchmark mappings.
- **Beam width hard constraint**: in-situ centered section text must match drawn beam width within tolerance (`±60 mm`) to avoid snapping onto adjacent secondary beams.
- **Coordinate normalization**: model coordinates = drawing coordinates − `storey.origin` (auto-computed from bottom-left bounding corner when `null`).
- **Units**: consistent millimeters (`mm`); `storey.height` uses structural floor height (e.g., `4200`).

## Known Limitations

- Slab regions come from closed beam-grid loops and **do not deduct slab openings**; opening edge beams act as slab boundaries.
- Beam segments missing section labels fall back to `width x 400` and are listed in `model_meta.json` under `assumed_section_segments` for manual confirmation.
- Span numbering is auto-generated (`family-seq.seg`) for location tracking; use `--marks-from` to import an existing segment-to-beam-mark mapping.
- Non-rectangular columns (chamfered or skewed edges) are modeled using their bounding rectangle.

## Files

```text
scripts/     run_pipeline.py   scan_drawing.py   extract_members.py  beam_sections.py
             build_slabs.py    emit_model_csv.py mark_beams.py       audit_sections.py
             lib_geometry.py   lib_config.py
assets/      gama_model_card.cs  gama_dump_floor.cs
references/  gama-card-rules.md  layer-families.md  audit-rules.md  configuration.md
config.example.json
```
