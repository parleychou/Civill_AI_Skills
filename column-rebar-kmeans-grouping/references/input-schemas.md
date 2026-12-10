# Input Formats & Output Schemas

## 1. Supported Input Sources

### 1.1 YJK Design Result Files (`--wpj <file_or_dir>`)
Parses standard YJK `wpj1.out`, `wpj2.out`, ..., `wpjN.out` text files (auto-detecting `gb18030` / `gbk` / `utf-8`).
- Floor number is inferred from the filename `wpj<floor>.out` (overridable via `--floors 1,2,3`).
- Supported column section headers:
  - Rectangular RC: `N-C=13 (I=1000113, J=25)(1)B*H(mm)=600*600 [Ang=...]`
  - Circular RC: `N-C=19 (I=..., J=...)(2)Dr(mm)=800`
  - Composite / SRC: `N-C=1 (I=..., J=...)(14)B*H*U*T*D*F(mm)=1200*1200*800*800*30*30`
- Extracted fields per column:
  - `Cover`, `Nfc`, `Rcc` (concrete grade `C35` etc.), `Fy`, `Fyv`, `Uc`, `Rs`, `Rsv`, `Asc`
  - `Asxt`, `Asxb`, `Asyt`, `Asyb`, `Ast`, `Asb`
  - `Asvx`, `Asvx0`, `Asvy`, `Asvy0`, `Asv`, `Asv0`, `Asvjx`, `Asvjy`

### 1.2 Optional YJK `.ydb` Plan Coordinates (`--ydb <model.ydb>`)
When supplied alongside `--wpj`, reads SQLite tables `tblFloor`, `tblStdFlr`, `tblJoint`, `tblColSeg`, and `tblColSect` to enrich columns with plan `(x, y)` coordinates (mm) for plan distribution maps and CAD plan tags.

### 1.3 Y-GAMA / `NSMcp` JSON (`--ygama-json <file.json>`)
Directly compatible with:
- Y-GAMA **构件指标（构件）** card exported in column rebar JSON mode (as described in the blog article)
- `NSMcp` tool JSON payloads (`{"content": [{"type": "text", "text": "..."}]}`)
- Plain JSON list or `{"columns": [...]}` dict

Accepted field aliases (case-insensitive):
- ID: `id`, `column_id`, `col_id`, `member_id`, `nc`, `n_c`, `name`, `柱号`
- Floor: `floor`, `story`, `flr`, `楼层`
- Section: `b`/`width`/`截面宽`, `h`/`height`/`depth`/`截面高`, `diameter`/`dr`/`直径`, or `section` string (`600x600`, `600*600`)
- Concrete / Rebar grade: `concrete`, `rcc`, `混凝土`, `fy`, `fyv`, `cover`
- Corner bar: `asc`, `corner_rebar`, `角筋`
- Longitudinal bars: `asx` (or `asxt`/`asxb`, or `asx_stations: [top, bot]`), `asy` (or `asyt`/`asyb`, or `asy_stations: [top, bot]`), `ast`/`asb` (circular)
- Stirrups: `asvx`, `asvy`, `asv` (or `asv_stations: [top, bot]`), `asvx0`, `asvy0`
- Ratios: `uc`/`axial_ratio`/`轴压比`, `rs`/`rebar_ratio`/`配筋率`, `rsv`/`vol_stirrup_ratio`/`体积配箍率`
- Coordinates: `x`, `y` (or `line: [[x1, y1, z1], [x2, y2, z2]]` / `start: [x, y, z]`)

### 1.4 CSV / Excel (`--csv <file.csv>` or `--excel <file.xlsx>`)
Auto-maps Chinese and English column headers using the same alias dictionary above. Supports UTF-8 (with or without BOM) and GBK/GB18030 CSV encodings.

---

## 2. Output Artifacts

| File | Format | Key Contents |
| :--- | :--- | :--- |
| `column_clusters.json` | JSON | Summary metrics, K-selection diagnostics per section, cluster envelopes + 16G101-1 detailing specs, and full per-column assignment records |
| `column_schedule.xlsx` | Excel | Sheet 1: `柱配筋归并表_KZ表`; Sheet 2: `逐柱分类明细`; Sheet 3: `聚类诊断_K值分析` |
| `column_sections_draft.dxf` | AutoCAD DXF (R2010) | Scaled 16G101-1 cross-section detail grid (`COL_OUTLINE`, `COL_STIRRUP`, `COL_REBAR`, `COL_DIM`, `COL_TEXT`, `COL_TABLE`) + optional plan tags (`COL_MARK_PLAN`) |
| `column_kmeans_report.html` | HTML5 + SVG | Self-contained offline interactive drafting review dashboard (KPIs, SVG sections, scatter & plan plots, K-curve, searchable column table) |
| `column_kmeans_overview.png` | PNG (180 DPI) | Multi-panel summary figure (cluster scatter, KZ counts & waste bar chart, plan distribution if coordinates exist) |
