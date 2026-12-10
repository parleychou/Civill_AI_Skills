# 16G101-1 Structural Draft Recognition Guide

Authoritative drafting and parsing rules distilled from **16G101-1** (pp. 8–12 Columns, pp. 26–38 Beams, pp. 39–55 Slabs & Details, pp. 84–115 Construction Details) for automated CAD structural floor plan recognition.

---

## 1. Reading Chinese Structural CAD Drafts

### 1.1 Layer & Block Structure
Real design-institute DWGs (THAPE, TJAD, PKPM, YJK, TSSD) store structural entities in three ways:
1. Directly in `ModelSpace` on standard layers (e.g., `S-BEAM-I`, `S-BEAM-TEXT`, `S-COLS`, `S-SLAB-TEXT`, `AXIS`).
2. Inside bound XREF blocks with `$0$` prefixes (e.g., `FLOOR-PLAN$0$S-BEAM-I`).
3. Inside live XREFs with `|` prefixes (e.g., `XREF_GRID|DOTE`).

**Recognition rule:** Always strip everything up to and including `$0$` or `|` before matching layer keywords, and always recursively traverse `AcDbBlockReference` entities while applying full 2D affine transforms `(translate ∘ rotate ∘ scale)` to world coordinates (WCS). Entities on layer `"0"` inside a block inherit the parent `AcDbBlockReference`'s layer.

### 1.2 Rebar Symbol Normalization
Different CAD fonts/software encode rebar grade/diameter symbols differently. Normalize all of them before parsing:

| Raw CAD Token | Meaning | Normalized Form |
| --- | --- | --- |
| `%%130`, `%%c`, `A` (before dia/@) | HPB300 (`φ`) | `Φ` |
| `%%131`, `B` (before dia/@) | HRB335 (`Φ`) | `Φ` |
| `%%132`, `C` (before dia/@), `朴`, `¦µ`, `∮` | HRB400 | `Φ` |
| `%%133`, `%%134`, `E` (before dia/@) | HRB500 / Seismic HRB400E | `Φ` |
| `℅`, `×`, `*` | Cross separator in `b×h` | `x` |
| `①..⑳` | Circled slab support bar number | `bar_no = "1".."20"` |

**Guardrail:** Never blindly replace `C` everywhere — `C30`/`C35` is concrete grade, and `KL`/`LB` are member marks. Only treat `A/B/C/E` as rebar symbols when followed by `<dia>@` (e.g., `C8@150`) or preceded by bar count + valid rebar diameter `6..40` (e.g., `3C18`, `G4C12`, `N6E22`).

---

## 2. Column Pingfa Rules (16G101-1 Ch. 2, pp. 8–12)

### 2.1 Column Type Codes
| Code | Chinese Name | Role |
| --- | --- | --- |
| `KZ` | 框架柱 | Frame column |
| `ZHZ` | 转换柱 | Transfer column supporting upper shear wall |
| `XZ` | 芯柱 | Core column inside a frame column (child attribute, NEVER overwrite parent `KZ`!) |
| `LZ` | 梁上柱 | Column starting on a beam |
| `QZ` | 剪力墙上柱 | Column starting on a shear wall |

### 2.2 Geometry & Axis Relation
- Two drafting styles: **列表注写** (column table + plan outlines) and **截面注写** (enlarged local section with `b1, b2, h1, h2` axis offsets).
- Columns with identical section & rebar but different axis offsets may share the same `KZ` mark — always compute each column's actual bounding box and axis offset independently.
- **Beam support point rule:** If the nearest grid axis intersection falls inside the column bounding box, prefer that axis intersection; otherwise fall back to the column geometric center.
- **Embedded fixity (`上部结构嵌固部位`)** in floor-elevation tables: double solid line (`===`) = structural fixity level; double dashed line (`---`) = basement roof with practical fixity effect.

---

## 3. Beam Pingfa Rules (16G101-1 Ch. 4, pp. 26–38)

### 3.1 Beam Type Codes & Structural Role
| Code | Chinese Name | Pipeline Role | End-Support Assumption |
| --- | --- | --- | --- |
| `KL` | 楼层框架梁 | `main` | Supported on columns/walls |
| `KBL` | 楼层框架扁梁 | `main` | Wide shallow frame beam; core zone `KBH` |
| `WKL` | 屋面框架梁 | `main` | Roof frame beam |
| `KZL` | 框支梁 | `main` | Transfer beam supporting upper shear walls |
| `TZL` | 托柱转换梁 | `main` | Transfer beam supporting upper column |
| `L` | 非框架梁 | `secondary` | Hinged end anchorage (`≥0.35 lab`) |
| `Lg` | 非框架梁 (充分利用抗拉) | `secondary` | Full tensile end anchorage (`≥0.6 lab`) |
| `XL` | 悬挑梁 | `secondary` | One free cantilever end |
| `LL` | 连梁 | `secondary` | Coupling beam between shear walls |
| `JZL` | 井字梁 | `secondary` | Waffle beam (often single thick dashed line) |
| `JZLg` | 井字梁 (充分利用抗拉) | `secondary` | Waffle beam with full tensile end anchorage |

### 3.2 Span & Cantilever Suffix Rules
- `(n)`: `n` normal spans between valid supports, no cantilever.
- `(nA)` / `(na)`: `n` normal spans + **1** cantilever end (total `n + 1` span groups: `a1, 1..n`).
- `(nB)` / `(nb)`: `n` normal spans + **2** cantilever ends (total `n + 2` span groups: `a1, 1..n, b1`).
- **Span counting rule:** Count spans between **valid supports** (columns, shear walls, frame beams, or deeper supporting beams), NOT between raw CAD line fragments. Cantilevers are NEVER included in `n`.
- **Waffle beams (`JZL`) rule (16G101-1 §4.2.7):** Spans are counted across frame-beam-bounded **grid zones**. Intersecting peer `JZL` beams inside a zone do NOT create intermediate supports!

### 3.3 Concentrated Annotation (`集中标注`) — 5 Mandatory + 1 Optional Items
1. **Mark & spans** (mandatory): e.g., `KL2(2A)`, `Lg7(5)`.
   - **Repeated mark inheritance (16G101-1 §4.2.1):** If `KL1(4)` has a full concentrated annotation on Axis D and only bare `KL1(4)` is written on Axes C and A, the bare marks inherit the section, stirrups, through bars, and side/torsion bars from the full `KL1(4)` annotation!
2. **Section** (mandatory):
   - Constant: `b×h` (e.g., `300×650`)
   - Vertical haunch (`竖向加腋`): `b×h Yc1×c2` (`c1` = haunch length, `c2` = haunch height)
   - Horizontal haunch (`水平加腋`): `b×h PYc1×c2` (`c1` = haunch length, `c2` = haunch width)
   - Tapered cantilever: `b×h1/h2` (`h1` = root height, `h2` = tip height)
3. **Stirrups** (mandatory):
   - Standard dense/normal: `Φ10@100/200(4)` → dense `s=100`, normal `s=200`, both 4 legs.
   - Dual leg counts: `Φ8@100(4)/150(2)` → dense `s=100` (4 legs), normal `s=150` (2 legs).
   - Non-frame/cantilever/JZL end-count prefix: `13Φ10@150/200(4)` or `18Φ12@150(4)/200(2)` → leading integer (`13`/`18`) is the count of dense stirrups at each end, NOT bar diameter!
   - Uniform: `Φ8@200(2)` → dense = normal = `s=200`, 2 legs.
4. **Top through / erection bars (+ optional bottom through via `;`)** (mandatory):
   - Through only: `2Φ25`
   - Through + erection (`架立筋`): `2Φ22+(4Φ12)` (`2Φ22` corner through + `4Φ12` midspan erection)
   - All erection bars: `(2Φ12)`
   - Top & bottom through combined: `3Φ22;3Φ20` (before `;` = top through; after `;` = bottom through — no in-situ bottom mark needed unless overridden)
5. **Side constructive (`G`) or torsion (`N`) bars** (mandatory when web height `h_w ≥ 450 mm`):
   - `G4Φ12`: total 4 bars on both sides (2 per side), constructive (`15d` anchorage).
   - `N6Φ22`: total 6 bars on both sides (3 per side), torsion (`la`/`laE` anchorage; replaces `G`).
6. **Top elevation difference** (optional): `(-0.100)` or `(+0.050)` relative to structural floor datum.

### 3.4 In-Situ Annotation (`原位标注`) — Always Overrides Concentrated Annotation
- **Priority rule:** Any local section, stirrup, elevation, torsion (`N`), top support rebar, or bottom midspan rebar written on a specific span overrides the concentrated mark for that span/support.
- **Multi-row bars (`/`):** Top-to-bottom order.
  - Total-then-split form: `6Φ25 4/2` (total = 6 bars: 4 upper row, 2 lower row — **do NOT sum 6 + 4 + 2!**).
  - Explicit-per-row form: `2Φ25+3Φ22(-3)/5Φ25` (upper row `2Φ25+3Φ22` with 3 bars not entering support; lower row `5Φ25`; total = `2Φ25 + 3Φ22 + 5Φ25`).
  - Non-anchoring bottom bars (`(-k)`): `6Φ25 2(-2)/4` means 2 upper-row bars terminate at `0.1 ln` from support face; total midspan bottom steel is still `6Φ25`!
- **Symmetric intermediate support omission rule (16G101-1 §4.2.4.1(3)):** When both sides of an intermediate support have identical top rebar, it is annotated on **only one side**. The adjacent span MUST inherit that support rebar across the shared support!
- **Haunch inclined bars:** `(Y4Φ25)` or `(Y2Φ25/2Φ25)` — specific to haunch zone, NOT normal midspan longitudinal steel.
- **Exclusion — Hanger bars & additional stirrups at beam-beam crossings (Fig. 4.2.4-4):**
  - Additional stirrups like `8Φ10(2)` (no `@` symbol, count + `Φ` + dia + `(legs)`) and hanger bars (`吊筋`, e.g., `2Φ18` pointed at a secondary-to-main crossing) MUST be tagged separately and **excluded** from main longitudinal beam rebar matching!
- **Frame flat beam (`KBL`) core zone (`KBH`):** e.g., `10Φ25(4)` denotes 4 bars passing outside the column width; `KBH1 Φ10, F X&Y 2×7Φ14(4)` belongs to node core attachment fields.

---

## 4. Slab Pingfa Rules (16G101-1 Ch. 5–7, pp. 39–55)

### 4.1 Slab Type Codes & Geometry Essence
| Code | Chinese Name | Notes |
| --- | --- | --- |
| `LB` | 楼面板 | Standard beam-supported floor slab |
| `WB` | 屋面板 | Roof slab |
| `XB` | 悬挑板 | Cantilever slab (`h=h1/h2` tapered thickness allowed) |
| `ZSB` / `KZB` | 柱上板带 / 跨中板带 | Flat-slab (无梁楼盖) column/middle strips |

**Geometry rule:** Slabs are NEVER defined by text boxes. Generate slab polygons by polygonizing the closed network of **support-adjusted beam runs (`beam_run_auto`)** (plus shear walls/slab openings where present), then bind each closed polygon to the `LB/WB/XB` text falling inside it. If a panel has no explicit mark, inherit the drawing's default note (`图中未注明楼板均为 LB1`).

### 4.2 Slab Concentrated Annotation (`板块集中标注`)
- **Thickness:** `h=120`, or tapered cantilever `h=150/100`.
- **Rebar prefixes:**
  - `B:` bottom bars; `T:` top through bars; `B&T:` identical top & bottom through bars (`双层双向`).
  - `X` = X-direction (left-to-right); `Y` = Y-direction (bottom-to-top); `X&Y` = identical both ways.
  - `Xc` / `Yc` = constructive bars (`构造钢筋`, common on cantilever slab bottoms, e.g., `B: Xc&Yc Φ8@200`).
- **Alternating bars (`隔一布一`, 16G101-1 §5.2.1):**
  - Written `Φd1/d2@s` (e.g., `Φ10/12@100`).
  - Meaning: spacing between an adjacent `d1` bar and `d2` bar is `s`; each diameter alone has spacing `2s`.
  - Exact steel area per meter (`cm²/m`):
    $$A_s = \frac{\frac{\pi}{4}(d_1^2 + d_2^2)}{2} \times \frac{1000}{s} \div 100$$
- **Same-mark sharing rule (16G101-1 §5.2.2):** Panels sharing the same `LB` mark share **type, thickness, and concentrated rebar**, while **elevation difference (`(-0.050)`), span, polygon shape, and support negative bars** can differ per panel.

### 4.3 Slab Support Non-Through Bars (`板支座原位标注`, §5.3)
- Drawn as a medium-thick bar line perpendicular to the supporting beam/wall.
- Text above line: `<circled_no> Φd@s (span_count)` — e.g., `⑦Φ12@100(5A)` = bar #7, `Φ12@100`, continuous across 5 spans + 1 cantilever end.
- **Reused bar mark:** `⑦(2)` on another beam reuses bar #7's spec (`Φ12@100`) across 2 spans!
- Text below line: extension length `L` measured **from the support centerline** into the span (`自支座中线向跨内的伸出长度`).
  - Single number (`1500`): symmetric on both sides of an intermediate support.
  - Two numbers (`1800 | 1400`): asymmetric extension on left vs right side.
  - Full-span / cantilever top bar (Fig. 5.3.1-3): length omitted on the full-span/cantilever side.
- **Combined top support steel (§5.3.2):** When both top through rebar (`T:`) and support non-through rebar exist in the same direction, they are arranged alternating (`隔一布一`) and their steel areas **add directly**:
  - `left` & `right` slab edges (vertical beams) resist X-direction bending → `A_total = A_top_through(X) + A_support(edge)`.
  - `top` & `bottom` slab edges (horizontal beams) resist Y-direction bending → `A_total = A_top_through(Y) + A_support(edge)`.
- **Minimum extension length check:** For interior/support negative bars, check `L_actual ≥ L_clear_short / 4` (where `L_clear_short` = short-direction beam-centerline spacing minus half beam width on each side).

### 4.4 Slab-Related Construction Details (16G101-1 Ch. 7, pp. 50–55)
Recognize and keep these separate from standard panel rebar:
- `BD` (板开洞): slab opening (`x×y` or `D=xxx`) — deduct from slab area when `>1000 mm` or explicitly modeled.
- `SJB` (局部升降板): local sunken/raised slab (`(-0.xxx)` / `(+0.xxx)`), requires double-layer two-way through bars.
- `HJD` (后浇带): post-pour strip (`宽度 ≥ 800 mm`).
- `JQD` (纵筋加强带): longitudinal reinforcement strengthening strip (overrides base through bars locally).
- `FB` (板翻边): upstand/downstand curb (`b×h`, solid line = up, dashed = down).
- `JY` (板加腋): slab haunch (`c1×c2`).
- `Crs` (角部加强筋), `Cis` (悬挑板阴角附加筋), `Ces` (悬挑板阳角放射筋): local corner bars, never merge into global through bars.
- `ZM` (柱帽), `Rh` (抗冲切箍筋), `Rb` (抗冲切弯起筋): flat-slab column-head punching shear details.

---

## 5. In-Situ Annotations (原位标注) — Binding Rules

### 5.1 Precedence
`原位标注 > 集中标注` for the span it annotates. A concentrated mark describes the beam
family; an in-situ value describes **that span only**. Consequences to keep in mind:

- One beam may carry different sections per span (变截面). `KL5(7a) 400×750` on the
  concentrated mark plus an in-situ `400×600` means span 1 is `400×600`, not `400×750`.
- If an in-situ value is missing for a span, fall back to the concentrated mark.
- Never "normalise" a family by forcing one section onto all its spans — that silently
  erases the design intent and makes a later model check report false differences.

### 5.2 What counts as in-situ vs. concentrated
YJK/PKPM construction drawings often write one annotation block as **several separate TEXT
objects** stacked vertically:

```
KL5(1)              <- beam_mark
400×580             <- section line of the SAME concentrated mark (NOT in-situ)
Φ8@100/200(2)       <- stirrup line of the same block
2Φ20+(2Φ22)         <- longitudinal line of the same block
```

A bare `b×h` text that sits in such a stack (small horizontal offset from the mark text,
one line below/above it) **belongs to the concentrated mark**. Treating it as in-situ is
the classic source of "a 300-wide secondary beam suddenly becomes 400×600".

An in-situ section is instead written **inside the span it modifies**, offset to one side
of the beam (typically 400–1300 mm from the beam axis), usually alone.

### 5.3 Binding algorithm (active search)
In-situ annotations sit beside the beam edge, so binding must search actively and widen
until it succeeds; a nearest-point lookup is not enough:

1. **Pass 1 — span + offset.** Projection onto the span `t ∈ [0, 1]`, perpendicular
   distance ≤ `insitu_perp_base` (900 mm), rotation difference ≤ `insitu_angle_tol` (20°).
2. **Pass 2 — widened.** Same containment, perpendicular ≤ `insitu_perp_max` (2200 mm),
   rotation ≤ 45°. This is what recovers annotations drafted a line or two further out.
3. **Pass 3 — nearest.** Containment relaxed to `t ∈ [-0.15, 1.15]`, rotation ≤ 60°,
   result flagged `weak = true` for human review.

Hard filters applied in every pass:
- **Width must match the drawing.** The beam is drawn as two lines; that gap *is* its real
  width. Reject any section whose `b` differs from the drawn width by more than
  `insitu_width_tol` (60 mm). This one check removes most cross-beam leakage.
- **Rotation is stored in RADIANS** in `beam_texts_result.json` — always compare
  `math.degrees(rotation)` against the beam angle in degrees. A 90° vertical-beam
  annotation compared as `1.57°` will otherwise bind to a horizontal beam.
- **One section per span.** If two in-situ sections compete for a span, keep the closer
  one and release the other as unresolved rather than letting one text own two spans.

Every annotation ends up in exactly one of two buckets: `bound` (with `segment_id`,
`method`, `perp`, `t`) or `orphan`. Orphans are a defect to resolve, never to ignore.

### 5.4 Beam axis anchoring — by member level

The axis **direction** is fixed by the two edge lines: the drawn midline is parallel to them
by construction, and that direction must never change. What moves is the axis *position* and
its endpoints:

| Member | Anchor | Operation | Verify |
| --- | --- | --- | --- |
| Primary beam (`KL`/`WKL`/`KBL`/`KZL`/`TZL`/`JZL`) | **Column centre** | Translate the whole axis sideways by the column's lateral offset (梁偏心); endpoints then sit on the column centres | perpendicular distance from each end column centre to the axis ≈ 0 |
| Secondary beam (`L`/`LL`/`Lg`) | **Centreline of the supporting beam** — primary beam first, otherwise the wider (上一级次梁) | Extend/shrink the endpoint along the axis to the intersection with that centreline | the endpoint lies on the support's centreline, not on its edge |
| Cantilever / free end | none | keep the raw geometric end | far end has no column bbox |

Two hard invariants:

1. **Parallel to the edge lines.** A pure lateral translation keeps the direction; rotating
   an endpoint onto a raw column centre does not. Measure the angle between the anchored
   axis and `source_centerline_*`: it must be `0°`.
2. **Never collapse.** If both ends resolve to the same support (short beam, one wide
   column), keep the drawn extent instead of producing a zero-length beam.

When a primary beam has two columns whose offsets disagree, translate by the mean offset —
the axis stays parallel and each column centre ends up within half the offset tolerance.

### 5.5 Cantilever ends: `(Na)` and `(Nb)`

The parenthesised group in a beam mark carries two pieces of information:

| Mark | Meaning | Segments |
| --- | --- | --- |
| `KL5(7)` | 7 supported spans | `KL5-1 … KL5-7` |
| `KL5(7a)` | 7 supported spans + **one** cantilever end | `KL5-a1`, `KL5-1 … KL5-7` |
| `KL5(7b)` | 7 supported spans + **two** cantilever ends | `KL5-a1`, `KL5-1 … KL5-7`, `KL5-b1` |

Rules that follow:

1. **The cantilever segment is outside the last column.** It is drafted as its own beam
   segment whose far end is unsupported (no column bbox there). It is *not* one of the `N`
   supported spans, so a `(7a)` run must end up with **8** groups, not 7.
2. **Attach it, do not drop it.** If the run is built only from supported segments, the
   cantilever stays unassigned (it shows up as a bare geometry id such as `B045`) and the
   `-a1` label lands on the first *supported* span — shifting every span number by one.
   Search outward from each extreme of the run for a collinear segment (angle ≤ 8°,
   width within 80 mm) that touches the extreme end (gap ≤ 1200 mm) and whose far end has
   no column; that is the cantilever.
3. **Number around it.** `a1` goes on the start-side cantilever, `b1` on the end-side one,
   and the supported spans take `1..n` in order. A one-cantilever run may hang off either
   end — do not assume the start.
4. **Gate:** `len(span_groups) == normal + cantilever` for every run whose descriptor has a
   suffix. A short run means a cantilever is still unassigned.

### 5.6 十字梁 / 井字梁 — a drawn break is not automatically a span boundary

A beam is drafted broken at **every** crossing, so a break says nothing by itself. What ends
a span is the *support* at that joint:

| At the joint | Ends the span? |
| --- | --- |
| column bbox | **yes** |
| crossing beam **deeper** than the beam being read (`Δh ≥ 50 mm`) | **yes** |
| crossing beam of **equal depth** (十字梁 / 井字梁, mutual support) | **no** — the span runs straight through |
| crossing beam **shallower** | **no** — the current beam is the support |
| the two collinear sides carry **different sections** (原位标注 wins) | **yes** — 变截面, two spans |
| no crossing beam reaches the joint | **no** — it is only a drafting break |

Three traps this rule has to avoid:

1. **Width is not depth.** `b = 300` covers `550 / 700 / 750` on the same floor, so never
   conclude "300 wide ⇒ deeper". Resolve the crossing beam's real `b×h` (原位标注 →
   集中标注 → run section → width table) before comparing.
2. **A beam must really reach the joint.** Distance to a segment's *infinite line* is not
   enough — a beam that stops short of the joint is not a support. Require the projection
   parameter to stay inside the drawn segment.
3. **Never merge to hit a number.** A column, a section change, or a **main beam** (`KL`)
   crossing is a hard joint and may never be merged back. When a run still has more groups
   than its declared `(n)`, only crossings with a deeper *secondary* beam may be merged,
   weakest first, and only down to `n`. When a run has *fewer* groups than `(n)`, report it —
   do not split at an equal-depth crossing just to match the mark.

Parallel copies of one mark (e.g. `L7` drawn twice 2.8 m apart) are **different beams**:
cluster each family into physical lines (parallel **and** offset > 1 m ⇒ another beam) and
number every line separately.

Worked example — 2#楼五层 `L15(4)`, drawn as 6 pieces:

| Joint | Crossing beam | Decision |
| --- | --- | --- |
| `B165｜B149` | `L4` 300×550 (equal) | merge |
| `B149｜B143` | `KL4` 400×600 (deeper) | split |
| `B143｜B125` | `L5` 300×550 (equal) | merge |
| `B125｜B110` | `KL5` 400×750 (deeper) | split |
| `B110｜B104` | `L7` 300×550, but `B110` is 原位标注 `300×700` | split (变截面) |

⇒ 4 spans, and YJK model `no132` + `no152` fall in the same span `L15-2`.

### 5.7 折线连续梁 — a bend under 15° is the same beam

16G101 draws a continuous beam as one line, but the drafting tool often kinks it where the
axis has to shift (梁偏心 / 折角梁). Two segments therefore belong to the **same** beam when

- their closest endpoints are within `max(b_a, b_b) + 300 mm`, **and**
- their axes differ by **less than 15°**.

`share_secondary_chain` only tolerates 10°, so 10°~15° kinks used to be dropped and the bent
piece stayed unassigned (`family_mark` empty) — a lost beam.

Rules that follow from this:

| Situation | Handling |
| --- | --- |
| bent piece of a family, no mark of its own | collect it into the family; it joins the **line it physically continues** |
| bent piece carries its own concentrated mark | it is its own beam — never absorbed by a neighbour |
| bent joint, no column / no deeper crossing / same section | the bend is **not** a support — the span runs through |
| bent joint with column, deeper crossing or 变截面 | normal support — split there (guardrail 9) |
| span count exceeds the declared `(n)` because of a bent piece | keep every group; **never** trim a bent group away |

Trimming must therefore protect bent groups: trim only the straight part down to `(n)`, then
keep every bent group on top and report the extra span.

Worked example — 2#楼五层, secondary beams drawn at 100.9° against a 90° axis:

| Segment | Joins | Angle gap | Endpoint gap |
| --- | --- | --- | --- |
| `B180` + `B196` | `L14` (`B164`) | 10.9° | 433 mm |
| `B179` + `B193` | `L15` (`B165`) | 10.9° | 432 mm |
| `B181` | `L16` (`B166`) | 10.9° | 436 mm |
| `B199` + `B182` | `L13` (`B163`) | 10.9° | 433 mm (`B182`→`B163`) |

⇒ `L14` 3 spans / `L15` 5 groups / `L16` 3 groups, all with `300×550` matching the YJK model.
