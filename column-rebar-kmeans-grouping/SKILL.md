---
name: column-rebar-kmeans-grouping
description: >
  Machine-learning column reinforcement grouping and section-drafting workflow powered by
  scikit-learn KMeans (基于 scikit-learn K-Means 聚类的柱配筋归并、截面大样与柱平法表出图技能).
  Inspired by "当结构设计遇到机器学习" (venchy.online / 非解构), this skill ingests column
  section geometry and design results from YJK wpj*.out files (plus optional .ydb plan coordinates),
  Y-GAMA / NSMcp JSON exports, or CSV/Excel schedules; takes the governing upper/lower station maxima
  (Asc, Asx, Asy, Asvx, Asvy, Uc, Rs); clusters columns via scikit-learn KMeans (section-partitioned
  for drafting or joint section+result clustering) with auto-K Silhouette + steel-waste optimization;
  computes safe governing envelopes (never centroid means); details 16G101-1 longitudinal & stirrup
  reinforcement; and outputs ready-to-draft CAD DXF section detail sheets, 16G101-1 Excel column
  schedules, an interactive HTML dashboard with scaled SVG cross-sections, and JSON payloads
  (e.g., "柱配筋归并", "柱子聚类分类", "KMeans柱配筋", "柱截面归并出图", "classify columns with kmeans").
---

# Column Reinforcement K-Means Grouping & Section Drafting Skill

Group large numbers of structural columns (e.g., hundreds of basement or tower columns) into clean,
constructible **16G101-1 drafting types (`KZ1`, `KZ2`, ...)** using `scikit-learn` `KMeans`, turning
raw YJK / Y-GAMA / CSV column design results directly into **CAD DXF section details**, **Excel
column schedules**, and an **interactive HTML drafting review dashboard**.

> **Reference Article**: *当结构设计遇到机器学习* — 上叶侬 / 非解构
> (https://venchy.online/blog/%E5%BD%93%E7%BB%93%E6%9E%84%E8%AE%BE%E8%AE%A1%E9%81%87%E5%88%B0%E6%9C%BA%E5%99%A8%E5%AD%A6%E4%B9%A0/).
> Replaces the article's manual Y-GAMA → Grasshopper/Lunchbox loop with a fully reproducible,
> engineer-verified Python + `scikit-learn` pipeline that also handles **multi-section models**,
> **envelope safety verification**, **16G101-1 bar selection**, and **direct DXF/Excel drafting output**.

---

## Directory Structure

| File | Purpose |
| :--- | :--- |
| `scripts/column_io.py` | Multi-source column loader: YJK `wpj*.out` (+ optional `.ydb` coordinates), Y-GAMA / `NSMcp` JSON, CSV, and Excel (`.xlsx`) |
| `scripts/kmeans_classifier.py` | `scikit-learn` (`StandardScaler` + `KMeans` + `silhouette_score`) clustering in `by-section` or `joint` mode with auto-K selection and envelope waste auditing |
| `scripts/rebar_detailer.py` | GB 50010 / 16G101-1 practical bar selection (corner bars `Asc`, B/H side mid-bars, stirrup legs/spacing) from each cluster's strict governing envelope |
| `scripts/drafting_outputs.py` | Generates CAD DXF section detail sheet + plan tags (`ezdxf`), 3-sheet Excel column schedule (`openpyxl`), interactive HTML dashboard with scaled SVG sections, PNG summary chart, and JSON |
| `scripts/run_column_kmeans.py` | End-to-end offline/file CLI entrypoint emitting `STATUS: OK` / `STATUS: FAILED` gate |
| `scripts/deploy_nsmcp_cluster_card.py` | Live NSMcp per-floor YJK column retrieval + K-Means + interactive Y-GAMA C# script card deployer (`int groupIndex` input → highlighted 3D columns + 16G101-1 rebar cross-section drafting detail + dimmed context building) |
| `references/methodology-and-drafting.md` | Feature engineering, `by-section` vs `joint` clustering, auto-K selection, envelope safety rule, and 16G101-1 drafting conventions |
| `references/input-schemas.md` | Supported YJK `wpj*.out`, Y-GAMA/NSMcp JSON, `.ydb`/`.ymd`, and CSV/Excel schemas |
| `references/nsmcp-canvas-integration.md` | Live NSMcp per-floor query protocol, `inputSchema` typed `int` port, 3-branch `DataContainer<Mesh>` highlight + rebar drafting architecture |
| `assets/sample_columns_basement.csv` | Realistic basement column dataset (600×600, 700×700, 800×600 with coordinates) for instant demo/testing |
| `assets/nsmcp_sample/` | Full verified sample bundle from a live 7-story, 296-column YJK model (`sample_live_2yjk_columns.json`, `sample_column_clusters.json`, `sample_present_column_clusters.cs`, `.dxf`, `.xlsx`, `.html`, `.png`) |

---

## Quick Command Map

Install dependencies once:

```powershell
pip install -r .agents/skills/column-rebar-kmeans-grouping/requirements.txt
```

| Scenario | Command |
| :--- | :--- |
| **1. YJK `wpj*.out` folder (direct)** | `python .agents/skills/column-rebar-kmeans-grouping/scripts/run_column_kmeans.py --wpj "<yjk_proj>/设计结果" --floors 1 --mode by-section --k auto --output-dir outputs/col_kmeans` |
| **2. Single `wpj1.out` + `.ydb` plan coordinates** | `python .agents/skills/column-rebar-kmeans-grouping/scripts/run_column_kmeans.py --wpj "<yjk_proj>/设计结果/wpj1.out" --ydb "<model>.ydb" --mode by-section --k auto --output-dir outputs/col_kmeans` |
| **3. Y-GAMA / NSMcp JSON export** | `python .agents/skills/column-rebar-kmeans-grouping/scripts/run_column_kmeans.py --ygama-json "<ygama_cols.json>" --mode by-section --k auto --output-dir outputs/col_kmeans` |
| **4. CSV / Excel schedule** | `python .agents/skills/column-rebar-kmeans-grouping/scripts/run_column_kmeans.py --csv "<columns.csv>" --mode by-section --k 4 --output-dir outputs/col_kmeans` |
| **5. Filter one section (like the article's 600×600 case)** | `python .agents/skills/column-rebar-kmeans-grouping/scripts/run_column_kmeans.py --csv .agents/skills/column-rebar-kmeans-grouping/assets/sample_columns_basement.csv --section-filter 600x600 --k 4 --output-dir outputs/col_600` |
| **6. Joint section + rebar K-Means (macro typology)** | `python .agents/skills/column-rebar-kmeans-grouping/scripts/run_column_kmeans.py --csv "<columns.csv>" --mode joint --k 6 --section-weight 2.5 --output-dir outputs/col_joint` |
| **7. Live YJK (NSMcp) → Interactive C# Preview Card** | `python .agents/skills/column-rebar-kmeans-grouping/scripts/deploy_nsmcp_cluster_card.py --output-dir outputs/col_kmeans --mode by-section --k auto --k-max 5 --card-name "聪明的企鹅" --default-group 0` |

---

## Agent Execution Workflow

### Step 1: Identify & Load Column Section + Design Result Data
Check the user's project folder in priority order:
1. **YJK `设计结果/wpj*.out`** (pass `--wpj <file_or_dir>`, optional `--floors 1,2` and `--ydb <file.ydb>` for `(x, y)` coordinates).
2. **Y-GAMA / `NSMcp` JSON** (if running inside a live Y-GAMA / NSMcp session, query column sections & rebar design results, save JSON, and pass `--ygama-json`).
3. **CSV / Excel** (`.csv` or `.xlsx` exported from YJK, Y-GAMA, ETABS, or SAP2000; pass `--csv` or `--excel`).

**Station Envelope Rule (from the article)**: Every column has upper (`t`) and lower (`b`) stations (`Asxt/Asxb`, `Asyt/Asyb`, `Asvx/Asvy`). Always take the governing maximum across stations:
- `Asx = max(Asxt, Asxb)`
- `Asy = max(Asyt, Asyb)`
- `Asv = max(Asvx, Asvy)` (plus separate `Asvx`, `Asvy` features when available)

### Step 2: Choose Clustering Mode & Cluster Count (`K`)
- **`--mode by-section` (Default for Drafting — Mandatory for Construction Drawings)**:
  1. Partition columns by exact structural section `(section_type, B, H, steel_profile)` first so different sections (e.g. `600×600` vs `800×600`) never share one `KZ` mark.
  2. Within each section group, standardize features (`StandardScaler`) and run `sklearn.cluster.KMeans(n_clusters=k, n_init=20, random_state=42)`.
  3. Use `--k auto` (evaluates `k = 2..k_max`, balancing **Silhouette Score** against **`--max-waste-pct`**, default `15%`), a uniform `--k N`, or per-section overrides `--k-map "600x600:4,800x600:3"`.
- **`--mode joint` (Preliminary / Macro Classification)**:
  - Runs `KMeans` jointly on weighted section dimensions (`B`, `H`, `Ac`, multiplied by `--section-weight`, default `2.5`) and rebar results (`Asc`, `Asx`, `Asy`, `Asvx`, `Asvy`, optional `Uc`/`Rs`).

### Step 3: Strict Governing Envelope & 16G101-1 Detailing (Mandatory Safety Guardrail)
- **NEVER assign a cluster's K-Means centroid (mean) as the drafting reinforcement.** Doing so leaves ~50% of columns in the cluster under-reinforced!
- Every cluster's drafting specification MUST use the **strict envelope maximum** across all member columns:
  `Asc_env = max(Asc)`, `Asx_env = max(Asx)`, `Asy_env = max(Asy)`, `Asvx_env = max(Asvx)`, `Asvy_env = max(Asvy)`, `Uc_max = max(Uc)`, `Rs_max = max(Rs)`.
- Clusters are deterministically sorted from **lightest to heaviest reinforcement** and labeled `KZ1`, `KZ2`, ... (or custom `--mark-prefix`).
- `rebar_detailer.py` automatically selects practical HRB400 (`C`) corner bars, B-side / H-side middle bars, and stirrup leg layouts (`C8/C10/C12 @ 100/200 (nx×ny)`) satisfying GB 50010 spacing & minimum ratio rules.
- Every run audits `under_reinforced_count` — **Gate: must be `0`**.

### Step 4: Deliver Ready-to-Draft Artifacts
All deliverables are written into `--output-dir`:
1. **`column_sections_draft.dxf`** — Scaled 16G101-1 column section detail grid (concrete outline, cover, stirrups + inner ties, rebars, dimensions, Pingfa annotations on structured CAD layers `COL_OUTLINE`, `COL_STIRRUP`, `COL_REBAR`, `COL_DIM`, `COL_TEXT`) + optional plan tags (`COL_MARK_PLAN`) when coordinates are present.
2. **`column_schedule.xlsx`** — 3-sheet Excel workbook: `柱配筋归并表_KZ表` (ready for CAD table import), `逐柱分类明细` (per-column mapping & individual steel waste %), and `聚类诊断_K值分析` (inertia, silhouette, waste curve).
3. **`column_kmeans_report.html`** — Self-contained interactive engineering dashboard with KPI cards, scaled SVG section drawings for every `KZ` mark, cluster scatter plot (`Asx` vs `Asy`), plan map, K-diagnostics, and filterable column table.
4. **`column_kmeans_overview.png`** — High-resolution static visual summary for calculation books / design reviews.
5. **`column_clusters.json`** — Complete machine-readable JSON for downstream CAD or Y-GAMA/NSMcp scripts.

---

## Required Final Report

Always report to the user:
1. **Input source & scope**: file(s), floor(s), total columns analyzed, distinct sections found.
2. **Clustering configuration**: mode (`by-section` vs `joint`), features used, chosen `K` per section, and Silhouette score.
3. **Drafting & safety gate**: `STATUS: OK`, `under_reinforced_count == 0`, compression ratio (e.g. `672 columns → 4 KZ types`), and average envelope steel waste %.
4. **Concise `KZ` drafting table**: Mark, Section, Count, Longitudinal Rebar, Stirrups, Max `Uc`, Avg Waste %.
5. **Clickable links** to the generated `.dxf`, `.xlsx`, `.html`, and `.json` files.

---

## References

- Algorithm, feature scaling, auto-K selection, envelope safety & 16G101-1 detailing rules: [references/methodology-and-drafting.md](references/methodology-and-drafting.md)
- Input parsers (`wpj*.out`, `.ydb`, Y-GAMA/NSMcp JSON, CSV/Excel) & JSON output schema: [references/input-schemas.md](references/input-schemas.md)
- Live NSMcp per-floor retrieval & interactive C# `groupIndex` highlight + rebar drafting card: [references/nsmcp-canvas-integration.md](references/nsmcp-canvas-integration.md)
