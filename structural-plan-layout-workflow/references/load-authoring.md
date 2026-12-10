# Load Authoring into the YJK Model (Two Supported Modes)

The layout engine already computes every gravity load (slab dead/live, partition wall line loads).
This document covers how to get those numbers **into the NSModel / YJK model**. Two modes exist;
mode 1 is the default, mode 2 is only for teams that already own a complete architectural model.

> API names below were verified against NSFramework.dll through
> `search_domain_api` / `get_domain_type` and by compiling probes with
> `compile_and_execute_script(stage="pretest")`. Do not guess member names.

---

## Mode 1 — Author loads directly on `NSBeam` / `NSSlabCurveLoad` (default)

### 1.1 Beam line loads (梁间荷载) — `NSBeam.Load`

`NSBeam` exposes `List<NSBWLoad> Load { get; set; }` (NSBeam `memberTotal = 13`, together with
`Ecc`, `Rotation`, `Curve`, `Grid`, `SpecialBeam`, `BeamSpan`, `MergeLoads(bool)`).

`NSBWLoad` (the base class) only carries `LoadType`, the factory `CreateLoadByType(BWLoadType)` and
three static `Merge*Load` helpers — **it has no numeric property**. `bw.Load`, `bw.Q`, `bw.Value`
all fail with `CS1061`. The magnitude lives on the derived load classes:

| Derived class | Meaning | Numeric member |
|---|---|---|
| **`DistributedLoad`** | 均布荷载 | **`double Q { get; set; }`** |
| `LeftDistributedLoad` / `RightDistributedLoad` | 左端 / 右端均布 | trapezoid variants |
| `HorizontalDistributedLoad` | 水平均布 | — |
| `FullTrapezoidalLoad` / `DistributeTrapezoidLoad` / `ParticalTrapezoidalLoad` | 满布 / 分布 / 局部梯形 | — |
| `OuterWallHorizontalTrapezoidalLoad`, `OuterObliqueWallHorizontalTrapezoidalNLoad/PLoad` | 墙外水平梯形 | — |
| `ConcentratedTorque` / `DistributeTorque` | 集中 / 分布扭矩 | — |

Authoring pattern (emit inside the generated builder, **before** `GenerateSlabs()` / `GenerateFloorElements()`):

```csharp
var beamLoad_17 = new NSBeam {
    Parent = std_2,
    Curve = new LineCurve(new Point3d(1000, 2000, 4200), new Point3d(6000, 2000, 4200)),
    Section = beamSec_250x500,
    Rotation = 0.0
};
beamLoad_17.Load = new List<NSBWLoad> { new DistributedLoad { Q = 6.28 } };
nsModel.AddElement(beamLoad_17);
```

Load value: take `partition_loads[]` -> `total_kn` per beam, convert to a **full-span equivalent**
`q = Σ(total_kn) / (span_mm / 1000)` kN/m, because `DistributedLoad` is a full-span uniform load
(partial-span walls are averaged; use `ParticalTrapezoidalLoad` only when the partial extent matters).

Payload convention used by the bundled generator: each floor `beams[]` entry may carry
`"line_load_q": <kN/m>`; the generator then emits the snippet above instead of the plain
`nsModel.AddElement(new NSBeam {...})` line.

### 1.2 Slab line loads (板上线荷载) — two interchangeable routes

**Route A — in-model (preferred when the curve is known while authoring):**

```csharp
// AFTER GenerateFloorElements()
var slabCurveLoad = new NSSlabCurveLoad { Parent = std_2 };
slabCurveLoad.Curves = new Curve[] { new LineCurve(new Point3d(x1, y1, z), new Point3d(x2, y2, z)) };
slabCurveLoad.LoadSection = new SlabLineLoadDef { Q = 6.56, B = 0.0 };  // Q / B are writable
nsModel.AddElement(slabCurveLoad);
```

**Placement is load-bearing.** `NSSlabCurveLoad` must be added **after `NSModel.SplitElements()`** —
the practical slot is right after `GenerateSlabs()` and before `GenerateFloorElements()`:

```csharp
nsModel = NSModel.SplitElements(nsModel);
nsModel.GenerateSlabs();
// --- slab curve loads go here ---
nsModel.GenerateFloorElements();
```

- Added **before** `ClassifyFloorByTower()` / `SplitElements()` the element is silently dropped:
  the build still reports `succeeded`, but YJK holds **0** slab line loads (verified: 24 authored -> 0 in model).
- The model conversion does **not** depend on `GenerateFloorElements()`; slab line loads are produced by the
  slab-load pass after `GenerateSlabs()`. Adding them after `GenerateFloorElements()` also lands in YJK,
  but the canonical slot is between the two calls so the load pass can pick them up.
- After the build, `inspect_yjk_element_ids(ElementType='slablineload')` lists them with
  `slabLoadType=板间线荷载`; a curve that crosses a slab edge can yield more rows than curves emitted
  (24 authored -> 28 rows observed), so compare counts with that in mind.

`AddSlabLoad(curves, def)` on a detached element is not equivalent — set `Curves` + `LoadSection` and
`AddElement` instead.

Type note (verified — mixing these up costs a compile cycle):
- `NSSlabCurveLoad` — the element (`memberTotal = 4`: `Curves`, `AddSlabLoad`, `EraseSlabLoads`, `ResetParent`).
- `SlabLineLoadDef` — the **definition carrying the numbers** (`Q`, `B`). Its `AddSlabLoad` parameter is
  declared as `NSSlabLoadDef`, and `SlabLineLoadDef` is accepted there.
- `NSSlabLoadDef` alone only has `CreateLoadByType(SlabLoadType)` + `LoadType` — **no `Q`/`B`**
  (`CS0117: 'NSSlabLoadDef' does not contain a definition for 'Q'`).
- The element must be added **before** `GenerateSlabs()` / `GenerateFloorElements()` so the curve is
  matched to the generated slab.

**Route B — post-build YJK native (`update_yjk_loads` → `AddSlabLineLoads`):**

```json
{
  "ExpectedOpenProjectRoot": "<project dir>",
  "Atomic": true,
  "Save": true,
  "Slabs":  [{ "StdFloorId": 1106, "Id": 1374, "Dead": 4.9 }],
  "AddSlabLineLoads": [{
    "StdFloorId": 1106, "HostId": 1374, "HostKind": "slab",
    "Start": { "X": 297077.2, "Y": -525716.5 },
    "End":   { "X": 297077.2, "Y": -518716.5 },
    "Q": 8.98, "LoadType": 1
  }]
}
```

- `HostId` = the **component-table ID** of the hosting slab (`inspect_yjk_element_ids`
  `ElementType=slab`); `StdFloorId` = its native standard-floor id. YJK reports the result as
  `slabLoadType=板间线荷载`.
- `update_yjk_loads` is a LongTail tool: call it through `execute_tool` and put
  `ExpectedOpenProjectRoot` inside the tool arguments (do **not** also send the outer
  host-lifecycle `expectedHostProjectPath` — the two identity contracts are mutually exclusive).
- Route B runs *after* the model build, so any rebuild erases it; re-apply after every push.

### 1.3 Mandatory de-duplication

`layout` slab `dead` already contains `partition_equiv_kpa` for the uncovered part of each wall.
When that wall becomes a real line load (beam or slab), subtract its equivalent area part first:

```
Dead_new = Dead_payload - partition_equiv_kpa          (per slab, only for slabs that received line loads)
```

Never keep both — otherwise the wall is counted twice.

### 1.4 Host-slab matching without geometry

NSMcp does **not** return slab polygons (`query_model_elements`, `read_yjk_model`,
`inspect_yjk_element_ids` all omit coordinates; the card `model` port only reports the type name).
Match a layout slab to its native ID by the `(dead, live, thickness)` triple:

- unique inside the floor → safe to convert to a line load;
- duplicated → the wall keeps its equivalent area load (never guess), and is reported.

If full automation is required, rebuild with a temporary unique marker (e.g. `Thickness = 200 + idx`
or `Dead += idx * 0.01`), read the IDs back, then restore the real values in the same
`update_yjk_loads` call that adds the line loads.

### 1.5 Verification recipe

`<project>/yjkmodel/model.ymd` is a SQLite file; read it `mode=ro&immutable=1`:

```sql
select ElementKind, count(*) from tblLoadSect group by ElementKind;   -- 12 = 梁荷载 definitions
select StdFlrID, count(*) from tblLoadSeg group by StdFlrID;          -- beam load segments (post-split)
select ShapeVal from tblLoadSect;                                     -- '1.000,<Q>,...' -> Q in kN/m
```

Cross-check with `inspect_yjk_element_ids(ElementType='slablineload')` for slab line loads and
`read_yjk_model` for member counts.

---

## Mode 2 — `NSModel.ConvertLoadFromOtherModel(NSArchiModel, NSLoadParam)`

Use only when a **complete architectural model already exists** (IFC or hand-built), because the
conversion derives loads from architectural rooms/walls, not from the layout JSON.

```
nsModel.ConvertLoadFromOtherModel(NSArchiModel loadModel, NSLoadParam param)
```

### 2.1 Building `NSArchiModel` from the architectural drawing

`NSArchiModel` (`NSFramework.NSLoader`) exposes only `GetSolidElements()`, `GetConnectionCurves()`
and `CloneArchiModel()` — **no add-method is exported by the catalog**. It is therefore produced by
`NSIFCParser` (IFC) or by the Y-GAMA loader cards (`ArchiModelCard` / `ArchiSlabCard` / `ArchiWallCard`),
and the architectural content must satisfy:

1. **Rooms** — one `NSSlab` per architectural room outline (闭合房间轮廓), on the same storey plane
   as the structural floor. Close every outline (door openings bridged) or the room is dropped.
2. **Partition walls** — one `NSWall` per architectural partition (`NSWallSection` + thickness,
   axis on the storey plane, height from storey height). Curtain walls and railing lines are not
   partitions; exclude them.
3. **Alignment** — architectural plan must share the structural axis origin, orientation (+X/+Y)
   and elevation of the matching `NSStdFloor`; a translated/rotated background silently converts
   loads onto the wrong members.
4. **IFC shortcut** — `NSIFCParser.ConvertIfcModel(path)` then `NSIFCParser.GetIfcModel()` returns a
   ready `NSArchiModel`; prefer this over hand assembly when an IFC exists.

### 2.2 Load parameters

`NSLoadParam` collects the definitions handed to the conversion:

```csharp
var loadParam = new NSLoadParam();
loadParam.AddWallLoadParam(new ArchiWallLoadParam {
    Name = "200 加气块",
    Load = 2.2,        // kN/m² per metre of wall height (容重 × 厚度)
    AdhereLoad = 0.0
    // WallLoadType: read valid members with
    // get_domain_type(typeId="NSFramework.NSModel.ArchiWallLoadType") before setting it —
    // the catalog reports it as a non-enum type with 4 members, so do not guess the value.
});
nsModel.ConvertLoadFromOtherModel(archiModel, loadParam);
```

`ArchiWallLoadParam` members: `Load` (double), `AdhereLoad` (double), `WallLoadType`,
`Name`, `IsOutier`. `NSLoadParam` also has `AddSlabLoadParam` / `AddSoildLoadParam` for slab and
solid loads. Run the conversion **before** `ClassifyFloorByTower()` so the generated 梁间荷载 /
板荷载 participate in `SplitElements` / `GenerateSlabs`.

### 2.3 When NOT to use mode 2

- No architectural model, or only a DWG without exported IFC → building `NSArchiModel` by hand
  duplicates the layout engine's wall detection; use mode 1.
- Architectural rooms/walls not aligned to the structural grid → conversion produces loads on
  unrelated members; fix alignment first.
- The user asks for explicitly computed per-wall values (直接按隔墙算) → mode 1 gives traceable
  `q = partition_unit_kpa × max(0.5, H − h_beam)` per beam/wall; mode 2 is a black-box derivation.

---

## Choosing a Mode

| Situation | Mode | Notes |
|---|---|---|
| Layout JSON + no architectural IFC (default) | 1 | Beam `DistributedLoad.Q` + slab `AddSlabLineLoads`; fully traceable |
| Architectural IFC available and aligned | 2 | One call converts rooms/walls into 梁/板荷载 |
| Hand-built architectural model in NSModel | 2 | Requires `NSSlab` rooms + `NSWall` partitions first |
| Only wall line loads must be delivered as a table | 1 | Keep `--export-beam-loads-csv` output as the audit trail |

Either way, keep `--export-beam-loads-csv` (`wall_id,beam_id,overlap_mm,q_kN_per_m,total_kN`) as the
auditable source, and state in the final report which mode was used and how it was verified.
