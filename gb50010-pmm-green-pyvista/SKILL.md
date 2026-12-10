---
name: gb50010-pmm-green-pyvista
description: >
  End-to-end GB/T 50010-2010 (2024) 3D P-M-M (N-Mx-My) interaction surface generation,
  verification, and 3D visualization skill for arbitrary reinforced concrete cross-sections
  (正截面承载力 / 双向压弯 / 异形柱与剪力墙 3D PMM 相关曲面计算、D/C 超限比验算与三维可视化).
  Proactively extracts concrete contours, openings, and longitudinal reinforcement from CAD
  (DXF files, live AutoCAD COM, or CAD MCP), pulls member internal forces from y-gama-mcp / NSMcp,
  SAP2000 OAPI, ETABS OAPI, or YJK/CSV/JSON exports, computes exact analytical 3D PMM
  surfaces via Gmsh OCC meshing + Green's theorem integration (C15-C80 including non-integer n,
  HPB300-HRB500E), checks D/C ratios via 3D ray-triangle intersection, and renders interactive 3D
  models via live NSMcp NSView C# script cards (Preferred, smooth NURBS Breps + vertical meridians
  + force spheres), HTML + Three.js (single or unified multi-section dashboard), and PyVista.
---

# GB/T 50010 任意截面 3D P-M-M 承载力计算与可视化技能（v3）

本技能实现从**工程数据源主动采集 $\to$ 几何离散与解析积分 $\to$ 3D 射线验算 $\to$ 单截面/多截面双引擎交互渲染**的全自动化闭环：

1. **主动从 CAD 获取构件截面与配筋**：支持 DXF 图纸解析（`ezdxf` 优先 + 纯 Python 回退）、Windows 实时 AutoCAD COM ActiveX，以及**无头 ObjectDBX 内存批量柱大样表提取（`extract_column_detail_table_from_dbx`）**——可零弹窗直接读取已被提权 AutoCAD 打开/加锁的 `.dwg` 并带 PID 安全清理；自动识别外轮廓（含不规则梯形/异形柱）、内孔洞、纵筋圆点及天正/探索者/YJK 常见 **2 顶点闭合 `DONUT` 纵筋多段线**，识别标注文本（`C15`–`C80`、`19C25`、`%%130`/`%%132`/`%%133`/`%%160`、`HRB400E`/`HRB500E`）。
2. **多源结构软件内力主动获取**：
   - **实时 `NSMcp`（Y-GAMA / YJK v5，优先）**：内置生产级 `NSMcpLiveClient`（自动读取 `%LOCALAPPDATA%\NSMcp\session.endpoint.json` 与 Token 内容、遵守 `host-lifecycle` / `yjk-native-open` 互斥身份契约、透明加载 `LargeResult.Path` 缓存 JSON），直接拉取 `混凝土柱配筋`、`柱轴压比` 与 `柱基本荷载组合`（自动 `N = -fz` 符号转换、上下端展开及地震组合 $\gamma_{RE}=0.80$ 标注），并通过 `match_cad_columns_to_nsmcp()` 将 CAD 柱编号与各层 `FemId` 几何对齐。
   - **SAP2000 / ETABS 实时 OAPI**：通过 `comtypes`（支持 `GetActiveObject` + CSI Helper 双重挂载）直连运行中的 CSI 软件提取柱（Frame）与剪力墙肢（Pier）组合内力，自动完成拉压符号转换（$N = -P$）与主轴映射（$M_3 \to M_x,\; M_2 \to M_y$）。
   - **文件导出兜底**：兼容 YJK、ETABS、SAP2000 及通用 CSV/JSON 内力表，自动识别 `N`/`kN`/`MN` 与 `N·mm`/`kN·mm`/`kN·m` 单位换算。
3. **Gmsh + 格林公式高精度 3D PMM 求解**：Gmsh OCC 划分任意带曲边/多开洞截面（无 Gmsh 时自动回退纯 NumPy 精确有向边界解析）$\to$ 半边抵消提取严格有向边界 $\to$ 格林公式解析积分（兼容 C55–C80 非整数 $n$ + 近水平边 4 点 Gauss-Legendre 防相消）$\to$ 三枢纽点（A-B-C）连续扫掠 + 嵌套 Brent 有界反演 + Möller–Trumbore 3D 射线 D/C 比验算（支持 GB 50011 地震组合 $\gamma_{RE}=0.80$ 与非地震 $1.00$ 分工况精确校核）。
4. **三引擎 + 多截面综合 3D 模型渲染**：
   - **NSMcp NSView 原生 C# 脚本卡片渲染（`nsview_renderer.py`，`--renderer nsview` / `--render-nsview`）**：直接在 Y-GAMA / YJK 画布生成并连线四卡交互图——`sectionIndex` 滑块（`-1` 展示全部截面 3D 画廊矩阵，`0..N-1` 单截面精查）$\to$ 配对的 **几何 C# 脚本卡（`DataContainer<Mesh>`）** 与 **色彩 C# 脚本卡（1-to-1 `DataContainer<Color>`）** $\to$ 原生 **`预览几何`（`CustomizeRenderingCard`）**，在 NSView 中以 8 层半透明 coolwarm 彩色曲面 + 等轴力环 + $\alpha$ 切片管 + 红/绿内力球 + 控制射线 + 2D 截面纵筋底座 + 3D 矢量 HUD 标注实时渲染，同时兼容 `plugin-gama`（YJK 内嵌）与独立 GAMA。
   - **多截面综合交互报告（`multi_section_html_renderer.py`）**：单文件 `.html` 汇总整栋楼所有柱大样，提供 **全部截面总览画廊（Gallery）**（离线 2D 截面 SVG + `N-Mx` 迷你包络 + NSMcp 需配/轴压比/校审提示 + 汇总表）与 **3D 交互精查视图**（一键切换全部截面、Three.js 3D 包络面、$\gamma_{RE}=0.80/1.00$ 实时切换、离线 2D `N-Mx`/`N-My`/`Mx-My` 切片画布及实时 NSMcp 柱结果明细）。
   - **单截面 HTML + Three.js（`threejs_renderer.py`）** 与 **PyVista 离线专业渲染（`pyvista_renderer.py`）**：支持独立构件交互网页、高清 PNG 截图、`.vtp` 网格及 Trame HTML。

---

## 目录结构

| 文件 | 功能说明 |
| :--- | :--- |
| `scripts/cad_extractor.py` | CAD 截面与配筋主动提取器（DXF 解析 + AutoCAD COM + 无头 ObjectDBX 批量柱表提取 + `DONUT` 纵筋与 `%%160` 标注解析） |
| `scripts/forces_extractor.py` | 构件内力多源提取器（实时 `NSMcpLiveClient` + CAD-NSMcp 坐标映射、`y-gama-mcp`、SAP2000/ETABS OAPI、YJK/CSV/JSON） |
| `scripts/forces_io.py` | 兼容 v1 接口的轻量导入别名层 |
| `scripts/materials.py` | GB/T 50010-2010（2024）混凝土 C15–C80 与纵筋 HPB300–HRB500 本构 |
| `scripts/section_gmsh.py` | Gmsh OCC 任意带洞截面网格划分与半边抵消有向边界提取（含纯几何解析回退） |
| `scripts/pmm_green_solver.py` | 格林公式解析积分求解器、任意 $\alpha$ 切片反演与 3D 射线 D/C 验算器 |
| `scripts/threejs_renderer.py` | 单截面独立 HTML + Three.js 交互式 3D PMM 渲染器（含 2D 截面配筋画布） |
| `scripts/multi_section_html_renderer.py` | **多截面综合交互式 HTML 报告生成器（全部截面画廊 + 3D PMM 精查 + 离线 2D 切片 + NSMcp 柱结果表）** |
| `scripts/nsview_renderer.py` | **NSMcp NSView 原生 3D 渲染器（生成并自动部署/连线 C# 几何卡 + 色彩卡 + `sectionIndex` 滑块 + `预览几何`）** |
| `scripts/pyvista_renderer.py` | PyVista 3D 交互/离屏渲染器（支持 PNG/HTML/VTP 导出） |
| `scripts/run_pmm_pipeline.py` | 单截面端到端命令行入口，一键串联 CAD/内力提取/求解/双引擎渲染 |
| `scripts/run_batch_cad_nsmcp_pmm.py` | **整楼多截面批量命令行入口（AutoCAD ObjectDBX 柱详图 DWG + 实时 NSMcp $\to$ 全套 PMM 大样 + 综合 HTML 报告）** |
| `references/gb50010_constitutive.md` | 规范本构、三枢纽点参数化与 $\gamma_{RE}$ / 轴压平顶截断说明 |
| `references/green_theorem_derivation.md` | 格林公式解析积分推导与 3D 射线求交原理 |
| `references/cad_and_model_integration.md` | CAD 图层与 ObjectDBX 规则、实时 `NSMcp` 协议与 SAP2000/ETABS 坐标轴映射 |
| `assets/` | 示例 DXF/JSON/CSV 及 `assets/example_2_building/`（2#楼 11 截面 × 236 柱 × 27,848 实时 NSMcp 工况真实工程范例） |

---

## Agent 主动执行协议（Workflow）

当用户要求对某构件进行 3D PMM 承载力分析或渲染时，按以下顺序**主动采集数据并执行**：

### 第一步：主动从 CAD 获取构件截面与配筋
1. **检查工作区或用户提供的 CAD 来源**：
   - 若存在 `.dxf` 文件，直接运行 `extract_from_dxf()`（或传入 `--cad-dxf`）。
   - 若处于 Windows 本地且用户已打开 AutoCAD，调用 `extract_from_autocad_com(selection_only=True)`（或 `--cad-autocad`）从当前选择集/模型空间读取闭合多段线、孔洞圆与纵筋圆/块及配筋文字标注。
   - 若已提供 `.dwg` 文件且 AutoCAD 处于提权状态、已打开加锁或包含多个柱截面详图，优先使用 `extract_column_detail_table_from_dbx()`（无头 ObjectDBX 内存读取，零弹窗且自动清理临时进程），或使用 `scripts/run_batch_cad_nsmcp_pmm.py` 一键批量处理整张柱详图。
2. **核验提取结果**：确认外轮廓面积、孔洞数量、纵筋根数、直径与混凝土/钢筋等级，将标准化截面写入 `extracted_section.json` 留档。

### 第二步：主动从结构分析软件获取构件内力
按以下优先级选择内力来源（内部统一转换为 **受压为正 $N > 0$，单位 kN、kN·m**）：
1. **`y-gama-mcp`**：
   - 若当前 Agent 会话已连接 `y-gama-mcp` MCP 工具，直接调用其构件内力查询工具（传入构件号/楼层/组合类型），将返回结果保存为 JSON 并以 `--ygama-mcp-json` 传入；
   - 或在命令行指定 `--ygama-mcp-url http://127.0.0.1:8000/mcp --member-id KZ-12` 由脚本主动发起 MCP JSON-RPC 请求。
2. **SAP2000 / ETABS 实时 OAPI**：
   - 传入 `--sap2000-member <FrameName>` 或 `--etabs-member <UniqueName> --etabs-type frame|pier`，脚本自动连接运行中的 CSI 实例提取全组合内力并反转轴力符号。
3. **导出文件回退**：
   - 使用 `--forces <path> --force-preset generic|yjk|etabs|sap2000|ygama_mcp`。

### 第三步：选择渲染方式（**默认推荐 NSMcp NSView，尊重用户选择**）并求解输出

> [!IMPORTANT]
> **向用户提供渲染方式选择（NSView 优先）**：
> 在生成可视化结果前，若用户未显式指定渲染引擎，应让用户决定以下方式之一（使用 `ask_question` 或直接确认，并将 **NSMcp NSView** 列为首推选项）：
> 1. **NSMcp NSView 实时渲染（推荐 / Preferred）**：当本机运行着 Y-GAMA / YJK NSMcp 时优先采用，直接在画布生成并连线四卡交互图（整数 `sectionIndex` 输入/滑块：`0`=渲染全部截面画廊、`1..N`=仅渲染指定第 $k$ 个截面 + 卡片内置模块化渲染函数直接输出原生 `NurbsSurface` 半透明曲面 `A=85` + 8 条 45° 纵向经线 + 等轴力环 + $\alpha$ 切片 + 绿/红原生 `Point3d`+`Sphere` 内力点/球 + 控制射线 + 独立无冲突 2D 截面纵筋图框 + 3D HUD，绝不包裹 `Brep` 以免被 `CustomizeRenderingCard` 忽略、无三角网格线、自动隐藏上游脚本卡灰模），与 HTML 曲面结果完全一致。
> 2. **HTML + Three.js 交互网页**：生成独立单截面或多截面综合 `.html` 报告（支持浏览器离线查看 2D 截面/切片与 NSMcp 结果表，便于分享与归档）。
> 3. **两者同时输出（`nsview` + `html`）** 或 **PyVista 本地离线 VTK/PNG**。
>
> 若当前无运行中的 NSMcp 服务，自动降级为 HTML（或追加 `--nsview-offline` 导出 `.cs` 脚本供后续载入）。

```bash
pip install -r requirements.txt

# 1) 整楼多截面批量全流程（默认 --renderer nsview 推荐；可改为 html 或 both）
python scripts/run_batch_cad_nsmcp_pmm.py \
  --dwg "F:/.../S-2-32-01 2#楼 柱定位图（一） -0.050~4.750.dwg" \
  --detail-scale 3.0 \
  --plan-block 2-KZ \
  --renderer nsview \
  --output-dir output_pmm_2#

# 2) 单截面推送至 NSMcp NSView（推荐；可改 --renderer html / nsview+html / pyvista / all）
python scripts/run_pmm_pipeline.py \
  --section assets/example_2_building/sample_trapezoid_2KZ3_section.json \
  --slice-angle 0 --slice-angle 45 --slice-angle 90 \
  --renderer nsview \
  --output-dir output_pmm_2kz3

# 3) 单截面 HTML + PyVista 离线示例
python scripts/run_pmm_pipeline.py \
  --cad-dxf assets/sample_section_l_hole.dxf \
  --ygama-mcp-json assets/sample_ygama_mcp_forces.json \
  --slice-angle 30 --slice-angle 120 \
  --dc-mode radial_3d \
  --renderer both \
  --output-dir output_pmm \
  --threejs-html output_pmm/pmm_threejs.html \
  --pyvista-screenshot output_pmm/pmm_pyvista.png \
  --off-screen

# 真实工程范例与 NSView C# 卡片源码参考：见 assets/example_2_building/README.md
```

- **推荐首选（实时 NSView 交互渲染）**：`--renderer nsview`（仅生成 `.cs` 源码不推送可加 `--nsview-offline`；默认放置原点 `--nsview-origin 75000,0,0`）。
- **网页分享与报告归档（HTML + Three.js）**：`--renderer html`（或 `--renderer threejs` / `--renderer nsview+html` / 批量模式 `--renderer both`）。
- **本地离线 VTK/高清 PNG 截图**：`--renderer pyvista`（支持 `--pyvista-screenshot`、`--export-vtp`、`--pyvista-html`）。
- 常用工程开关覆盖：`--gamma-re 0.75`（抗震调整系数）、`--axial-cap-factor 0.80`（轴压平顶截断）、`--use-plastic-centroid`（塑性形心参考点）、`--prefer-annotation-diameter`（当 CAD 钢筋圆为示意半径时优先采用文字标注直径）。

---

## 参考文档指引

- 规范条文、$\gamma_{RE}$ 与轴压平顶截断：见 `references/gb50010_constitutive.md`。
- 格林公式推导、近水平边高斯回退与 Möller–Trumbore 射线求交：见 `references/green_theorem_derivation.md`。
- CAD 图层约定、`y-gama-mcp` JSON Schema 及 SAP2000/ETABS 局部坐标映射：见 `references/cad_and_model_integration.md`。
