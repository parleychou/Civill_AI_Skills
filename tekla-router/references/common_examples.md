# Tekla Open API Pythonnet Creation & Modeling Patterns

Consult this guide before writing model creation or modification scripts. All snippets run inside the persistent Python runtime reusing `tekla`, `model`, and imported CLR namespaces.

## Pre-Modeling Rules

### Catalog Values vs API Contracts
- API documentation describes **how to call** methods; the active local Tekla Catalog defines **which profile/material/bolt strings exist**. Never hardcode or guess profile, steel grade, or bolt standard names.
- Validate environment catalog items against live Tekla before calling `Insert()`. If a requested profile is absent, query and report valid candidates instead of substituting silently.

### Return Checks, Batch Commits & Failure Rollback
- Always inspect boolean returns from `Insert()`, `Modify()`, `Delete()`, and `CommitChanges()`. Stop immediately and roll back if any step returns `False`.
- Batch all edits in a task before calling `model.CommitChanges()` once—never call `CommitChanges()` inside per-object creation loops. Re-query created entities via `model.SelectModelObject(identifier)` after commit to confirm coordinates, profiles, and materials.
- Track created objects in order; on mid-batch failure, delete inserted objects in reverse order and commit cleanup cleanly.

### Units
- Geometry coordinates and lengths use **millimeters (`mm`)**; verify non-length properties against active API signatures.

## Profile Selection Priority

All structural members assign sections via `part.Profile.ProfileString`:

1. **Library Standard Profiles (Preferred)**: Validate exact catalog names (e.g., `HEA300`, `IPE300`, `HM300x200`) with `LibraryProfileItem.Select(name)`.
2. **Parametric Profiles (Secondary)**: Never hand-assemble unverified strings like `HI400-200-8-12`. Populate `ParametricProfileItem.aProfileItemParameters` by `Symbol`, generate via `CreateProfileString()`, and verify with `SelectByProfileName()`.
3. **Arbitrary User Profiles**: Use only pre-existing validated profiles already present in the project's Profile Catalog.

```python
member.Profile.ProfileString = verified_profile_string
```

## Creating Beams, Columns & Braces (`Beam`)

Linear beams and columns both instantiate `Beam`. Columns **must** be constructed via `Beam(Beam.BeamTypeEnum.COLUMN)` because `Beam.Type` is read-only (default constructor creates `BEAM`). Diagonal straight braces also use `Beam(Beam.BeamTypeEnum.BEAM)` with differing end elevations.

```python
from Tekla.Structures.Catalogs import LibraryProfileItem, ParametricProfileItem
from Tekla.Structures.Geometry3d import Point
from Tekla.Structures.Model import Beam, TransformationPlane


def _required_catalog_value(label: str, value: str) -> str:
    checked = value.strip()
    if not checked:
        raise ValueError(f"{label} must be a verified non-empty value from the active Tekla Catalog")
    return checked


def _validated_profile_string(label: str, value: str) -> str:
    """Verify and return a canonical profile string recognized by the active environment."""
    checked = _required_catalog_value(label, value)

    library_item = LibraryProfileItem()
    if library_item.Select(checked):
        return str(library_item.ProfileName)

    parametric_item = ParametricProfileItem()
    if parametric_item.SelectByProfileName(checked):
        canonical = str(parametric_item.CreateProfileString()).strip()
        if canonical:
            return canonical

    raise ValueError(f"{label} {checked!r} does not exist in the active Tekla Profile Catalog")


def _insert_linear_member(label, name, member_type, start, end, profile, material):
    member = Beam(member_type)
    member.Name = name
    member.StartPoint = start
    member.EndPoint = end
    member.Profile.ProfileString = profile
    member.Material.MaterialString = material
    if not member.Insert():
        raise RuntimeError(f"Failed creating {label} {name!r}: Insert() returned False")
    return member


def _point_coordinates(point):
    return (float(point.X), float(point.Y), float(point.Z))


def create_beam_column_and_brace(
    beam_profile: str,
    column_profile: str,
    brace_profile: str,
    material: str,
):
    """Create B1, C1, and BR1 in global coordinates and verify after single commit."""
    if not model.GetConnectionStatus():
        raise RuntimeError("Tekla connection is not active")

    profiles = {
        "Beam": _validated_profile_string("Beam profile", beam_profile),
        "Column": _validated_profile_string("Column profile", column_profile),
        "Brace": _validated_profile_string("Brace profile", brace_profile),
    }
    checked_material = _required_catalog_value("Material", material)
    created = []

    try:
        handler = model.GetWorkPlaneHandler()
        previous_plane = handler.GetCurrentTransformationPlane()
        try:
            if not handler.SetCurrentTransformationPlane(TransformationPlane()):
                raise RuntimeError("Failed switching to global work plane")

            specs = [
                ("Beam", "B1", Beam.BeamTypeEnum.BEAM, Point(0.0, 0.0, 3000.0), Point(6000.0, 0.0, 3000.0), profiles["Beam"]),
                ("Column", "C1", Beam.BeamTypeEnum.COLUMN, Point(0.0, 0.0, 0.0), Point(0.0, 0.0, 3000.0), profiles["Column"]),
                ("Brace", "BR1", Beam.BeamTypeEnum.BEAM, Point(0.0, 0.0, 0.0), Point(6000.0, 0.0, 3000.0), profiles["Brace"]),
            ]

            for label, name, member_type, start, end, profile in specs:
                member = _insert_linear_member(label, name, member_type, start, end, profile, checked_material)
                created.append((label, name, member_type, start, end, member))

            if not model.CommitChanges():
                raise RuntimeError("CommitChanges() returned False after inserting members")

            verified = {}
            for label, name, member_type, start, end, member in created:
                reloaded = model.SelectModelObject(member.Identifier)
                if reloaded is None or not isinstance(reloaded, Beam):
                    raise RuntimeError(f"Failed reloading {label} {name!r} by Identifier")
                if reloaded.Type != member_type:
                    raise RuntimeError(f"{label} {name!r} type mismatch: actual={reloaded.Type}")
                if str(reloaded.Name) != name:
                    raise RuntimeError(f"{label} {name!r} name mismatch: actual={str(reloaded.Name)!r}")
                if _point_coordinates(reloaded.StartPoint) != _point_coordinates(start):
                    raise RuntimeError(f"{label} {name!r} start point mismatch")
                if _point_coordinates(reloaded.EndPoint) != _point_coordinates(end):
                    raise RuntimeError(f"{label} {name!r} end point mismatch")
                actual_profile = str(reloaded.Profile.ProfileString).strip()
                if actual_profile.casefold() != profile.casefold():
                    raise RuntimeError(f"{label} {name!r} profile mismatch: actual={actual_profile!r}")
                actual_material = str(reloaded.Material.MaterialString).strip()
                if actual_material.casefold() != checked_material.casefold():
                    raise RuntimeError(f"{label} {name!r} material mismatch: actual={actual_material!r}")
                verified[label] = reloaded
        finally:
            if not handler.SetCurrentTransformationPlane(previous_plane):
                raise RuntimeError("Failed restoring previous work plane")

        return verified
    except Exception as task_error:
        cleanup_failures = []
        for label, name, _mt, _s, _e, member in reversed(created):
            try:
                if not member.Delete():
                    cleanup_failures.append(f"{label} {name}: Delete() returned False")
            except Exception as cleanup_error:
                cleanup_failures.append(f"{label} {name}: {cleanup_error}")
        cleanup_commit_ok = bool(model.CommitChanges()) if created else True
        if cleanup_failures or not cleanup_commit_ok:
            raise RuntimeError(
                f"Task failed with incomplete rollback: delete_failures={cleanup_failures}, commit_ok={cleanup_commit_ok}"
            ) from task_error
        raise
```

Use `PolyBeam` for bent/multi-segment braces, and always configure `Position` + verify rendered solid geometry when flange orientation or eccentricity matters.

## Steel Plates (`ContourPlate`)

Use `ContourPlate` + `ContourPoint` vertices for gussets, end plates, base plates, and stiffeners (profile format `"PL<thickness>"`, e.g. `"PL16"`):

```python
from Tekla.Structures.Geometry3d import Point
from Tekla.Structures.Model import Chamfer, ContourPlate, ContourPoint, Position


def create_contour_plate(points_xyz, thickness_mm: float, material: str, name: str = "PLATE"):
    plate = ContourPlate()
    plate.Name = name
    plate.Profile.ProfileString = f"PL{thickness_mm:g}"
    plate.Material.MaterialString = material
    plate.Position.Depth = Position.DepthEnum.MIDDLE
    for x, y, z in points_xyz:
        plate.AddContourPoint(ContourPoint(Point(float(x), float(y), float(z)), Chamfer()))
    if not plate.Insert():
        raise RuntimeError(f"Failed creating plate {name!r}: Insert() returned False")
    return plate
```

## Bolt Arrays (`BoltArray`)

Attach bolt groups connecting `PartToBoltTo` and `PartToBeBolted`:

```python
from Tekla.Structures.Geometry3d import Point
from Tekla.Structures.Model import BoltArray, BoltGroup, Position


def create_bolt_array(primary_part, secondary_part, first_pt, second_pt, dx_list, dy_list, bolt_size=20.0, standard="8.8XOX"):
    bolts = BoltArray()
    bolts.PartToBoltTo = primary_part
    bolts.PartToBeBolted = secondary_part
    bolts.FirstPosition = Point(float(first_pt[0]), float(first_pt[1]), float(first_pt[2]))
    bolts.SecondPosition = Point(float(second_pt[0]), float(second_pt[1]), float(second_pt[2]))
    bolts.BoltSize = float(bolt_size)
    bolts.BoltStandard = standard
    bolts.BoltType = BoltGroup.BoltTypeEnum.BOLT_TYPE_WORKSHOP
    bolts.Position.Rotation = Position.RotationEnum.TOP
    for dx in dx_list:
        bolts.AddBoltDistX(float(dx))
    for dy in dy_list:
        bolts.AddBoltDistY(float(dy))
    if not bolts.Insert():
        raise RuntimeError("BoltArray Insert() returned False")
    return bolts
```

## Welds (`Weld`)

Connect shop assemblies or field splices between primary and secondary parts:

```python
from Tekla.Structures.Model import Weld


def create_shop_weld(main_part, secondary_part, size_above=6.0, size_below=6.0, weld_type=Weld.WeldTypeEnum.WELD_TYPE_FILLET):
    weld = Weld()
    weld.MainObject = main_part
    weld.SecondaryObject = secondary_part
    weld.TypeAbove = weld_type
    weld.TypeBelow = weld_type
    weld.SizeAbove = float(size_above)
    weld.SizeBelow = float(size_below)
    weld.AroundWeld = False
    weld.ShopWeld = True  # True = shop weld, False = site weld
    if not weld.Insert():
        raise RuntimeError("Weld Insert() returned False")
    return weld
```

## Fittings & Cut Planes (`Fitting` & `CutPlane`)

Trim member ends flush against a skewed or orthogonal plane via `Fitting`:

```python
from Tekla.Structures.Geometry3d import Point, Vector
from Tekla.Structures.Model import Fitting, Plane


def fit_member_end(part, plane_origin, axis_x=(1000.0, 0.0, 0.0), axis_y=(0.0, 1000.0, 0.0)):
    fitting = Fitting()
    fitting.Father = part
    cut_plane = Plane()
    cut_plane.Origin = Point(float(plane_origin[0]), float(plane_origin[1]), float(plane_origin[2]))
    cut_plane.AxisX = Vector(float(axis_x[0]), float(axis_x[1]), float(axis_x[2]))
    cut_plane.AxisY = Vector(float(axis_y[0]), float(axis_y[1]), float(axis_y[2]))
    fitting.Plane = cut_plane
    if not fitting.Insert():
        raise RuntimeError("Fitting Insert() returned False")
    return fitting
```
