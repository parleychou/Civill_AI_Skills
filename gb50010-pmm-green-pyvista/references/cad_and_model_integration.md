# CAD 截面配筋主动获取与结构软件内力对接指南

## 1. CAD 截面与配筋提取约定（`scripts/cad_extractor.py`）

### 1.1 自动图层与几何识别策略
提取器同时支持 **DXF 文件（`ezdxf` 优先 + 内置纯 Python ASCII DXF 解析器）** 与 **Windows 实时 AutoCAD COM ActiveX**：

| 识别目标 | 匹配图层关键词（不区分大小写） | 几何启发式兜底规则 |
| :--- | :--- | :--- |
| **混凝土外轮廓** | `CONC`, `OUTLINE`, `COL`, `WALL`, `SECTION`, `ZHU-L`, `截面`, `柱`, `墙`, `轮廓` | 闭合 `LWPOLYLINE` / 大 `CIRCLE` 中有向面积最大者 |
| **内部开洞** | `HOLE`, `OPENING`, `DUCT`, `VOID`, `洞`, `开洞` | 严格位于外轮廓内部（多数顶点在轮廓内）、非钢筋/箍筋图层且半径大于纵筋阈值（默认 $r > 26\text{ mm}$）的闭合轮廓或圆；自动过滤 `STIRRUP`/`箍筋`/`REBAR` 图层闭合多段线，避免箍筋被误判为开洞 |
| **纵向钢筋** | `REBAR`, `STEEL`, `BAR`, `GJ`, `D0`, `钢筋`, `纵筋`, `配筋` | 半径位于 $[3.5, 26]\text{ mm}$ 的小圆（`CIRCLE`）、**2 顶点闭合 `DONUT` 多段线（`|bulge| >= 0.5`，天正/探索者/盈建科柱详图最常见画法）**、钢筋块引用（`INSERT`）或 `POINT`；若示意圆直径与文字标注不一致，输出警告并支持 `--prefer-annotation-diameter` |
| **材料与配筋标注** | 任意图层 `TEXT` / `MTEXT`（含表内 `DT`） | 正则自动识别 `C15`–`C80`、`HRB400`/`HRB400E`/`HRB500`/`HRB500E` 及 `19C25`、`4Φ22`、`%%130`/`%%132`/`%%133`/`%%160`（TSSD/YJK 中 `%%160` 对应 HRB400）直径标注 |

### 1.2 实时 AutoCAD COM 与无头 ObjectDBX 读取（Windows）
1. **实时选择集模式（`extract_from_autocad_com`）**：在 AutoCAD 中打开施工图并框选目标截面运行 `--cad-autocad`（要求 Python 与 AutoCAD 处于同一 UAC 权限级别）。
2. **无头 ObjectDBX 批量柱表模式（`extract_column_detail_table_from_dbx`，推荐用于含多个柱大样或已加 `.dwl` 锁/提权打开的 DWG）**：
   - 将目标 `.dwg` 复制到临时目录后，通过 `app.GetInterfaceObject("ObjectDBX.AxDbDocument.24")` 纯内存打开，彻底绕开 UAC `MK_E_UNAVAILABLE`、缺失 SHX/天正代理弹窗阻塞与 `accoreconsole` AEC 卡死问题；
   - 自动记录调用前后的 `acad.exe` PID 差集并在退出时仅清理本次拉起的隐藏进程，绝不影响用户正在操作的 AutoCAD 窗口；
   - 自动按详图放大比例（常见 `3:1`，即 `--detail-scale 3.0`）将 `zhu-L` 轮廓与 `D0` 纵筋 `DONUT` 还原至真实毫米坐标，并可同步提取平面柱块（如 `2-KZ`）与编号文字用于后续与 NSMcp 坐标匹配。

---

## 2. `y-gama-mcp` 构件内力获取协议（`scripts/forces_extractor.py`）

### 2.1 Agent 主动调用模式（推荐）
若当前运行环境中已配置 `y-gama-mcp` MCP Server，Agent 应：
1. 调用 `y-gama-mcp` 提供的构件查询工具获取目标柱/墙肢的组合内力（`N, Mx, My` 及工况/组合号）。
2. 将工具返回的 JSON 原样落盘（如 `ygama_forces.json`），或直接传入 `parse_ygama_mcp_payload(payload)`。
3. 解析器自动兼容以下常见 MCP 返回封装格式：
   - 标准 MCP `{"content": [{"type": "text", "text": "...json..."}]}`
   - JSON-RPC 2.0 `{"jsonrpc": "2.0", "result": {...}}`
   - 扁平数组或嵌套字典 `{"member_id": "...", "combinations": [...]}` / `{"forces": [...]}`。

### 2.2 脚本直连 `y-gama-mcp`（HTTP 或 Stdio）
- **HTTP JSON-RPC**：`--ygama-mcp-url http://127.0.0.1:8000/mcp --ygama-mcp-tool get_member_forces --member-id KZ-12`
- **Stdio 子进程**：`--ygama-mcp-cmd "python -m ygama_mcp.server" --ygama-mcp-tool get_member_forces --member-id KZ-12`

### 2.3 实时 `NSMcp`（Y-GAMA / YJK v5）实战对接契约（`NSMcpLiveClient`）
当本机（或通过 SSH 隧道）运行着 Y-GAMA / YJK 的 `penguin-nsmcp` 服务时，直接使用 `scripts/forces_extractor.py` 中的 `NSMcpLiveClient`：
1. **自动发现端点与 Token**：读取 `%LOCALAPPDATA%\NSMcp\session.endpoint.json` 获取 `baseUrl`（如 `http://10.49.50.212:52312` 或隧道 `http://127.0.0.1:52312`）与 `tokenPath`，**务必读取文件文本内容**填入请求头 `X-NSMCP-Token`（直接传路径会返回 401）。
2. **LongTail 转发与互斥身份契约**：
   - 所有业务工具必须经 `execute_tool` 转发；
   - `host-lifecycle` 类（`query_model_elements`、`get_active_project_context`、`list_model_sections`）：将 `expectedHostProjectPath` + `expectedHostProjectGeneration` 放在 `execute_tool` **外层**（与 `toolName` 同级）；
   - `yjk-native-open` 类（`read_yjk_model`、`read_yjk_live_results`、`get_concrete_column_result_summary`、`get_column_axial_compression_summary`）：将 `expectedOpenProjectRoot` 放在嵌套 `arguments` **内部**；两者混传会触发 `MCP_YJK_PROJECT_IDENTITY_MISMATCH`。
3. **超大结果自动读缓存**：单页响应超过 40,000 字符时，NSMcp 返回 `LargeResult.Path` 指向 `%LOCALAPPDATA%\NSMcp\cache\data\dc-*.json`，`NSMcpLiveClient.call_tool()` 会自动透明加载该 JSON。
4. **核心柱结果查询组合**：
   - 先调用 `ensure_session_model()`（即 `read_yjk_model {"AllowNativeRefresh": true}`）将当前已计算工程（`projStatus=3500`）载入会话；
   - 调用 `read_live_floor_results(floor_id, result_type)`（`RequestType="构件"`、`ElementKind="column"`），核心 `result_type` 包括：
     - `"柱基本荷载组合"`：返回全组合上下端内力（`fx_0/1, fy_0/1, fz_0/1, mx_0/1, my_0/1, mz_0/1` 及 `loadCase` 名称）；
     - `"混凝土柱配筋"`：返回 `mainBar_0/1, mainRatio_0/1, corner, axialX_0/1, axialY_0/1, hoopX_0/1`；
     - `"柱轴压比"`：返回 `axialCompressionRatio, axialCompressionLimit, force, combinationId`。
5. **符号约定与地震 $\gamma_{RE}$ 核对**：
   - 本求解器内部严格采用：**轴力受压为正（$N > 0$）、受拉为负（$N < 0$）**。
   - **重要**：NSMcp 实时 `柱基本荷载组合` 与 `wpj*.out` 中轴力 `fz` / `N` 均为**受压为负**，`NSMcpLiveClient.basic_combos_to_member_forces()` 自动执行 `N_kN = -fz` 转换，并依据 `loadCase` 中是否含 `"地震"` 标记抗震组合（按 GB 50011 表 5.4.2，偏压柱取 $\gamma_{RE}=0.80$、非地震组合取 $1.00$）。
6. **CAD 柱编号与 NSMcp `FemId` 几何映射**：使用 `match_cad_columns_to_nsmcp()` 通过平面质心初对齐 + 中位偏移 `(dx, dy)` 精修，将 CAD 柱定位图上的编号（如 `2-KZ-1`~`2-KZ-4`）自动精确映射至 NSMcp 各层 `FemId`。

---

## 3. SAP2000 / ETABS 实时 OAPI 对接约定

### 3.1 坐标轴与符号自动转换
- CSI 软件（SAP2000 / ETABS）默认：
  - 轴力 `P` 为**受拉为正、受压为负** $\implies$ 提取器自动执行 `N_kN = -P`。
  - 截面局部 3 轴弯矩 `M3` 默认映射为 `Mx_kNm`，局部 2 轴弯矩 `M2` 映射为 `My_kNm`（若截面绕轴旋转 $90^\circ$，可通过 `swap_m2_m3=True` 或 `--swap-moments` 互换）。
- 提取器在调用 `Results.FrameForce` / `Results.PierForce` 前会自动调用 `SetPresentUnits(kN_m_C)`，保证输出严格为 `kN` 与 `kN·m`，调用结束后恢复原单位制。

---

## 4. NSMcp NSView 原生 C# 脚本卡片渲染架构（`scripts/nsview_renderer.py`）

在 Y-GAMA 内嵌于 YJK（`plugin-gama`）时，独立渲染会话工具（`open_render_session` / `create_render_object`）不可用（返回 `MCP_RENDER_UNAVAILABLE`），而 **Y-GAMA C# 脚本卡片（`MCPScriptHostCard`）+ 原生 `预览几何`（`CustomizeRenderingCard`）** 在 `plugin-gama` 与独立版 GAMA 中均可直接向 NSView 输出高质量半透明彩色 3D 几何。

### 四卡交互拓扑
```text
[Integer Slider: sectionIndex (0 .. N, step=1; 0=渲染全部, 1..N=单截面)]
    ├──► [MCPScriptHostCard: 几何卡 (int sectionIndex, PreviewEnabled=false)] ──► (几何物体) [预览几何 CustomizeRenderingCard]
    └──► [MCPScriptHostCard: 色彩卡 (int sectionIndex, 1-to-1 同源解析)]      ──► (颜色)     [预览几何 CustomizeRenderingCard]
```

- **与 HTML Three.js 100% 视觉一致的元素分色、半透明曲面与内力点渲染策略**：
  1. **严禁包裹 `Brep`，直接输出原生几何图元（最关键经验）**：经反汇编验证，`CustomizeRenderingCard::Build` 仅接收 `Surface`（含 `NurbsSurface`）、`Sphere`、`Point3d`、`Line`、`Curve`（含 `PolylineCurve`）、`Mesh`、`BrepFace`、`Box` 等 15 类原生图元，**会静默忽略所有 `Brep`**！因此卡片内各渲染函数必须直接输出：
     - **平滑半透明曲面（无三角网格边）**：`RenderTransparentSurfaceBands` 直接输出原始 `NurbsSurface`（`Surface`），配合 `Color.FromArgb(85, r, g, b)`（`NSRenderProperty.set_Color` 自动写入 `Transparency = A / 255.0 ≈ 0.33`，呈现约 67% 半透明 coolwarm 渐变，彻底消除三角网格线）；
     - **纵向经线与等轴力网格**：`RenderMeridiansAndContours` 以 `PolylineCurve` 绘制 **8 条 45° 纵向经线（Vertical Meridians）**、水平等轴力环、金色 `N=0` 纯弯环及 $\alpha=0^\circ/45^\circ/90^\circ$ 切片曲线；
     - **双保险内力点渲染**：`RenderForcePointsAndRays` 对每个组合内力点**同时输出原生 `Point3d`（`CustomizeRenderingCard` 自动以大点径 `PointWeight.qPtWt500` 绘制，远景也清晰）与原生 `Sphere`（近景具 3D 体积感）**（安全 $\text{D/C}\le 1$ 翠绿、超限 $\text{D/C}>1$ 放大鲜红），并输出 Top-5 控制 `Line` 射线及天蓝色 `Point3d` + `Sphere` 曲面交点；
     - **2D 截面与状态条（零冲突分区布局）**：为避免 2D 截面、状态栏或 HUD 与 3D PMM 坐标轴（`+Mx`/`-My`）及 `N=0` 网格重叠，每个单元严格按 `boxSz` 比例划分三块独立安全区：
       - **Zone A（3D PMM 曲面与主轴）**：`axSpan = 0.68 * spanM`（主轴端点 `±0.612 * boxSz`，`+MX` 标签最右至 `+0.76 * boxSz`，`-My` 最下至 `-0.612 * boxSz`）；
       - **Zone B（独立 2D 截面图框）**：置于右侧 `px = ox + 1.08 * boxSz, py = oy + 0.02 * boxSz`，自带 `±0.21 * boxSz` 图框（`X ∈ [+0.87, +1.29] * boxSz`，与 `+MX` 标签保持 ≥`0.11 * boxSz` 净空）及 `"SEC 2D"` 标题、原生 `Sphere` 纵筋；
       - **Zone C（状态条与 3D HUD 标题区）**：原生 `Box` 状态条与 4 行文字置于 `barY = oy - 0.76 * boxSz` 以下（距 `-My` 轴端点保持 ≥`0.15 * boxSz` 净空），画廊阵列步距 `strideX = 2.40 * boxSz, strideY = 2.35 * boxSz`，保证多截面相邻单元零重叠。
  2. **分元素独立配色 + 关闭上游卡自预览**：几何卡与色彩卡读取同一份 `pmm_nsview_data.txt` 确保 100% 1-to-1 索引对齐；在几何卡 `hostUsings` 引入 `ProjectPenguin.Cards` 并在 `hostCode` 执行 `if (ThisCard() is CardBase cb) cb.PreviewEnabled = false;`，杜绝默认灰模叠加。
  3. **为何不能在 `MCPScriptHostCard` 中直接调用 `NSGraphicManager.NSRender`**：实测 `MCPScriptHostCard` 的 Roslyn 编译器仅默认引用 `ProjectPenguin.dll` / `NSGeo3dm.dll` / `NSDataContainer.dll` / `NSFramework.dll` / `NSFemBuilder.dll` / `PenguinNewCards.dll`（不含 `NSGraphicManager.dll`），且 `commit` 阶段禁止传入 `references` 与反射 `GetType()`，`PreviewCacheProvider.PushToPreviewCache` 为空桩；因此线上 NSMcp 必须走「几何卡 + 色彩卡 → `预览几何`」。若用户在原生 Y-GAMA `CSharpScriptCard` 中手动添加了 `NSGraphicManager.dll` 引用，可使用 `assets/example_2_building/nsview_cards/pmm_nsview_direct_nsrender.cs` 通过 `RenderingManager.RenderMap` 直接在单卡内渲染（注意切勿在 `prop.Color = ...` 之后再调用 `prop.Transparency = ...`，因 `set_Color` 已同步设置透明度）。
- **关键实现契约**：
  1. `ProjectPenguin.Cards` 必须放在 `hostUsings`（不得放入 `usings`，否则触发 `MCP_PRETEST_HOST_API_FORBIDDEN`）。
  2. NSMcp 脚本编译器开启严格可空检查（`CS8600` 作为错误），所有可空局部引用须声明为 `T?`。
  3. 调用 `add_card(Mode="apply")` 添加 `CustomizeRenderingCard`（`CardGuid = e20c620e-d835-4e7f-b3ac-2f546172ec85`）时必须同时携带 `PlanHash` 与 `IdempotencyKey`（UUID）。
  4. 将几何卡与色彩卡连线至 `预览几何` 后，务必原地重新执行色彩卡（`nodeGuid`）以立即将全部 `Color` 列表推送至 `颜色` 端口并触发 1-to-1 重绘。
