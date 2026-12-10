# Civill_AI_Skills

<p align="center">
  <strong>Standardized AI Skills Library for Civil & Structural Engineers</strong><br>
  <em>Turn Claude Code, Cursor, and Antigravity into Senior Structural Engineers</em>
</p>

<p align="center">
  <a href="https://ai.venchy.online/skills/">🌐 Official Online Skills Portal</a> •
  <a href="#quick-start">🚀 Quick Start</a> •
  <a href="#core-capabilities">🛠️ Core Capabilities</a> •
  <a href="#skills-catalog">📦 Skills Catalog</a> •
  <a href="README_zh.md">🇨🇳 中文文档</a>
</p>

---

## 📖 Overview

**Civill_AI_Skills** is a specialized, open-source AI Agent skill repository tailored for civil and structural engineering workflows.

While general-purpose LLMs excel at generic programming, they struggle with civil engineering tasks due to:
1. **Lack of Industrial Software APIs**: Proprietary or legacy COM/ActiveX interfaces (AutoCAD, Rhino 8/7, SAP2000 OAPI, YJK SQLite `.ydb`) and midas Civil NX / Gen NX HTTP APIs are rarely covered in general pretraining data.
2. **Missing Engineering Drafting Rules**: Standard conventions (such as drawing bending moment diagrams strictly on the tension side, preserving DWG layer hierarchies, preventing duplicate translation tags) require explicit domain constraints.
3. **Rigorous Mechanics Accuracy**: Finite element algorithms and stiffness matrix assembly demand exact mathematical formulation and benchmark verification.

`Civill_AI_Skills` bridges this gap. By loading these standardized `SKILL.md` packages into your project's `./skills/` directory, AI Agents like **Claude Code**, **Cursor**, and **Antigravity** instantly gain native engineering capabilities.

> ⚡ **Continuously Expanding Ecosystem**: This repository is actively maintained. Additional skills covering geotechnical engineering, foundation analysis, reinforced concrete detailing, and code-checking automation are continuously being added.

---

## 🛠️ Core Capabilities

### 1. CAD & Drafting Automation
* **`pyautocad`**: Native AutoCAD ActiveX/COM Python automation for batch entity extraction, layer management, and geometric drafting.
* **`autocad-structural-translation`**: Production-grade Chinese-to-English DWG drawing translation engine that preserves layers, alignments, and text formatting while avoiding duplicate translations.
* **`autocad-floor-layout-to-yjk`**: Intelligent CAD architectural/structural floor plan recognition and automatic conversion into structural analytical models.
* **`multi-floor-dwg-to-ydb-model`**: Multi-story drawing batch parsing, column grid alignment, and upper-lower floor model merging.

### 2. 3D Parametric & BIM Visualization
* **`rhinorouter`**: Production-grade skill for Rhinoceros (Rhino 8 / 7 / 6) via Python and RhinoScript COM automation. Features an offline database of 1,245 official APIs across 29 modules, multi-version connection discovery, robust VARIANT data marshaling, and parametric curve/surface modeling.
* **`ifc-threejs-viewer.skill`**: One-click IFC model to interactive Three.js 3D web viewer with public deployment. Automatically parses IFC geometry, extracts floor levels and structural types (columns, beams, slabs, walls), generates GLB models + manifests, and outputs interactive web viewers with floor/type toggles.
* **`processorcard-builder`**: GAMA custom ProcessorCard secondary development and code generation toolkit. Scaffolds C# card classes subclassing `ProjectPenguin.Cards.ProcessorCardBase` following official BasicCards patterns (OneByOne, ListByList), complete with SDK-style csproj templates, port definition rules, and automated `.crd` assembly compilation guidance.

### 3. Structural Database & Analysis Interfaces
* **`yjk-gama-restart`**: Automated background lifecycle and headless orchestration for YJK and GAMA. Drives `yjks.exe` process launch, project loading, and GAMA invocation via `pgw_g` using Win32 messaging, with intelligent modal prompt handling and NSMcp daemon reliability.
* **`yjk-database`**: Direct SQLite underlying read/write access to YJK (`.ydb`) structural databases, component geometry queries, and sectional property extraction.
* **`yjk-displacement-curve`**: Parses YJK `wdisp.out` analysis outputs and generates standalone interactive inter-story drift angle curve HTML reports supporting load-case switching, `1/300` limit reference lines, and single- or multi-model comparison.
* **`sap2000-python`**: SAP2000 OAPI modeling, load case definitions, load combinations, and member internal force extraction.
* **`midas-civil-nx-api`**: First-edition midas Civil NX Open API skill (HTTP REST + JSON). Uses the session Base URL and `MAPI-Key`, covering documents, units, materials, sections, modeling, analysis, and results, kept separate from Gen. Ships an offline-searchable field and endpoint catalog so it works without the original local handbook. Not yet runtime-tested.
* **`midas-gen-nx-api`**: Independent midas Gen NX Open API skill. Default offline search only returns verified connection facts and official NX-series shared field pages; there is no complete Gen-specific field manual. Civil material is opt-in and is never a Gen write contract. Not yet runtime-tested.
* **`abaqus-router`**: Comprehensive automation for SIMULIA Abaqus finite element analysis, covering geometry modeling, nonlinear materials, meshing, contact interactions, load steps, and ODB post-processing with schema validation and complete offline API catalogs for Abaqus 2024–2026.
* **`etabs-router`**: Drives CSI ETABS via COM automation for multistory and high-rise structural modeling, property assignment, load combinations, solver execution, and internal force/drift extraction, bundled with a complete 156-module offline API catalog and 694 VB examples.
* **`sketchup-router`**: Controls Trimble SketchUp in real time via Python bridge for 3D architectural massing, BIM geometry, element modeling, and viewport rendering, featuring 18 silent-failure prevention rules.
* **`staadpro-router`**: Automates Bentley STAAD.Pro for spatial structural modeling, load application, finite element analysis, and internal force extraction across 39 OpenSTAAD functional modules.
* **`tekla-router`**: Programmatic control and model interaction with active Trimble Tekla Structures 2020–2026 instances via pure CLR, supporting structural framing, connection detailing, and automated drawings backed by a complete 36-namespace (10,084 symbols) versioned Open API database.
* **`plants-router`**: Controls 3D industrial structural engineering environments via MCP channels, supporting framing members, foundations, and automated conveyor corridor assembly.
* **`dwg-floor-to-gama-model`**: Converts an open structural floor-plan DWG into a GAMA canvas `NSModel` (columns, beams, slabs) without mutating the YJK project, marks beam segments on the DWG, and audits beam sections against a YJK standard floor.
* **`beam-section-compare`**: Compares beam plan sections (`b x h`) beam-by-beam across drawing vs. YJK standard floor, drawing revisions, or exported analysis models, outputting `PASS/FAIL/CONFLICT/REVIEW/UNMATCHED` reports and DWG markup.
* **`yjk-cstrike-scene`**: Converts an open YJK structural model read via local NSMcp into a sealed GoldSrc (`mapversion 220`) Counter-Strike 1.6 BSP map compiled with VHLT v34 and launches it locally.
* **`structural-plan-layout-workflow`**: End-to-end AutoCAD COM & offline DXF structural floor plan layout workflow (axes, columns, main/cantilever/edge/wall-aligned/slab sub-beams, hole/stair perimeter rules, gravity load authoring) and NSMcp live-YJK / direct `NSModel` generation.
* **`shear-wall-plan-layout-workflow`**: End-to-end AutoCAD COM & offline DXF shear-wall and frame-shear-wall structural plan layout (shear walls, end columns, link/coupling beams, main/cantilever/edge/recursive slab sub-beams, gravity loads) and NSMcp live-YJK / direct `NSModel` build workflow.
* **`structural-plan-pingfa-recognition`**: End-to-end 16G101-1 structural floor plan (`平法施工图`) recognition and checking workflow in AutoCAD (axes, columns, beam double-lines, in-situ > concentrated rebar/section rules, cantilevers, bent continuous beams, slabs, and YDB/calc-DWG comparison).
* **`column-rebar-kmeans-grouping`**: Machine-learning column reinforcement grouping and 16G101-1 section-drafting workflow powered by `scikit-learn` K-Means (`by-section` & `joint` modes, auto-K Silhouette + steel-waste optimization, strict governing envelope safety, DXF/Excel/HTML/JSON outputs, and live NSMcp preview card).
* **`gb50010-pmm-green-pyvista`**: End-to-end GB/T 50010-2010 (2024) 3D P-M-M (`N-Mx-My`) interaction surface calculation, D/C ray-triangle checking, and 3D visualization (DXF/AutoCAD COM/ObjectDBX extraction, NSMcp/SAP2000/ETABS forces, Gmsh OCC + Green's theorem solver, live NSView C# cards, Three.js HTML, and PyVista).

### 4. Finite Element Mechanics & Standardization
* **`matrix-stiffness-2d`**: High-performance 2D Direct Stiffness Method (DSM) plane frame finite element solver kernel with precise joint displacement and force computation.
* **`mechanics-diagram-renderer`**: Canvas and SVG rendering engine enforcing strict civil engineering drafting standards (tension-side bending moments, shear, and axial force diagrams).
* **`structure-benchmark-verifier`**: Classical structural mechanics benchmark regression suite for rigorous calculation validation.
* **`docker-electron-delivery`**: Lightweight containerization and desktop packaging templates for civil engineering solver deployment.

### 5. Multi-Agent Collaboration & Delegation
* **`agent-foreman`**: Multi-agent foreman governance framework (v2.0). Allows any lead agent (Codex, Claude Code, Pi, custom coding agents, or agy) to delegate research, code review, general tasks, and scoped implementation to agy-staff/Gemini workers with isolated Git worktrees, recursive delegation support, and explicit lead verdict gates before merging.

### 6. Video & Multi-modal Engineering Content
* **`video-slice`**: Intelligent topic-based video slicing toolchain. Automatically extracts audio, performs Whisper word-level transcription, prompts LLM for semantic topic splitting, and precisely slices long engineering lectures/recordings into publication-ready short videos with optional filler muting.

---

## 🚀 Quick Start

### Method 1: Use via Local Repository (Recommended)

1. **Clone this repository**:
   ```bash
   git clone https://github.com/parleychou/Civill_AI_Skills.git
   ```

2. **Copy the desired skills into your project**:
   Copy the skill folders you need into your project's `./skills/` directory:
   ```text
   your-engineering-project/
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

3. **Prompt Claude Code / Cursor**:
   Launch your agent in the project folder. The AI automatically detects the `SKILL.md` rules and executes according to civil engineering standards:
   ```bash
   # Example Claude Code command:
   >_ claude "Inspect the DWG file in current directory and translate structural annotations into English"
   ```

### Method 2: Web Portal Download
Visit our official web repository to browse, preview, and download individual skill packages:  
🌐 **[https://ai.venchy.online/skills/](https://ai.venchy.online/skills/)**

---

## 📦 Skills Catalog

| Skill Directory | Target Software / Domain | Description | Key Assets Included |
| :--- | :--- | :--- | :--- |
| **`autocad-structural-translation`** | AutoCAD / Global Projects | Intelligent Chinese-to-English DWG drawing translation | Translation engine, glossary, evals |
| **`pyautocad`** | AutoCAD / Python COM | Batch CAD entity extraction and geometric manipulation | ActiveX wrappers, drafting utilities |
| **`rhinorouter`** | Rhino 8/7 / Grasshopper | Parametric 3D modeling with 1,245 official COM APIs | SQLite API database, connection manager |
| **`ifc-threejs-viewer.skill`** | BIM / WebGL / Three.js | One-click IFC model to interactive Three.js web viewer with floor & type toggles | `ifc_to_web.py`, `viewer.html`, `SKILL.md` |
| **`processorcard-builder`** | GAMA (盈建科参数化) / C# .NET | Custom ProcessorCard secondary development and .crd generation | SDK csproj template, ProcessorCardTemplate.cs, API reference |
| **`yjk-gama-restart`** | YJK / GAMA Lifecycle | Headless Win32 process automation, project opening, and GAMA restart | `yjk-gama.ps1`, `yjk-win.ps1`, `SKILL.md` |
| **`yjk-database`** | YJK (盈建科) | Direct SQLite read/write access to YJK `.ydb` models | Database baseline, validation scripts |
| **`yjk-displacement-curve`** | YJK (盈建科) / Post-Processing | Parses `wdisp.out` to generate interactive inter-story drift angle curve HTML reports (single or multi-model comparison) | `SKILL.md`, `parse_wdisp.py`, `html_template.html`, `example_output.html` |
| **`sap2000-python`** | CSI SAP2000 | OAPI structural modeling, loading, and force extraction | OAPI reference, extraction scripts |
| **`midas-civil-nx-api`** | midas Civil NX | Civil NX Open API (HTTP REST + JSON) for documents, modeling, analysis, and results; offline-searchable field catalog | `SKILL.md`, field catalog, official shared pages, example JSON, offline search/verifier |
| **`midas-gen-nx-api`** | midas Gen NX | Independent Gen NX Open API skill (verified + official shared fields only by default; first edition) | `SKILL.md`, official shared pages, limitations, offline search/verifier |
| **`abaqus-router`** | SIMULIA Abaqus / CAE | Abaqus geometry, meshing, materials, nonlinear contact, step solver, and ODB post-processing automation | `SKILL.md`, 18 specialized references, schema checkers, extractor scripts |
| **`etabs-router`** | CSI ETABS / Structural Analysis | ETABS high-rise & multistory COM structural modeling, load combinations, and internal forces | `SKILL.md`, portal frame script, unit conversion table |
| **`sketchup-router`** | Trimble SketchUp / Architecture | SketchUp Python bridge 3D massing, element modeling, and rendering | `SKILL.md`, 18 failure prevention rules, common examples, interior layout |
| **`staadpro-router`** | Bentley STAAD.Pro / Spatial Frames | STAAD.Pro spatial frame modeling, load application, solver, and OpenSTAAD API | `SKILL.md`, 39 module mappings, code tables, frame example |
| **`tekla-router`** | Trimble Tekla Structures / Steel Detailing | Tekla 2020–2026 structural framing, connection detailing, and automated drawings | `SKILL.md`, install discovery, probe script, component references |
| **`plants-router`** | PlantS / Industrial Structural 3D | MCP-driven industrial structure modeling, isolated foundations, and conveyor trestles | `SKILL.md`, 12-bay conveyor corridor topology generator |
| **`dwg-floor-to-gama-model`** | AutoCAD + YJK GAMA | DWG structural floor plan to GAMA canvas `NSModel`, beam segment marking & section audit | `SKILL.md`, 10 pipeline scripts, 2 C# GAMA cards, 4 rule references |
| **`beam-section-compare`** | AutoCAD + YJK GAMA | Beam-by-beam plan section comparison (`b x h`), alignment residuals & DWG discrepancy markup | `SKILL.md`, 4 comparison/markup scripts, GAMA floor dumper, 2 references |
| **`matrix-stiffness-2d`** | Structural Mechanics / FEA | 2D Direct Stiffness Method finite element solver kernel | Stiffness solver, internal force engine |
| **`mechanics-diagram-renderer`** | Structural Mechanics | Tension-side bending moment diagram renderer | Canvas/SVG renderers, viewport templates |
| **`structure-benchmark-verifier`** | Benchmark Verification | Automated regression test suite against classic problems | 100+ benchmark cases, runner scripts |
| **`autocad-floor-layout-to-yjk`** | AutoCAD + YJK | Floor plan recognition to structural analysis model | Layout parsing rules, mapping schema |
| **`multi-floor-dwg-to-ydb-model`** | Multi-story Buildings | Multi-floor drawing batch parsing and vertical alignment | Alignment pipeline, merge workflow |
| **`structural-plan-layout-workflow`** | AutoCAD + YJK NSMcp | End-to-end structural floor plan layout (axes/columns/beams/slabs/gravity loads) and live-YJK / direct `NSModel` build | `SKILL.md`, `inspect_project.py`, `run_layout.py`, `build_nsmodel.py`, 8 references, engine modules |
| **`shear-wall-plan-layout-workflow`** | AutoCAD + YJK NSMcp | End-to-end shear-wall & frame-shear-wall plan layout (walls/link/main/sub-beams/slabs/loads) and NSMcp build | `SKILL.md`, `inspect_project.py`, `run_shear_layout.py`, `build_nsmodel.py`, 4 references, engine modules |
| **`structural-plan-pingfa-recognition`** | AutoCAD + YJK `.ydb` | 16G101-1 structural floor plan recognition (in-situ > concentrated, cantilevers, bent beams) & YDB/calc-DWG checking | `SKILL.md`, `inspect_draft.py`, `run_pingfa_pipeline.py`, 4 references, engine & test modules |
| **`column-rebar-kmeans-grouping`** | YJK / Y-GAMA / AutoCAD | `scikit-learn` K-Means column rebar grouping with strict envelope safety, 16G101-1 DXF/Excel/HTML outputs & NSMcp card | `SKILL.md`, `run_column_kmeans.py`, `deploy_nsmcp_cluster_card.py`, 3 references, sample assets |
| **`gb50010-pmm-green-pyvista`** | GB 50010 / CAD / NSMcp / CSI | 3D P-M-M (`N-Mx-My`) interaction surfaces via Gmsh + Green's theorem, D/C ray check, NSView C# / Three.js / PyVista | `SKILL.md`, `run_pmm_pipeline.py`, `run_batch_cad_nsmcp_pmm.py`, 3 references, building assets |
| **`docker-electron-delivery`** | Private Deployment | Solver containerization and cross-platform desktop UI | Dockerfile, Electron main templates |

---

## 🌟 Roadmap & Continuous Expansion

- [x] AutoCAD drafting automation and DWG structural drawing translation
- [x] Rhino 8/7 parametric COM API router with offline knowledge base
- [x] YJK (`.ydb`) and SAP2000 structural database integration
- [x] midas Civil NX and Gen NX Open API skill packs (offline-searchable first edition)
- [x] 2D Direct Stiffness Method solver and tension-side diagram rendering
- [ ] 3D space frame & truss Direct Stiffness Method solver
- [ ] Foundation & soil-structure interaction analysis skills
- [ ] Reinforced concrete & structural steel automated connection detailing
- [ ] Code compliance checking (GB 50010, GB 50011, ACI 318, Eurocode)

---

## 📄 License

This project is licensed under the [MIT License](LICENSE) — free and open-source for personal and commercial engineering applications.
