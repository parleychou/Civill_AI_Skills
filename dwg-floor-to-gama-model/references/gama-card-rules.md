# GAMA Card Rules: Compiling & Generating Models

Every rule below was verified against YJK's GAMA plugin (`NSMcp.Core 5.0.2611`).

## 1. Card Code is a Method Body

- Write statements only inside `code`—no `using` directives, no `Main`, no `class` wrapper.
- Pass namespaces in `usings`: `System`, `System.Collections.Generic`, `System.Globalization`, `NSFramework.NSElement`, `NSFramework.NSModel`, `NSGeo.Geometry`.
- Fixed outlet variable name is `model`; expose via `outletName` (e.g., `floor_model`).
- `Print(...)` writes directly to `PrintLog` **without truncation** (325+ beam lines return cleanly in one call).
- `code` and `hostCode` compile into the same method body, so `hostCode` can read locals declared in `code`.

## 2. Canvas Model Only — Do Not Mutate YJK

Assigning `model = nsModel;` emits the `NSModel` to the canvas outlet cleanly.
Calling `NSYJKBuilder.*`, `UpdateYJKModel*`, or write APIs inside `ExecuteFunctionInYJK` mutates the open YJK project.
This skill stops at the canvas outlet by default; project push requires explicit separate workflow approval.

## 3. Build Sequence (Omitting Any Step Loses Slabs)

```csharp
var nsModel = new NSModel();
nsModel.BasePlane = Plane.WorldXY;   // Base plane
nsModel.ZeroPlane = Plane.WorldXY;   // Zero plane, must not be below BasePlane

var refPlane = Plane.WorldXY;
refPlane.OriginZ = H;                // Storey top elevation
var std = new NSStdFloor { Height = H, referencePlane = refPlane };

// Columns: vertical segments 0 -> H
nsModel.AddElement(new NSColumn(true) { Parent = std, Curve = new LineCurve(new Point3d(x, y, 0), new Point3d(x, y, H)), Section = sec });
// Beams: horizontal segments on plane H
nsModel.AddElement(new NSBeam { Parent = std, Curve = new LineCurve(new Point3d(x1, y1, H), new Point3d(x2, y2, H)), Section = sec });
// Slabs: provide an interior point + thickness; do not construct NSSlab directly
nsModel.AddElement(new NSSlabDetails { Parent = std, CenterPoint = new Point3d(x, y, H), Thickness = 120 });

int st = nsModel.ClassifyFloorByTower();          // 1 = success
if (st != 1) { throw new InvalidOperationException("classify " + st); }
nsModel = NSModel.SplitElements(nsModel);         // Must reassign return value
nsModel.GenerateSlabs();                          // Traces closed beam/wall loops
nsModel.GenerateFloorElements();                  // Call once at the end
```

`GenerateSlabs()` requires **closed loops**; gaps in the beam grid drop slabs (e.g., 119 slab seeds yielding 114 slabs due to unclosed openings/cantilever corners).

## 4. Nullable Reference Warnings Are Errors

Card compilation enables nullable analysis, treating `CS8602` (possible null dereference) and `CS8600` (null to non-nullable) as **build failures**, and disallows `!`:

```csharp
var lc = b.Curve as LineCurve;                 // Use var, not LineCurve lc = ... as ...
if (lc == null) { continue; }
Line ln = lc.Line;

RectangleSection bsec = secs[bkey];
if (bsec == null) { throw new InvalidOperationException("no section"); }
```

Null-check collections defensively as well (`nsModel.Elements` or `pair.Value.Slabs` may be null).

## 5. Host APIs Must Live Inside Lambdas

Reading the YJK model requires:

```csharp
UnsafeNativeFunctions.ExecuteFunctionInYJK(obj =>
{
    try { NSModel m = NSYJKReader.GetYJKModel(); ... }
    catch (System.Exception ex) { Print("READ_ERROR " + ex.Message); }
});
```

- `hostUsings` must pass full `using ...;` statements (not bare namespace names):
  `"using System;\nusing System.Globalization;\nusing PenguinNewCards.Utilities;\nusing NSFemBuilder.YJKBuilder;\n..."`.
- Intermediate `Action a = ...`, `new Action<object>(...)`, or method groups fail; pass the lambda inline as the argument.
- **`System.IO` is forbidden in `hostCode`** (`MCP_HOST_CALL_FORBIDDEN`). Use `Print(...)` to export host data, and perform file I/O in `code` or local Python.

## 6. Reading YJK Member Geometry & Sections

```csharp
var lc = b.Curve as LineCurve;
Line ln = lc.Line;                        // Line.FromX / FromY / ToX / ToY
var rs = b.Section as RectangleSection;   // Width / Height
```

`NSFrameSection` exposes only `ID`, `Material`, and `SectionType`; rectangular dimensions live on the derived `RectangleSection` type.

## 7. Card Lifecycle

- `placement="final"` keeps the card on canvas; `placement="none"` runs once without persisting.
- Name new cards using `"<Adjective> <Noun>"`; subsequent updates must pass `target=<GUID>` (`MCP_TARGET_INVALID` if passing a display name).
- Re-running identical card code to refresh CSV data can use `pretestPolicy="skip"` with a specific reason; first submission should run `pretest` first.

## 8. Side Effects of Reading YJK Models

`read_yjk_model` (`AllowNativeRefresh=true`) **saves the project** before reading, updating `.yjk`/`.yg`/`.ygt`/`.ymd` backups. Prefer read-only host cards like `assets/gama_dump_floor.cs` or inform the user beforehand.

## 9. Standard Floors vs. Natural Storeys

`list_std_floors` returns standard floors (name + height + `z`, where `z` is top elevation—e.g., standard floor 4 at `z=17400, h=4200` corresponds to natural storey 5 `13200–17400`). Filter by `std.referencePlane.OriginZ` rather than guessing from floor names.
