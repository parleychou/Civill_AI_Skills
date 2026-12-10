# Engineering Rules, YDB Semantics, and Troubleshooting

## 1. Cross-Floor Column Inheritance Rules

When running multiple floors (low to high):
- Adjacent floors are aligned using their axis networks (`floor_alignment.compute_axis_alignment_translation`).
- Any column present on the lower floor with no matching column on the upper floor is inherited upward **before** upper-floor main/cantilever/edge/secondary beam generation starts.
- Inheritance is recursive across floors (`1F -> 2F -> 3F ...`).
- If a matched upper-floor column changes section size and shifts its geometric center, the model center stays aligned to the lower floor and the physical offset is recorded as `ecc_x` / `ecc_y` (exported to YDB `tblColSeg.EccX` / `EccY`).
- Columns are renumbered (`C001`, `C002`, ...) after inheritance.

## 2. Roof Floor (`is_roof: true`) Rules

- Use `roof_look_lines` (when configured) as the roof plan scope boundary—do not treat roof scope lines as slab openings.
- Merge `stair` regions into `opening_regions` on the roof so stair voids block both columns and beams.
- Apply lower-floor column inheritance first, filter out columns inside roof openings, and rebuild the roof's local primary beam system (`main_beams`, `validation_beams`, `cantilever_beams`, `edge_beams`).
- Build final roof slabs from the roof primary beam network, then compare each roof slab directly against aligned lower-floor secondary beams:
  - If aligned lower-floor secondary beams fall inside (full segment or midpoint) a roof slab, project that complete set into the roof slab.
  - Otherwise, apply roof cross-beam fallback for that slab only.
- Block any roof secondary beam inside roof openings or outside the roof scope.

## 3. Secondary Beam & Wall Centerline Rules

- Generate wall centerlines before secondary beams (`wall_centerline.py`); secondary-beam generation consumes finished wall centerlines and never re-parses raw wall outlines.
- Root slabs may be pre-split by stair boundaries only, never by opening boundaries.
- Order of candidate selection inside each slab:
  1. Forbidden-trimmed wall-direction candidates for stair/opening-constrained local slabs.
  2. Short-span wall-aligned beams first; long-span wall-aligned beams only when walls remain and short-span produced none.
  3. Add one beam, rebuild child slabs, and recurse strictly within the parent slab.
  4. Add cross beams only to child slabs with no remaining wall candidates, no stair/opening overlap, and both spans `> 6000 mm`.
- Reject candidates that intersect stairs/openings, fail to connect both ends to existing beams, or run nearly parallel within `1000 mm` of a main beam.

See [wall-centerline-rules.md](wall-centerline-rules.md) and [secondary-beam-rules.md](secondary-beam-rules.md) for the complete geometric specifications.

## 4. Beam Section & Slab Thickness Rules

- Every beam must carry a span-based `section` (`width`, `depth`, `label`) before drawing or export.
- Before exporting slabs to YDB, explicitly break all beam lines at every beam-beam intersection (`slab_topology.build_slab_topology`) and build slab polygons from the broken beam network.
- Slab thickness is controlled by the slab's short span.
- If an opening region covers at least `90%` of a slab polygon's area, keep the slab row in `tblSlab` and set `RoomIsHole = 1`.

## 5. YJK `.ydb` Export Rules

- Default export mode is `--source drawn` (reads verified `*_auto` CAD layers). Use `--source generated` only when explicitly rebuilding layout geometry during export.
- Each standard floor keeps its own floor-local `tblJoint`, `tblAxis`, and `tblGrid` IDs. Never merge node or axis IDs across floors; floor alignment is strictly a whole-floor `(dx, dy)` coordinate translation.
- `tblBeamSeg.Rotation` is rotation around the beam's longitudinal axis—**always export `Rotation = 0.0`** unless the user explicitly requests torsional rotation.
- Stacked batch insertion (`DatabaseInsertStack` + `executemany`) commits once per export to prevent slow writes and partial files.
- Always validate exported `.ydb` files against bundled `assets/mini.ydb` using `scripts/engine/ydb/validate_yjk_db.py --summary --fail-on-error` (run automatically by `scripts/export_ydb.py`).

## 6. Troubleshooting & Failure Recovery

### AutoCAD COM Unavailable (`[WinError -2147221021] Operation unavailable`)
- **Multi-version ProgID mismatch (common when AutoCAD 2023 + 2024/2025 coexist):** `HKCU\Software\Classes\AutoCAD.Application` may point to an older AutoCAD (e.g., `AutoCAD.Application.24` / 2023) while AutoCAD 2024 (`AutoCAD.Application.24.3`) is running. Our bundled `connect_autocad()` helper automatically probes `AutoCAD.Application`, `25`, `24.3`, `24.2`, `24.1`, `24`, `23.1`, `23`. To fix system-wide for standalone `pyautocad` scripts, point `HKCU\Software\Classes\AutoCAD.Application\CurVer` to `AutoCAD.Application.24.3` and its `CLSID` to `{AF18D91C-A699-4578-ADC6-972F3BA007F0}` (AutoCAD 2024).
- **Privilege mismatch (UAC):** Ensure AutoCAD and the Python terminal run at the same integrity level (both non-Admin recommended).
- **Isolated agent desktop (`WinSta0\exebox-*` vs `WinSta0\Default`):** Sandboxed CLI shells cannot see interactive desktop COM ROT entries (`ROT count = 0`). Either run `inspect_project.py` / `run_layout.py` from a normal desktop PowerShell window, OR export the floor plan to `.dxf` in AutoCAD (`WBLOCK` / `DXFOUT`) and run the offline `--dxf` backend (`inspect_project.py --dxf` + `run_layout.py --dxf ... --out-dxf ...`).

### AutoCAD COM Busy (`被呼叫方拒绝接收呼叫` / `Call was rejected by callee`)
- Built-in retry logic (`COM_RETRY_COUNT = 8`, `1.0 s` delay) handles transient busy states automatically.
- If retries still fail: click inside AutoCAD to dismiss any modal dialog or active command (`Esc`), confirm no file-save prompt is open, and rerun the same CLI command.

### Zero Axes or Zero Columns Extracted
- Run `inspect_project.py --project-dir "<dir>" --inspect-cad --dwg "<file.dwg>"` (or `--dxf "<file.dxf>"`) to inspect actual layer names (including nested blocks and `$0$`/`|` XREF prefixes, which are automatically stripped).
- Update `layers.axis` and `layers.column` in `layout_config.json`—different design institutes use different CAD layer conventions (e.g., `AXIS`, `DOTE`, `COL`, `S-COL`, `建-结构-钢砼`, `通-轴网-轴线`).

### Combined Multi-Floor Architectural DWG
- If the project folder only contains a combined plan sheet (e.g., `A10-2#楼平面图.dwg` with 1F–RF side by side in ModelSpace), do not run layout on the uncropped sheet: axis detection will mix multiple floor grids together.
- Either:
  1. WBLOCK / split each floor into its own DWG or DXF (`1F.dwg`, `2F.dwg` / `2F.dxf`), **OR**
  2. Set per-floor `"region_bbox": [xmin, ymin, xmax, ymax]` in `layout_config.json` (or pass `--region-bbox xmin,ymin,xmax,ymax` to `run_layout.py`) so only that floor's entities are extracted.

### Shear-Wall Building (`structural_system: "shear_wall"`)
- `inspect_project.py` flags shear-wall projects automatically when reference YDB `tblWallSeg` count dominates `tblColSeg`.
- The current engine automates column-supported frame layout (`axes`, `columns`, `beams`, `slabs`). Do not fabricate shear-wall models with frame columns; stop and confirm scope with the user.

### Export Timeout or Partial YDB
- Check if a Python export process is still running and stop it before retrying.
- Run `export_ydb.py` again from scratch (it copies a fresh `assets/mini.ydb` template). Never present a `.ydb` file where `incomplete_by_floor_tables` is non-empty or `validation.valid` is `false`.
