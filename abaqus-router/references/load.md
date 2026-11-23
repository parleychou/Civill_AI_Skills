# Abaqus Loads Reference

## Load Type Selection

| Load Type | Abaqus Class | Typical Target |
|---|---|---|
| Concentrated Force | `ConcentratedForce` | Nodes, vertices, or reference points with translational DOFs |
| Pressure | `Pressure` | Distributed surface load normal to faces |
| Gravity | `Gravity` | Self-weight body acceleration |
| Prescribed Displacement | Use `DisplacementBC` | Enforced nonzero displacement boundary |
| Moment | `Moment` | Bending/torsional moments at nodes or reference points |
| Shell Edge Load | `ShellEdgeLoad` | Distributed load along shell edges |
| Body Force | `BodyForce` | Volumetric loads (e.g., centrifugal / distributed body force) |
| Temperature Field | `Temperature` | Thermal predefined field |

## Abaqus Python API

### Concentrated Force

```python
# LoadPoint must reference nodes, vertices, or reference points—not raw solid faces.
model.ConcentratedForce(
    name='Force',
    createStepName='LoadStep',
    region=assembly.sets['LoadPoint'],
    cf1=0.0, cf2=-100.0, cf3=0.0,  # -100 N in Y
)
```

### Pressure

```python
model.Pressure(
    name='Pressure',
    createStepName='LoadStep',
    region=assembly.surfaces['TopSurface'],
    magnitude=1.0,  # 1 MPa
)
```

### Gravity

```python
model.Gravity(
    name='Gravity',
    createStepName='LoadStep',
    region=assembly.sets['All'],
    comp2=-9810.0,  # Gravity acceleration in Y (mm/s^2)
)
```

### Prescribed Displacement

```python
model.DisplacementBC(
    name='Disp',
    createStepName='LoadStep',
    region=assembly.sets['Top'],
    u1=0.0, u2=-5.0, u3=0.0,  # -5 mm downward in Y
    ur1=UNSET, ur2=UNSET, ur3=UNSET,
)
```

## Sign Convention (Right-Handed Coordinates)

- Positive X -> `cf1 > 0`
- Positive Y -> `cf2 > 0` (typically upward)
- Positive Z -> `cf3 > 0`

## Key Precautions

1. **Apply force, pressure, and gravity loads in an analysis step**; prescribed displacement is a BC and may originate in `Initial` or a downstream step depending on load history.
2. **Use named Sets/Surfaces**: `assembly.sets['LoadPoint']` instead of coordinate `findAt`.
3. **Gravity requires material density**: in `N-mm-s-tonne`, `g = 9810 mm/s^2`.
4. **Positive Pressure points inward** (compression onto the surface).
5. **Do not apply `ConcentratedForce` directly to a solid face** to fake total resultant force: use `Pressure`/`SurfaceTraction`, or couple a reference point to the face via constraint.
