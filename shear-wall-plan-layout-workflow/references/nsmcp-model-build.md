# NSMcp Live-YJK & Direct-NSModel Build Contract (Shear-Wall Structures)

`scripts/build_nsmodel.py` converts an exported `shear_aligned_layout.json` into nullable-safe, zero-reflection C# following the authoritative `NSFramework` / NSMcp contract.

## SDK Authoring Rules Verified Against `NSFramework` (NSMcp 5.0 Contract)

1. **Mandatory `usings`**:
   - Must include `using NSFramework.NSModel;` alongside `System`, `System.Collections.Generic`, `NSFramework`, `NSFramework.NSElement`, and `NSGeo.Geometry`.
2. **Shear Walls (`NSWall` + `NSWallSection`)**:
   - Section: `var wallSec_200 = new NSWallSection { Thickness = 200 };`
   - Element: `nsModel.AddElement(new NSWall { Parent = std_1, Curve = new LineCurve(new Point3d(x1, y1, zTop), new Point3d(x2, y2, zTop)), Section = wallSec_200 });`
   - Axis is the **top edge** on `referencePlane` (`zTop`); wall height is derived from `NSFloor.Height` / `HDiffB`. Never place `NSWall` on a space floor.
3. **RC / End Columns (`NSColumn(true)`)**:
   - Vertical `LineCurve` from `(cx, cy, zBottom)` to `(cx, cy, zTop)` with `RectangleSection { Width, Height }` and axis-adapted `Eccx` / `Eccy` (when non-zero).
4. **Beams (`NSBeam`)**:
   - All link beams (`LL`), main beams (`MB`/`MBV`), roof wall beams (`RMB`), cantilever beams (`CB`), edge beams (`EB`), and secondary beams (`SB`) authored on `referencePlane` (`zTop`) with `RectangleSection { Width, Height }` and `Rotation = 0.0`.
5. **Slabs, Loads & Holes (`NSSlabDetails`)**:
   - Authored at `interior_point` (guaranteed strictly inside non-convex L/U/ring slabs), with `Thickness`, **`Dead`**, **`Live`** (kN/m²; stairs get `RoomIsHole = false` and `Live = 3.5` by default), and `RoomIsHole = true` for opening/shaft slabs.
6. **Beam Partition Line Loads CSV Fallback (E5)**:
   - Because `NSBWLoad` does not publicly expose numeric `Q/Q1/X/X1` properties, export `--export-beam-loads-csv` (`wall_id,beam_id,overlap_mm,q_kN_per_m,total_kN`) for YJK batch import.
7. **NSMcp 5.0 Pretest & Commit Envelope (E10)**:
   - Always pass `"confirm": true` and `"pretestPolicy": "required"` on both `pretest` and `commit`.
   - Before live-YJK push, call `execute_tool("refresh_host_project_identity", {})` and `get_active_project_context({})` to supply `expectedHostProjectPath` and `expectedHostProjectGeneration`.
   - Extract `PretestToken` from `PretestToken` or `PretestReport.PretestToken`.
8. **Mandatory Build Sequence**:
   - `ClassifyFloorByTower() == 1` → `NSModel.SplitElements(nsModel)` → `GenerateSlabs()` → `GenerateFloorElements()`.

## Execution Modes

```powershell
# Auto-detect live YJK vs direct NSModel via NSMcp
python .agents/skills/shear-wall-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/shear_aligned_layout.json" --mode auto

# Safe sandbox pretest only
python .agents/skills/shear-wall-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/shear_aligned_layout.json" --pretest-only

# Offline C# + MCP request JSON emission (no NSMcp required)
python .agents/skills/shear-wall-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/shear_aligned_layout.json" --mode emit-only --emit-cs "<dir>/outputs/build_shear_nsmodel.cs" --emit-request-json "<dir>/outputs/shear_nsmcp_requests.json"
```
