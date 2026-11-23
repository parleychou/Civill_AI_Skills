# Abaqus Boundary Conditions Reference

## BC Types

| Constraint Type | Abaqus BC | Typical Application |
|---|---|---|
| Fully Fixed | `ENCASTRE` (U1=U2=U3=UR1=UR2=UR3=0) | Welded bases, rigid walls |
| Pinned / Simply Supported | `DisplacementBC` (restrain translations, release applicable rotations) | Beam/shell ends; solid supports must match real bearing kinematics |
| Roller Support | `DisplacementBC` (selected DOFs = 0) | Supports permitting thermal expansion or sliding |
| Symmetry Plane X | `XSYMM` (U1=UR2=UR3=0) | Plane of symmetry normal to X |
| Symmetry Plane Y | `YSYMM` (U2=UR1=UR3=0) | Plane of symmetry normal to Y |
| Symmetry Plane Z | `ZSYMM` (U3=UR1=UR2=0) | Plane of symmetry normal to Z |
| Antisymmetry Plane X | `XASYMM` (U2=U3=UR1=0) | Plane of antisymmetry normal to X |
| Custom | `DisplacementBC` (specify u1, u2, u3, ur1, ur2, ur3) | General prescribed restraints or motions |

## Decision Flow

```text
User Intent              -> BC Choice
---------------------------------------------------------------------
"fixed"                  -> ENCASTRE
"pinned / simply supp."  -> DisplacementBC, U1=U2=U3=0
"roller / sliding"       -> DisplacementBC, selective DOFs = 0
"use symmetry"           -> XSYMM / YSYMM / ZSYMM
"antisymmetry"           -> XASYMM / YASYMM / ZASYMM
"prescribed disp."       -> DisplacementBC with nonzero values
```

## Preventing Rigid-Body Motion

Unless the target is intentionally unconstrained (e.g., free-free modal), static BCs must suppress all 6 global rigid-body modes (3 translations, 3 rotations). Do not rely on "a few constrained points" alone:

- **3D continuum elements** generally carry translational DOFs only, so spatial distribution of restrained nodes determines whether rigid rotation remains unconstrained.
- **Shell/beam elements** carry rotational DOFs that should be restrained or released according to real pinned, clamped, or symmetry behavior.
- **Modal analysis** permits intentional free-free models where near-0 Hz rigid-body modes are expected.

## Abaqus Python API Patterns

### Fixed End (`ENCASTRE`)

```python
from abaqus import mdb
from abaqusConstants import *

model = mdb.models['Model-1']
assembly = model.rootAssembly

# Assumes Set 'FixedFace' already exists in rootAssembly
model.EncastreBC(
    name='Fixed',
    createStepName='Initial',
    region=assembly.sets['FixedFace'],
)
```

### Pinned Support (`DisplacementBC`)

```python
# Use beam/shell end nodes, vertices, or reference points; do not blindly apply to solid faces.
model.DisplacementBC(
    name='Pinned',
    createStepName='Initial',
    region=assembly.sets['SupportPoint'],
    u1=0.0, u2=0.0, u3=0.0,
    ur1=UNSET, ur2=UNSET, ur3=UNSET,
)
```

### Symmetry Plane

```python
model.XsymmBC(
    name='SymX',
    createStepName='Initial',
    region=assembly.sets['SymFace'],
)
```

### Roller Support

```python
model.DisplacementBC(
    name='Roller',
    createStepName='Initial',
    region=assembly.sets['RollerSupport'],
    u1=UNSET, u2=0.0, u3=UNSET,  # Restrain Y only
    ur1=UNSET, ur2=UNSET, ur3=UNSET,
)
```

### Prescribed Displacement

```python
model.DisplacementBC(
    name='PrescribedDisp',
    createStepName='LoadStep',
    region=assembly.sets['LoadPoint'],
    u1=0.0, u2=-5.0, u3=0.0,  # -5 mm in Y direction
)
```

## Verification Checklist

- [ ] Structure is fully restrained (no rigid-body modes)
- [ ] Constrained faces/points use named Sets (not raw `findAt` coordinates)
- [ ] Symmetry / antisymmetry conditions match geometry and loading
- [ ] `createStepName` is accurate (supports usually defined in `Initial`)
