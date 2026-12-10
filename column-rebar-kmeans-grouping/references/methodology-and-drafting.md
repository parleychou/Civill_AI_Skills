# Methodology, Feature Engineering & 16G101-1 Drafting Rules

## 1. Engineering Motivation (Based on *当结构设计遇到机器学习*)

In large basements and multi-story buildings (e.g., 1,500+ total columns with 600+ columns sharing
a `600×600` cross-section), engineers must **merge (归并)** calculated column reinforcement results
into a small, practical set of drafting types (`KZ1`, `KZ2`, `KZ3`, ...) to balance:

1. **Drafting & Construction Simplicity**: Fewer `KZ` types mean cleaner drawings, faster rebar
   scheduling, and fewer site errors.
2. **Steel Economy**: Too few clusters force lightly loaded columns to adopt the heavy reinforcement
   of corner/transfer columns, inflating steel tonnage.
3. **Structural Safety (Zero Compromise)**: Every column assigned to a cluster MUST receive at least
   its calculated reinforcement in every component (`Asc`, `Asx`, `Asy`, `Asvx`, `Asvy`, `Rs`, `Rsv`).

`K-Means` clustering solves this directly: it groups columns with similar multi-dimensional
reinforcement demands (`Asc`, `Asx`, `Asy`, `Asvx`, `Asvy`) so that taking the **envelope maximum**
within each cluster minimizes wasted steel for a target number of drafting types `K`.

---

## 2. Feature Extraction & Governing Station Envelope

For each column record, the pipeline extracts:

| Feature | Meaning | Formula / Source |
| :--- | :--- | :--- |
| `B`, `H` | Cross-section width & height (mm) | From `B*H(mm)` or circular `Dr(mm)` (`B = H = Dr`) |
| `Asc` | Single corner bar area (mm²) | `Asc` |
| `Asx` | Governing B-side single-face rebar incl. 2 corner bars (mm²) | `max(Asxt, Asxb)` (for circular: `max(Ast, Asb)`) |
| `Asy` | Governing H-side single-face rebar incl. 2 corner bars (mm²) | `max(Asyt, Asyb)` (for circular: `max(Ast, Asb)`) |
| `Asvx` | Governing B-direction confined stirrup area per spacing (mm²) | `max(Asvx, Asvjx)` when node check included, else `Asvx` |
| `Asvy` | Governing H-direction confined stirrup area per spacing (mm²) | `max(Asvy, Asvjy)` when node check included, else `Asvy` |
| `Uc` (optional) | Axial compression ratio (`N / (Ac * fc)`) | Included when `--include-uc` is passed |
| `Rs` (optional) | Total longitudinal reinforcement ratio (%) | Included when `--include-rs` is passed |

> **Why `max(top, bottom)`?** Following YJK output conventions and the blog article, column
> longitudinal bars (`Asxt/Asxb`, `Asyt/Asyb`) are evaluated at both upper and lower stations.
> Taking the larger station value guarantees a continuous vertical cage across the story.

---

## 3. Clustering Modes

### Mode A: `by-section` (Default — Recommended for Construction Drafting)
1. Partition all columns by their exact **section signature**:
   - Rectangular RC: `600x600`, `800x600`, etc. (with `--merge-rotated` optionally canonicalizing `600x800` → `800x600` and swapping `Asx`/`Asy`, `Asvx`/`Asvy`).
   - Circular RC: `D800`, etc.
   - Composite / SRC: `SRC-1200x1200-800x800x30x30`, etc.
2. Inside each section group:
   - Extract the reinforcement feature matrix `X = [Asc, Asx, Asy, Asvx, Asvy]` (plus optional `Uc`, `Rs`).
   - Apply `sklearn.preprocessing.StandardScaler()` so features with different numeric magnitudes
     (e.g., `Asx ≈ 2000 mm²` vs `Asvx ≈ 120 mm²`) contribute fairly, multiplied by optional
     `--feature-weights` (default `Asc=1.0, Asx=1.2, Asy=1.2, Asvx=0.8, Asvy=0.8`).
   - Run `sklearn.cluster.KMeans(n_clusters=k, init="k-means++", n_init=20, random_state=42)`.
   - Zero-variance features are handled gracefully; if all columns in a section have identical
     reinforcement (`n_unique == 1`), `K = 1` is assigned immediately without invoking K-Means.

### Mode B: `joint` (Section + Result Joint K-Means)
- Useful for preliminary design reviews or discovering macro column typologies across mixed
  sections.
- Feature vector combines scaled section geometry `[B, H, B*H]` (multiplied by `--section-weight`,
  default `2.5`) with scaled reinforcement `[Asc, Asx, Asy, Asvx, Asvy]`.
- Note: If a joint cluster contains mixed section dimensions, the report explicitly flags
  `mixed_sections: true` and recommends `by-section` mode before final CAD drafting.

---

## 4. Automatic Cluster Count Selection (`--k auto`)

When `--k auto` is specified for a group of `N` columns (`n_unique` distinct feature rows):

1. Candidate range: `k ∈ [k_min, min(k_max, n_unique, max(2, N // 3))]` (default `k_min = 2`, `k_max = 8`).
2. For each candidate `k`:
   - Fit `KMeans(n_clusters=k, n_init=20, random_state=42)`.
   - Compute:
     - **Inertia (WCSS)**: sum of squared distances to cluster centers (Elbow diagnostic).
     - **Silhouette Score** `s(k) ∈ [-1, 1]`: measures cluster cohesion vs separation.
     - **Mean Envelope Waste Ratio** `w(k)`: average across all columns in the group of
       `(As_total_env - As_total_calc) / max(As_total_calc, 1.0)` where
       `As_total = max(2*Asx + 2*Asy - 4*Asc, 4*Asc)` for rectangular sections (`Asx` for circular).
3. Selection rule:
   - First check if `k = 1` already has `w(1) <= max_waste_pct` (e.g., all columns are nearly
     minimum-reinforced!). If so, return `k = 1` — no need to artificially split identical columns!
   - Among `k >= 2` satisfying `w(k) <= max_waste_pct` (default `15%`), pick the `k` maximizing
     `silhouette_score - 0.03 * (k - 2)` (slight parsimony preference for fewer drafting types).
   - If no `k <= k_max` meets `max_waste_pct`, select the `k` with the lowest waste that still
     achieves at least 85% of the best Silhouette score.

---

## 5. Strict Governing Envelope & Safety Gate

For every cluster `c`:
- **Envelope Calculation**:
  - `Asc_env = max(col.Asc for col in c)`
  - `Asx_env = max(col.Asx for col in c)`
  - `Asy_env = max(col.Asy for col in c)`
  - `Asvx_env = max(col.Asvx for col in c)`
  - `Asvy_env = max(col.Asvy for col in c)`
  - `Uc_max = max(col.Uc for col in c)`
- **Safety Gate**: Every column's assigned `KZ` cluster must satisfy:
  `provided_Asc >= col.Asc`, `provided_Asx >= col.Asx`, `provided_Asy >= col.Asy`,
  `provided_Asvx >= col.Asvx`, `provided_Asvy >= col.Asvy`.
  Any violation increments `under_reinforced_count` and fails the gate.

---

## 6. 16G101-1 Practical Rebar Detailing (`scripts/rebar_detailer.py`)

Standard HRB400 (`C`) bar library:
- Longitudinal diameters: `16, 18, 20, 22, 25, 28, 32` mm (`A = π d² / 4`).
- Stirrup diameters: `8, 10, 12` mm; standard spacing pairs `100/200` (or `100/150` when heavy shear/volumetric ratio requires it).

Selection rules for rectangular columns (`B × H`, cover `c`, default `30 mm` / `20 mm` main bar center offset `a_s = c + d_stirrup + d_bar/2`):
1. **Corner bars (`4C<d_c>`)**: smallest standard diameter `d_c >= 16` with `A(d_c) >= Asc_env`.
2. **B-side & H-side middle bars (`nb_mid C<d_b>`, `nh_mid C<d_h>`)**:
   - Clear spacing between adjacent bars: `s_clear >= 50 mm` and center spacing `s <= 250 mm` (upper bound `300 mm` per GB 50010 §9.3.1).
   - Diameter compatibility: `|d_side - d_corner| <= 4 mm` and `d_side <= d_corner` preferred for constructability.
   - Total B-side area `2*A(d_c) + nb_mid*A(d_b) >= Asx_env`.
   - Total H-side area `2*A(d_c) + nh_mid*A(d_h) >= Asy_env`.
   - Total steel area `4*A(d_c) + 2*nb_mid*A(d_b) + 2*nh_mid*A(d_h) >= max(Rs_env/100 * B * H, 0.006 * B * H)`.
   - Minimize total provided longitudinal steel area `As_prov` among all valid constructible layouts (with tie-breaking favoring uniform diameter `d_b == d_h == d_c` so the engineer can write a single clean `全部纵筋` callout like `12C22`!).
3. **Stirrups (`C<d_v>@100/200 (nx×ny)`)**:
   - Limb count `nx = nb_mid + 2` (clamped so limb spacing `≤ 250 mm`, typically `2..6`), `ny = nh_mid + 2`.
   - Check unit-spacing area: `nx * A(d_v) * (100 / s_enc) >= Asvx_env` and `ny * A(d_v) * (100 / s_enc) >= Asvy_env` (YJK `Asvx`/`Asvy` is per `100 mm` unit stirrup spacing by default — configurable via `--stirrup-unit-spacing`).
   - Check volumetric stirrup ratio `ρ_sv >= Rsv_env / 100`.
4. **Pingfa Notation Output**:
   - Uniform diameter & symmetric count: e.g. `KZ1  600×600  全部纵筋: 12C20  箍筋: C10@100/200 (4×4)`
   - Asymmetric or mixed diameter: e.g. `KZ3  800×600  角筋: 4C25; b边: 3C22; h边: 2C22  箍筋: C10@100/200 (5×4)`
