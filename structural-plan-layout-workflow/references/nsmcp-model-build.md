# NSMcp Live-YJK & Direct-NSModel Build Contract

Authoritative rules retrieved from the live NSMcp server (`nsmcp://knowledge/contract`, `modeling-primer`, `nsmodel-floors`, `members`, `yjk-push`, `mcp-script-card-format`, `nsyjkbuilder`).

## 1. Environment Auto-Detection (`--mode auto`)

Always check `get_runtime_capabilities` first:

| Runtime Capability | Environment | Action Taken by `scripts/build_nsmodel.py` |
|---|---|---|
| `YjkHost == "available"` AND `OpenProjectValid == true` | **Live YJK running** | Verify `YjkRibbon.Group == "YJK_A1"` (建模) → `pretest` pure `NSModel` code → `commit` with `hostUsings` + `hostCode` (`AbortCurrentCmdYJKBlocking2023` + `ExecuteFunctionInYJK(BuildYJKModelForAllProduct)` + `CommandYJKSave`) → verify with `read_yjk_model(AllowNativeRefresh=true)` |
| `YjkHost == "unavailable"` (e.g., standalone Y-GAMA / plugin-console) | **No YJK host** | `pretest` pure `NSModel` code → `commit` pure `NSModel` script card directly (ZERO `NSYJKBuilder` / `hostCode`) → verify with `validate_card_output` |
| NSMcp endpoint unreachable (`127.0.0.1:52312`) | **Offline / no NSMcp** | Run with `--mode emit-only --emit-cs <file.cs> --emit-request-json <file.json>` to generate ready-to-submit C# & MCP JSON payloads |

## 2. Irreducible `NSModel` Rules (Zero-Error C# Contract)

1. **One C# Script Card for Full Floor Plans (R22)**: Any task needing `> 15` tool calls must use a single `compile_and_execute_script` card rather than chaining individual `create_beam` / `create_column` calls.
2. **Planes & Floors (R1–R6)**:
   - Never construct `NSFloor`; only author `NSStdFloor` templates and let `ClassifyFloorByTower()` expand `NSFloor` instances.
   - Floor identity is `referencePlane.OriginZ + TowerID` (`Name` is only a label). Always set `referencePlane.OriginZ` explicitly (never leave at default `0`).
   - Same XY layout & sections repeated on multiple storeys → **one** `NSStdFloor` with extra elevations in `relatedPlane = new Plane[] { ... }` (deduplicated by Z, tolerance `50 mm`).
   - Set `nsModel.BasePlane` and `nsModel.ZeroPlane` on every new `NSModel`; `ZeroPlane.OriginZ` must not be below `BasePlane.OriginZ`.
   - Insert every element via `nsModel.AddElement(...)` with non-null `Parent = std`. (There is no `AddStdFloor`.)
3. **Member Coordinates & Exact Verified Properties (World mm, NSMcp 5.0)**:
   - Mandatory `usings` MUST include `using NSFramework.NSModel;` alongside `NSFramework`, `NSFramework.NSElement`, and `NSGeo.Geometry`.
   - `NSColumn(true)`: vertical `LineCurve(new Point3d(x, y, zBottom), new Point3d(x, y, zTop))`, `Section = colSec`, `Eccx` (`int`), `Eccy` (`int`), `Rotation` (`double`), `Parent = std`.
   - `NSBeam`: `LineCurve(new Point3d(x1, y1, zTop), new Point3d(x2, y2, zTop))`, `Section = beamSec`, `Rotation = 0.0`, `Parent = std`.
   - `NSSlabDetails`: `CenterPoint = new Point3d(cx, cy, zTop)`, `Thickness = (int)thk`, `Dead = (double)dead`, `Live = (double)live` (for non-hole slabs; stairs get `RoomIsHole = false, Live = 3.5`), `RoomIsHole = (bool)isHole`, `Parent = std`.
   - Always pass `"confirm": true` and `"pretestPolicy": "required"` on both `pretest` and `commit`; call `refresh_host_project_identity` before live-YJK push and read `PretestToken` from `PretestToken` or `PretestReport.PretestToken`.
   - Beam partition line loads **can** be authored directly: `NSBeam.Load` is `List<NSBWLoad>`, and the numeric value lives on the derived load class — `new DistributedLoad { Q = q }` (base `NSBWLoad` has no numeric member). Slab line loads use `NSSlabCurveLoad` (`Curves` + `LoadSection = new SlabLineLoadDef { Q, B }`) added **after `SplitElements()`** (canonical: after `GenerateSlabs()`) — inserting before `SplitElements()` is dropped or the post-build `update_yjk_loads` → `AddSlabLineLoads`. Full contract, de-duplication rules and verification queries: [load-authoring.md](load-authoring.md). Keep `--export-beam-loads-csv` as the auditable trail.
4. **Mandatory Build Order (R7 & R16)**:
   ```csharp
   int classifyStatus = nsModel.ClassifyFloorByTower();
   if (classifyStatus != 1) { throw new InvalidOperationException("ClassifyFloorByTower failed: " + classifyStatus); }
   nsModel = NSModel.SplitElements(nsModel); // MUST reassign returned NSModel
   nsModel.GenerateSlabs();                  // generates slabs & applies NSSlabDetails
   nsModel.GenerateFloorElements();          // once, after all elements are added
   model = nsModel;
   ```
5. **Compiler & Naming Policies (R13, R23)**:
   - Zero reflection (`GetType`/`GetMethod`/`Invoke`/`dynamic` are rejected).
   - Nullable warnings are treated as errors and the `!` null-forgiving operator is forbidden—always null-check collections (`var floors = nsModel.Floors; int n = floors == null ? 0 : floors.Count;`).
   - New card nicknames must follow cute `形容词 + 的 + 名词` format (default `"勤劳的企鹅"`).

## 3. Live YJK Host Push Rules (When `YjkHost == "available"`)

- **Ribbon Check First**: Call `get_active_project_context` and confirm `YjkRibbon.Group == "YJK_A1"` (建模). If on another ribbon, stop and ask the user to switch YJK to 建模—never try to bypass the check.
- **Never call `NSYJKBuilder` in pretest `code` (R10)**. Keep `code` pure `NSModel` construction, pretest with `stage="pretest"`, then submit the **exact same `code`** + `pretestToken` at `stage="commit"` alongside `hostUsings` and `hostCode`.
- **`hostCode` Structure (R11)**:
  - `UnsafeNativeFunctions.AbortCurrentCmdYJKBlocking2023();` at statement level (outside lambdas/if/try).
  - Direct lambda argument to `UnsafeNativeFunctions.ExecuteFunctionInYJK(obj => { ... NSYJKBuilder.BuildYJKModelForAllProduct(nsModel); ... });`
  - Follow with `ExecuteFunctionInYJK(obj => { ... NSYJKReader.CommandYJKSave(); ... });` to persist to disk.
- **Verification (Mutually Exclusive Args)**: Call `read_yjk_model` with `AllowNativeRefresh=true` and `expectedOpenProjectRoot` ONLY—never combine `expectedOpenProjectRoot` with `expectedHostProjectPath` / `expectedHostProjectGeneration` on the same call.

## 4. Using `build_nsmodel.py` from Any Agent

### Path A: Direct HTTP Execution via Script (Fastest)
```powershell
# Auto-detect live YJK vs direct NSModel
python .agents/skills/structural-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/aligned_layout.json" --mode auto

# Safe sandbox pretest only (no canvas or YJK mutation)
python .agents/skills/structural-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/aligned_layout.json" --pretest-only

# Force standalone NSModel (environment without YJK)
python .agents/skills/structural-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/aligned_layout.json" --mode nsmodel
```

### Path B: Emit Request Payloads for MCP Tool Calls
If the agent calls NSMcp through MCP tools directly rather than Python HTTP:
```powershell
python .agents/skills/structural-plan-layout-workflow/scripts/build_nsmodel.py --layout-json "<dir>/outputs/aligned_layout.json" --mode emit-only --emit-cs "<dir>/outputs/build_nsmodel.cs" --emit-request-json "<dir>/outputs/nsmcp_requests.json"
```
Then pass `pretest_request` → `compile_and_execute_script`, copy the returned `pretestToken` into `commit_nsmodel_request_template` (no YJK) or `commit_live_yjk_request_template` (live YJK), and invoke `compile_and_execute_script` for commit.
