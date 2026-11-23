# Tekla Official Component & Connection Workflow

Use this reference when instantiating installed Tekla system or custom components (**Connection**, **Detail**, **Component**, **Seam**). This workflow automates selection, input wiring, attribute loading, insertion, and post-commit acceptance verification—never substituting for structural connection engineering judgment.

## Core Principles

Before inserting any component, obtain all three verified inputs:
1. **Active Release API Docs**: Confirm exact classes, members, and calling sequences via `scripts/query_detail.py`.
2. **Active Tekla Component Catalog**: Confirm component existence and exact `Name`, `Number`, and `Type`.
3. **Project Attribute Presets**: Confirm valid attribute file names and internal attribute keys.

Never guess component numbers, UI labels, or attribute keys from screenshots or older releases.

## Component Hierarchy

```text
BaseComponent
├── Connection   Primary part + 1..N secondary parts (e.g., beam-column moment/shear connections)
├── Detail       Primary part + reference point (e.g., column base plates, stiffeners)
├── Component    ComponentInput (e.g., general macros, rebar detailing tools)
└── Seam         Primary + secondary + start/end or polygon boundaries (edge connections)
```

Shared insertion sequence:
```text
Resolve Name/Number -> LoadAttributesFromFile -> Override via SetAttribute
  -> Set Inputs & Orientation -> Insert -> CommitChanges -> Re-Query & Inspect Children
```

## Discovering Components in the Active Catalog

```python
from Tekla.Structures.Catalogs import CatalogHandler


def find_components(query="", component_type=None, limit=50):
    catalog = CatalogHandler()
    if not catalog.GetConnectionStatus():
        raise RuntimeError("Unable to connect to Tekla component catalog")

    needle = query.strip().casefold()
    wanted = component_type.strip().upper() if component_type else ""
    items, result = catalog.GetComponentItems(), []

    while items.MoveNext():
        item = items.Current
        row = {
            "ui_name": str(item.UIName or "").strip(),
            "name": str(item.Name or "").strip(),
            "number": int(item.Number),
            "type": str(item.Type).strip().upper(),
            "attribute_extension": str(item.AttributeFileExtension or "").strip(),
        }
        text = f"{row['ui_name']} {row['name']} {row['number']}".casefold()
        if needle and needle not in text:
            continue
        if wanted and row["type"] != wanted:
            continue
        result.append(row)
        if limit and len(result) >= limit:
            break

    return result
```

Stop on zero matches; present unambiguous candidates to the user if multiple catalog items could alter the structural detail.

## Routing by `ComponentItem.Type`

| `ComponentItem.Type` | Model API Class | Required Inputs |
|---|---|---|
| `CONNECTION` | `Model.Connection` | Primary part + one or more secondary parts |
| `DETAIL` | `Model.Detail` | Primary part + reference point |
| `COMPONENT` | `Model.Component` | `ComponentInput` (objects/points/polygons) |
| `SEAM` | `Model.Seam` | Primary/secondary parts + start/end points or input polygon |
| `CUSTOM_PART` | `Model.CustomPart` | Per custom part definition |

Use `UIName` only for display/searching—always construct objects using the internal `Name`, `Number`, and `Type`.

## Official Call Patterns (Illustrative C# Order)

> Component numbers and attribute keys below illustrate API structure from Tekla 2026 examples only; substitute values verified from your project's catalog and presets.

### `Connection`: Beam-to-Column Joint

```csharp
Connection c = new Connection
{
    Name = "End Plate",
    Number = 144,
    UpVector = new Vector(0, 0, 1000),
    PositionType = PositionTypeEnum.COLLISION_PLANE,
    AutoDirectionType = AutoDirectionTypeEnum.AUTODIR_FROM_ATTRIBUTE_FILE
};

c.LoadAttributesFromFile("standard");
c.SetPrimaryObject(column);
c.SetSecondaryObject(beam);      // Use SetSecondaryObjects() for multiple secondaries
c.SetAttribute("e1", 10.0);
c.SetAttribute("e2", 10.0);
bool ok = c.Insert();
```

### `Detail`: Column Base or Member End Detail

```csharp
Detail d = new Detail
{
    Name = "End Plate Detail",
    Number = 1002,
    PositionType = PositionTypeEnum.MIDDLE_PLANE,
    AutoDirectionType = AutoDirectionTypeEnum.AUTODIR_DETAIL,
    DetailType = DetailTypeEnum.END
};

d.LoadAttributesFromFile("standard");
d.SetPrimaryObject(column);
d.SetReferencePoint(referencePoint);
bool ok = d.Insert();
```

### `Component`: General Macro / Reinforcement

```csharp
ComponentInput input = new ComponentInput();
input.AddInputObject(beam);

Component c = new Component
{
    Name = "Beam Reinforcement",
    Number = 30000063
};

c.SetComponentInput(input);
c.LoadAttributesFromFile("standard");
c.SetAttribute("side_bar_space", 333.0);
bool ok = c.Insert();
```

### `Seam`: Edge-to-Edge Connection

```csharp
Seam s = new Seam
{
    Name = catalogName,
    Number = catalogNumber,
    AutoDirectionType = AutoDirectionTypeEnum.AUTODIR_BASIC,
    AutoPosition = true
};

s.LoadAttributesFromFile("standard");
s.SetPrimaryObject(mainPart);
s.SetSecondaryObject(secondaryPart);
s.SetInputPositions(startPoint, endPoint);  // Or SetInputPolygon() for complex seams
bool ok = s.Insert();
```

## Attribute Preset Governance

- Prefer loading verified project preset files via `component.LoadAttributesFromFile("project_component_preset")`.
- Only pass verified internal attribute keys to `SetAttribute()` (UI dialog text labels and guessed keys are invalid evidence).
- When no preset exists and overrides materially change detailing capacity, confirm parameters with the user before modifying the model.

## Single-Target Execution Loop & Acceptance

Test on one representative joint first before batching:
1. Query catalog to lock unique component and `Type`.
2. Instantiate matching API class (`Connection`/`Detail`/`Component`/`Seam`).
3. Load verified attribute preset (`standard` or project preset).
4. Wire primary, secondary, reference point, or `ComponentInput`, plus up-vector/positioning.
5. Check all boolean returns, call `Insert()`, then call `CommitChanges()`.
6. Re-query the inserted component and inspect child plates, bolts, welds, and cuts:
   - Confirm non-zero generated child elements, sensible dimensions, flush bearing contact vs required clearances, and valid bolt/weld part associations.
7. Scale to remaining joints only after passing verification.

## Failure Diagnostics & Return Schema

If insertion or child inspection fails, verify in order: (1) catalog presence, (2) `Type` alignment, (3) valid input object types/locations, (4) `UpVector` & local orientation, (5) preset/attribute keys, (6) rollback of partial objects created in the failing run.

Standard structured return summary:

```json
{
  "success": true,
  "component_id": 123456,
  "type": "CONNECTION",
  "name": "End plate",
  "number": 144,
  "primary_guid": "...",
  "secondary_guids": ["..."],
  "warnings": []
}
```
