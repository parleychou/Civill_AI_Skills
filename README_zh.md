# Civill_AI_Skills (中文说明)

<p align="center">
  <strong>面向土木与结构工程师的标准化 AI Skills 技能库</strong><br>
  <em>让 Claude Code、Cursor、Antigravity 成为精通工程规则的资深结构工程师</em>
</p>

<p align="center">
  <a href="https://ai.venchy.online/skills/">🌐 官方在线技能库入口</a> •
  <a href="#快速上手">🚀 快速上手</a> •
  <a href="#核心功能模块">🛠️ 核心功能</a> •
  <a href="#技能包清单">📦 技能清单</a> •
  <a href="README.md">🇺🇸 English Version</a>
</p>

---

## 📖 项目简介

`Civill_AI_Skills` 是专为土木工程、结构设计从业者打造的工程级 AI Agent 技能扩展库。

通用大模型虽然擅长编写通用代码，但在土木与结构工程场景中常常面临三大痛点：
1. **工业软件专属 API 盲区**：工业级软件（AutoCAD、Rhino、盈建科 YJK、SAP2000、midas Civil NX / Gen NX）的底层 COM、ActiveX、SQLite 或 HTTP API 接口在通用预训练语料中极少覆盖。
2. **缺乏严苛行业规范**：土木工程具有特殊的出图标准（例如弯矩图强制画在受拉侧、图纸图层排版不可打乱、汉译英不可重复翻译等），缺乏规范约束时 AI 极易生成废图。
3. **力学计算严谨度不足**：有限元刚度装配与位移解算要求极高精度，需要严格的基准算例回归验证。

`Civill_AI_Skills` 解决了这一难题。只需将本仓库中标准化的 `SKILL.md` 规则库放入项目 `./skills/` 目录，**Claude Code**、**Cursor** 及 **Antigravity** 即可秒级装载工程实战能力。

> ⚡ **持续扩充更新**：本仓库长期维护，后续将陆续上线地基基础、结构抗震验算、构件自动配筋及各类工业软件专属能力包，永久免费开源！

---

## 🛠️ 核心功能模块

### 1. CAD & 施工图自动化
* **`pyautocad`**: 基于 AutoCAD ActiveX/COM 的 Python 批处理驱动，支持图元提取、图层控制与几何绘制。
* **`autocad-structural-translation`**: 生产级 DWG 施工图纸智能汉译英引擎，精准保持原图层、对齐与文字排版，自动过滤已有翻译防重译。
* **`autocad-floor-layout-to-yjk`**: 建筑/结构 CAD 平面图智能识别并转换为 YJK 结构计算模型。
* **`multi-floor-dwg-to-ydb-model`**: 多层施工图批量解析与上下层柱网轴网对齐合并。

### 2. 三维参数化与 BIM 轻量化浏览
* **`rhinorouter`**: 面向 Rhino 8/7/6 的工业级 Python COM 自动化技能包，内置 29 个模块、1245 个官方 API 离线知识库，支持跨版本探测、VARIANT 数据类型转换与空间参数化曲面造型。
* **`ifc-threejs-viewer.skill`**: IFC 一键转 Web 查看器（含公网部署）。输入单个 .ifc 模型，一键提取几何与楼层构件（柱/梁/板/墙），自动导出轻量化 GLB 与动态 Manifest，生成基于 Three.js 的 3D 浏览器，支持按层/构件类型动态开关与公网免装专业软件分享。
* **`processorcard-builder`**: 盈建科 GAMA 数据处理卡片二次开发与智能代码生成。仿照官方 BasicCards 规范，生成继承自 `ProjectPenguin.Cards.ProcessorCardBase` 的数据处理卡片（支持 OneByOne / ListByList 模式），内置 SDK 风格 csproj 模板、端口声明与防错规范，编译生成 GAMA 可直接加载的 `.crd` 扩展插件。

### 3. 结构数据库与模型接口
* **`yjk-gama-restart`**: 盈建科 YJK 与 GAMA 自动化无焦点启闭与运维管理。基于 Win32 消息驱动 `yjks.exe` 进程启动、指定模型打开、通过 `pgw_g` 命令唤起 Y-GAMA，支持弹窗自动化响应识别与 NSMcp 宿主生命周期保活运维。
* **`yjk-database`**: 盈建科 YJK (`.ydb`) SQLite 底层构件批量读写、几何截面查询与模型修改。
* **`yjk-displacement-curve`**: 解析 YJK `wdisp.out` 结构分析结果，生成可离线直接打开的层间位移角曲线交互网页，支持工况切换、`1/300` 规范限值参考线与单/多模型对比。
* **`sap2000-python`**: SAP2000 OAPI 建模、工况组合、荷载定义与构件内力结果自动化提取。
* **`midas-civil-nx-api`**: midas Civil NX Open API（HTTP REST + JSON）技能包。从产品会话读取 Base URL 与 `MAPI-Key`，覆盖文档、单位、材料、截面、建模、分析与结果查询，并与 Gen 完全分开。包内含可离线检索的接口与字段目录，不依赖本机原始手册。初版，未经实机联调。
* **`midas-gen-nx-api`**: midas Gen NX Open API 独立技能包。默认离线检索只返回已证实的连接方法与官方 NX 共享字段；没有完整 Gen 专用字段手册。Civil 对照需显式开启且不得当作 Gen 可执行契约。初版，未经实机联调。
* **`abaqus-router`**: 提供对 Abaqus/SIMULIA 有限元分析全流程的自动化控制能力，涵盖几何建模、非线性材料、网格剖分、接触设定、分析步工况与求解计算及 ODB 后处理，内置强类型 Schema 契约校验及完整 Abaqus 2024–2026 离线 API 知识库。
* **`etabs-router`**: 基于 COM 自动化接口驱动 ETABS 开展高层与多层建筑结构有限元建模、构件属性分配、荷载组合配置、求解计算及内力位移提取，内置安全进程挂载、156 个模块完整离线 API 库与 694 条 VB 示例。
* **`sketchup-router`**: 通过 Python 桥接实时驱动 SketchUp 执行三维建筑方案推敲、体块推演、构件建模与效果出图，内置 18 项静默失败防护规则与单步 Undo 事务隔离。
* **`staadpro-router`**: 自动化控制 STAAD.Pro 进行空间结构建模、荷载施加、有限元计算与响应结果提取，覆盖 39 个 OpenSTAAD 功能模块与完整单位代码映射。
* **`tekla-router`**: 实现对活动状态下 Tekla Structures 2020–2026 实例的编程控制与模型交互，支持梁柱板构件建模、节点细部连接及工程出图，内置覆盖 36 个命名空间、10,084 个符号的多版本离线 Open API 数据库。
* **`plants-router`**: 基于 MCP 通信通道操控工业建筑及工厂结构三维设计环境，支持梁柱斜撑建模、独立基础及工业通廊栈桥自动化装配，内置多跨通廊拓扑自检生成器。
* **`dwg-floor-to-gama-model`**: 从 AutoCAD 结构平面图（DWG）翻模并在 GAMA 画布生成 `NSModel`（柱/梁/板，不改写 YJK 工程），回写梁段编号至图纸并支持与 YJK 标准层梁截面逐根校审。
* **`beam-section-compare`**: 逐根比对结构平面图与 YJK 标准层、两版施工图或计算模型导出的梁截面尺寸（`b x h`），按柱心对位与覆盖率匹配，输出 `PASS/FAIL/CONFLICT/REVIEW/UNMATCHED` 清单并支持差异回写 DWG。
* **`yjk-cstrike-scene`**: 通过本地 NSMcp 读取已打开的 YJK 结构模型并恢复楼板区域，生成符合 `mapversion 220` 拓扑规范的 GoldSrc 实体，调用 VHLT v34 编译为可执行 CS 1.6 BSP 地图并启动运行。
* **`structural-plan-layout-workflow`**: 端到端 AutoCAD COM 与离线 DXF 框架结构平面布置（轴网、柱、主/悬挑/封边/墙下及板次梁、洞口楼梯封边与重力荷载建模）及 NSMcp 实时 YJK / `NSModel` 生成工作流。
* **`shear-wall-plan-layout-workflow`**: 端到端 AutoCAD COM 与离线 DXF 剪力墙及框剪结构平面布置（剪力墙、端柱、连梁、主/悬挑/封边/递归板次梁、重力荷载）及 NSMcp 实时 YJK / `NSModel` 建模工作流。
* **`structural-plan-pingfa-recognition`**: AutoCAD 16G101-1 结构平面平法施工图端到端识别与校审工作流（轴网、柱、双线梁、原位优先、悬挑/折线连续梁、楼板及 YDB/计算书 DWG 校核）。
* **`column-rebar-kmeans-grouping`**: 基于 `scikit-learn` K-Means 的柱配筋归并与 16G101-1 截面大样出图技能（支持按截面分组与联合聚类、轮廓系数+钢材浪费率自动选 K、严格包络安全校核、DXF/Excel/HTML/JSON 输出与实时 NSMcp 预览卡）。
* **`gb50010-pmm-green-pyvista`**: GB/T 50010-2010（2024）任意截面 3D P-M-M（`N-Mx-My`）相关曲面计算、三维射线 D/C 验算与多引擎可视化技能（DXF/AutoCAD COM/ObjectDBX 提取、NSMcp/SAP2000/ETABS 内力、Gmsh OCC + 格林公式积分、NSView C# 卡片、Three.js HTML 与 PyVista）。

### 4. 有限元力学求解与出图
* **`matrix-stiffness-2d`**: 2D 平面直接刚度法有限元计算内核，节点受力与位移精确求解。
* **`mechanics-diagram-renderer`**: 受拉侧内力图规范渲染引擎，严格遵循土木结构出图标准（弯矩画在受拉侧）。
* **`structure-benchmark-verifier`**: 经典结构力学题库回归验证与基准解自动化比对套件。
* **`docker-electron-delivery`**: 求解器极简容器私有化部署与跨平台客户端交付模板。

### 5. 多智能体协同与工头分流系统
* **`agent-foreman`**: 多智能体工头协同与分流治理系统（v2.0，原 cheap-agent 升级版）。支持任何主导 Agent（Codex、Claude Code、Pi、通用 Coding Agent 或 Antigravity）将调研、代码审查、通用任务及封闭实现委托给基于 Gemini 的工作者，支持递归分发、Git Worktree 隔离运行、人工/主导者 Verdict 审核卡口与受控合并交付。

### 6. 视频与多模态工程内容
* **`video-slice`**: 长视频智能话题切片工具链。包含音频提取、Whisper 语音转录（词级时间戳）、大模型话题切分、ffmpeg 精确切片与语气词/口癖自动静音，将工程直播回放与长视频自动化切片为短视频。

---

## 🚀 快速上手

### 方式 1：本地仓库克隆使用（推荐）
1. **克隆本仓库**：
   ```bash
   git clone https://github.com/parleychou/Civill_AI_Skills.git
   ```
2. **复制到项目中的 `./skills/` 目录**：
   ```text
   your-project/
   ├── skills/
   │   ├── pyautocad/
   │   │   └── SKILL.md
   │   ├── autocad-structural-translation/
   │   │   └── SKILL.md
   │   ├── rhinorouter/
   │   │   └── SKILL.md
   │   ├── yjk-database/
   │   │   └── SKILL.md
   │   └── matrix-stiffness-2d/
   │       └── SKILL.md
   └── main.py
   ```
3. **在 Claude Code / Cursor 中直接提问**：
   ```bash
   >_ claude "读取当前目录下的 DWG 施工图，并将文字和标注汉译英"
   ```

### 方式 2：官方网页直接下载
访问官方在线技能库直接下载各个技能包：  
🌐 **[https://ai.venchy.online/skills/](https://ai.venchy.online/skills/)**

---

## 📦 技能包清单

| 技能目录 | 适用软件 / 领域 | 说明 | 包含文件 |
| :--- | :--- | :--- | :--- |
| **`autocad-structural-translation`** | AutoCAD / 海外工程 | DWG 施工图纸智能汉译英 | 翻译引擎、词汇库、测试集 |
| **`pyautocad`** | AutoCAD | AutoCAD Python 图元批量提取与绘制 | ActiveX 封装、出图脚本 |
| **`rhinorouter`** | Rhino / Grasshopper | Rhino 8/7 参数化建模与 1245 个官方 API | SQLite API 库、连接器、算例 |
| **`ifc-threejs-viewer.skill`** | BIM / WebGL / Three.js | IFC 一键转 Three.js 网页查看器（含分层/构件开关与公网发布） | `ifc_to_web.py`、`viewer.html`、`SKILL.md` |
| **`processorcard-builder`** | 盈建科 GAMA / C# .NET | GAMA ProcessorCard 数据处理卡片二次开发 | SDK csproj 模板、卡片骨架代码、API 说明与示例集 |
| **`yjk-gama-restart`** | 盈建科 YJK / GAMA | YJK 与 GAMA 无焦点启闭、模型打开与运维自动化 | `yjk-gama.ps1`、`yjk-win.ps1`、`SKILL.md` |
| **`yjk-database`** | 盈建科 YJK | YJK 结构数据库 SQLite 底层构件读写 | YDB 读取脚本、基准数据库 |
| **`yjk-displacement-curve`** | 盈建科 YJK / 结果后处理 | 解析 `wdisp.out` 生成层间位移角曲线交互网页（支持工况切换与单/多模型对比） | `SKILL.md`、`parse_wdisp.py`、`html_template.html`、`example_output.html` |
| **`sap2000-python`** | SAP2000 | SAP2000 OAPI 建模与内力提取 | OAPI 文档、内力提取脚本 |
| **`midas-civil-nx-api`** | midas Civil NX | Civil NX Open API（HTTP REST + JSON）文档、建模、分析与结果查询；包内可离线检索字段 | `SKILL.md`、字段目录、官方共享页、示例 JSON、离线检索与校验脚本 |
| **`midas-gen-nx-api`** | midas Gen NX | Gen NX Open API 独立技能包（默认仅已证实连接资料与官方共享字段，初版） | `SKILL.md`、官方共享页、限制说明、离线检索与校验脚本 |
| **`abaqus-router`** | SIMULIA Abaqus / CAE | Abaqus 有限元几何、网格、材料、非线性接触、分析步与 ODB 后处理自动化 | `SKILL.md`、18篇专篇分册、Schema 校验与提取脚本 |
| **`etabs-router`** | CSI ETABS / 结构分析 | ETABS 高层与多层结构 COM 建模、荷载组合与内力位移提取 | `SKILL.md`、门式刚架脚本、单位表 |
| **`sketchup-router`** | Trimble SketchUp / 建筑方案 | SketchUp Python 桥接三维体块推演、构件建模与出图 | `SKILL.md`、18条防护规则、公共算例库、室内布局 |
| **`staadpro-router`** | Bentley STAAD.Pro / 空间结构 | STAAD.Pro 空间结构建模、荷载施加、求解与 OpenSTAAD 接口 | `SKILL.md`、39个功能模块映射、常数表、刚架算例 |
| **`tekla-router`** | Trimble Tekla Structures / 钢结构 | Tekla 2020–2026 构件建模、节点细部深化与工程出图 | `SKILL.md`、安装探测、探针脚本、通用构件与连接专篇 |
| **`plants-router`** | PlantS / 工业建筑三维 | MCP 驱动工业建筑空间构架、独立基础与通廊栈桥建模 | `SKILL.md`、12跨工业通廊拓扑自检生成器 |
| **`dwg-floor-to-gama-model`** | AutoCAD + YJK GAMA | DWG 结构平面图翻模至 GAMA 画布 `NSModel`、梁段标注与截面校审 | `SKILL.md`、10个流水线脚本、2个 C# GAMA 卡片、4篇规约手册 |
| **`beam-section-compare`** | AutoCAD + YJK GAMA | 逐根梁截面比对（`b x h`）、柱心对位残差分析与差异回写 DWG | `SKILL.md`、4个比对/标注脚本、GAMA 楼层导出卡片、2篇规则手册 |
| **`matrix-stiffness-2d`** | 结构力学 / 有限元 | 2D 直接刚度法平面有限元求解内核 | 刚度矩阵装配、求解器代码 |
| **`mechanics-diagram-renderer`** | 结构力学 | 受拉侧内力图出图规范渲染 | Canvas/SVG 渲染器、视口模板 |
| **`structure-benchmark-verifier`** | 结构力学基准 | 经典力学题库基准回归验证 | 经典算例库、回归测试脚本 |
| **`autocad-floor-layout-to-yjk`** | AutoCAD + YJK | CAD 平面布置转 YJK 结构模型 | 构件识别、模型映射规则 |
| **`multi-floor-dwg-to-ydb-model`** | AutoCAD + YJK | 多层图纸批量解析对齐合并 | 上下层对齐工作流与规范 |
| **`structural-plan-layout-workflow`** | AutoCAD + YJK NSMcp | 端到端结构平面布置（轴网/柱/主次梁/板/重力荷载）与实时 YJK / `NSModel` 建模 | `SKILL.md`、`inspect_project.py`、`run_layout.py`、`build_nsmodel.py`、8 篇手册与引擎模块 |
| **`shear-wall-plan-layout-workflow`** | AutoCAD + YJK NSMcp | 端到端剪力墙与框剪结构平面布置（墙/连梁/主次梁/板/荷载）与 NSMcp 建模 | `SKILL.md`、`inspect_project.py`、`run_shear_layout.py`、`build_nsmodel.py`、4 篇手册与引擎模块 |
| **`structural-plan-pingfa-recognition`** | AutoCAD + YJK `.ydb` | 16G101-1 结构平法施工图识别（原位优先、悬挑/折线梁）与 YDB/计算书校审 | `SKILL.md`、`inspect_draft.py`、`run_pingfa_pipeline.py`、4 篇手册与引擎/测试模块 |
| **`column-rebar-kmeans-grouping`** | YJK / Y-GAMA / AutoCAD | `scikit-learn` K-Means 柱配筋归并、严格包络安全校核、DXF/Excel/HTML 出图与 NSMcp 交互卡 | `SKILL.md`、`run_column_kmeans.py`、`deploy_nsmcp_cluster_card.py`、3 篇手册与工程示例 |
| **`gb50010-pmm-green-pyvista`** | GB 50010 / CAD / NSMcp / CSI | Gmsh + 格林公式 3D P-M-M 相关曲面求解、D/C 射线验算与 NSView C# / Three.js / PyVista 渲染 | `SKILL.md`、`run_pmm_pipeline.py`、`run_batch_cad_nsmcp_pmm.py`、3 篇手册与工程示例 |
| **`docker-electron-delivery`** | 交付部署 | 求解器容器与客户端交付 | Dockerfile 与 Electron 模板 |

---

## 🌟 持续扩充路线 (Roadmap)

- [x] AutoCAD 基础自动化与 DWG 施工图智能汉译英
- [x] Rhino 8/7 参数化 COM API 路由与三维几何交互
- [x] 盈建科 YJK 与 SAP2000 结构数据库接口对接
- [x] midas Civil NX 与 Gen NX Open API 独立技能包（可离线检索初版）
- [x] 2D 平面直接刚度法求解内核与受拉侧出图规范
- [ ] 空间桁架与 3D 空间结构直接刚度法求解器
- [ ] 地基基础与桩土相互作用分析模块
- [ ] 现浇混凝土与钢结构节点深化与构件自动配筋技能

---

## 📄 开源许可 (License)

本项目采用 [MIT License](LICENSE)，永久开源免费。
