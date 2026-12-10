# NSMcp Live-YJK Retrieval & Interactive C# Cluster Card Guide

This reference documents the verified end-to-end workflow implemented in
`scripts/deploy_nsmcp_cluster_card.py` and demonstrated with the bundled real-project samples in
`assets/nsmcp_sample/` (derived from a live 7-story, 296-column YJK model `2.yjk`).

---

## 1. Per-Floor Live Column Retrieval (Zero Duplicates, Exact 3D Geometry)

When querying a live YJK model through NSMcp (`http://<host>:52312/mcp`, header `X-NSMCP-Token`
from `%LOCALAPPDATA%\NSMcp\session.endpoint.json` + `session.token`):

1. **Discover authoritative host project identity**:
   - Call `get_active_project_context` to obtain `expectedHostProjectPath` and
     `expectedHostProjectGeneration` (required as top-level arguments on guarded calls).
2. **Read `.ymd` floor & column geometry tables (`sqlite3`)**:
   - `tblFloor` (`No_`, `LevelB`, `Height`, `idNew` → maps directly to NSMcp `floorId`).
   - `tblColSeg` (`idNew` → maps directly to NSMcp `FemId`, plus `SectID`, `JtID`, `EccX`, `EccY`, `Rotation`, `HDiffB`).
   - `tblColSect` (`b`, `h`) and `tblJoint` (`X`, `Y`).
3. **Query live results PER FLOOR (`floorId`) with `limit=50`**:
   - Call `execute_tool("get_concrete_column_result_summary", {"floorId": flr_idnew, "limit": 50, "offset": ...})`.
   - Call `execute_tool("get_column_axial_compression_summary", {"floorId": flr_idnew, "limit": 100, "offset": ...})`.
   - **Why per-floor with `limit=50`?**
     - Global cross-floor paging without `floorId` can re-order rows across pages and drop or duplicate columns.
     - Floors with 80+ columns can exceed the per-response JSON payload cap when `limit=200`; `limit=50` stays reliably fast and complete.
   - Read `axialCompressionRatio` explicitly (never take `max()` over all keys, which would pick up `axialCompressionLimit = 0.85`).

---

## 2. Interactive C# Script Card Contract (`MCPScriptHostCard`)

The generated card (`assets/nsmcp_sample/sample_present_column_clusters.cs`) adheres strictly to
NSMcp 5.0 rules:

### 2.1 Typed Integer Input Port (`groupIndex`)
- Declared via `inputSchema` (version `1`) on `stage="commit"`:
  ```json
  {
    "version": 1,
    "inputs": [
      {
        "id": "group_index",
        "name": "groupIndex",
        "displayName": "GroupIndex (0..18, -1=All)",
        "type": "int",
        "default": 0,
        "optional": true,
        "widget": "number"
      }
    ]
  }
  ```
  *(Note: NSMcp's supported widget hints are `number`, `text`, and `boolean`; use `"type": "int"` with `"widget": "number"`.)*
- **Native Canvas Slider Wiring**: Add Y-GAMA's native `数字滑动条` (`CardGuid = 85fcf09d-29bd-4fdd-a97e-d052ce2da545`) via `add_card`, configure `Settings = [{"Name":"minimum","Value":-1}, {"Name":"maximum","Value":K-1}, {"Name":"step","Value":1}, {"Name":"current","Value":0}]`, wire `#0 -> groupIndex` via `connect_card_ports`, and execute the script card so `Decimal` slider values drive `int groupIndex` live on drag.
- **Two-Stage Pretest + Commit Split**:
  - `inputSchema` is a canvas commit field (omitted on `stage="pretest"`).
  - Put all pure `NSGeo.Geometry.Mesh` + `DataContainer<Mesh>` rendering logic inside a local function `RenderClusterPreview(int requestedGroup, bool emitLog)` in `code`, and end `code` with `model = RenderClusterPreview(0, false);` so isolated `stage="pretest"` (`pretestPolicy="required"`) compiles and verifies the entire geometry pipeline cleanly.
  - On `stage="commit"`, pass the identical `code`, `pretestToken`, `inputSchema`, and `hostCode = "model = RenderClusterPreview(groupIndex, true);"` so changing `groupIndex` on the live canvas dynamically re-renders the selected cluster in `< 20 ms` with zero native YJK lock contention.

### 2.2 Native-Color 4-Card Graph (`预览几何` / `CustomizeRenderingCard`)
Y-GAMA's default script-card preview renders all meshes in a single monochrome preview color (ignoring `Mesh.VertexColors`). To render referenced columns and rebar details in **distinct true RGB colors while keeping every column at its exact original 3D location and true `B × H` section**, deploy the paired 4-card native color graph:

| Card | Type / GUID | Role |
| :--- | :--- | :--- |
| **`数字滑动条`** | `DecimalSliderCard` (`85fcf09d-29bd-4fdd-a97e-d052ce2da545`) | Integer slider (`minimum=-1, maximum=K-1, step=1`), wired into both script cards' `groupIndex` input |
| **`聪明的企鹅`** | `MCPScriptHostCard` (`PreviewEnabled = false` in `hostCode`) | Outputs `cluster_geo` (`DataContainer<Mesh>`, branch `{0}`): all columns at their **exact original 3D world locations `(x, y, zBot..zTop)` & exact `B × H` sections** (zero collars, zero shrinking) + 9 per-color sub-meshes of the enlarged 16G101-1 rebar cross-section & 3D parameter texts |
| **`彩色的企鹅`** | `MCPScriptHostCard` | Outputs 1-to-1 matching `cluster_colors` (`DataContainer<Color>`, branch `{0}`): vivid crimson-orange `(255, 239, 58, 36)` for referenced columns and soft translucent cool gray `(70, 180, 192, 208)` for non-selected columns (or all `K` distinct cluster RGB colors when `groupIndex == -1`), plus per-part engineering colors for the rebar section & texts |
| **`预览几何`** | `CustomizeRenderingCard` (`e20c620e-d835-4e7f-b3ac-2f546172ec85`) | `几何物体` ← `cluster_geo`, `颜色` ← `cluster_colors`. Renders every column at its original location in its exact assigned color alongside the full-color rebar cross-section & parameter plaque |

---

## 3. Running & Updating the Card

```powershell
# Full live pipeline: fetch from open YJK via NSMcp -> KMeans -> DXF/Excel/HTML/PNG -> deploy C# card
python .agents/skills/column-rebar-kmeans-grouping/scripts/deploy_nsmcp_cluster_card.py `
  --output-dir outputs/col_kmeans --mode by-section --k auto --k-max 5 --card-name "聪明的企鹅" --default-group 0

# Offline emit-only using the bundled 2.yjk sample files (no live YJK needed)
python .agents/skills/column-rebar-kmeans-grouping/scripts/deploy_nsmcp_cluster_card.py `
  --live-json .agents/skills/column-rebar-kmeans-grouping/assets/nsmcp_sample/sample_live_2yjk_columns.json `
  --clusters-json .agents/skills/column-rebar-kmeans-grouping/assets/nsmcp_sample/sample_column_clusters.json `
  --output-dir outputs/sample_card --emit-only
```
