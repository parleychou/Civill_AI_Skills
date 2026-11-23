# Abaqus Geometry Modeling Reference

## Creation Methods

| Method | Best Suited For |
|---|---|
| In-Abaqus 2D sketch + extrude | Simple prisms, plates, beams |
| In-Abaqus 2D sketch + revolve | Axisymmetric bodies |
| Import CAD files (STEP/IGES) | Complex external geometry |

## Abaqus Python API

### Method A: Sketch + Extrude

```python
from abaqus import mdb
from abaqusConstants import *

model_name = 'Geometry-Example'
if model_name in mdb.models:
    raise ValueError('Model already exists; refusing to overwrite: %s' % model_name)
model = mdb.Model(name=model_name)

# Sketch
sketch = model.ConstrainedSketch(name='Profile', sheetSize=200.0)
sketch.rectangle(point1=(0.0, 0.0), point2=(10.0, 10.0))

# Part
part = model.Part(name='Block', dimensionality=THREE_D, type=DEFORMABLE_BODY)

# Extrude
part.BaseSolidExtrude(sketch=sketch, depth=100.0)
```

### Common Sketch Shapes

```python
# Rectangle
sketch.rectangle(point1=(0, 0), point2=(10, 10))

# Circle
sketch.CircleByCenterPerimeter(center=(50, 50), point1=(50, 60))

# Line
sketch.Line(point1=(0, 0), point2=(100, 0))

# Arc
sketch.ArcByCenterEnds(
    center=(50, 0), point1=(0, 0), point2=(100, 0),
    direction=COUNTERCLOCKWISE,
)
```

### Method B: Import CAD

```python
step_file = r'D:\path\to\model.step'
geometry = mdb.openStep(fileName=step_file, scale=1.0)
part = model.PartFromGeometryFile(
    name='ImportedPart',
    geometryFile=geometry,      # Must be the AcisFile object returned by openStep/openIges
    combine=False,
    dimensionality=THREE_D,
    type=DEFORMABLE_BODY,
)
```

### Named Sets (Critical!)

```python
# Face set — for BCs, loads, shell/skin sections
part.Set(faces=part.faces[0:1], name='TopFace')

# Edge set — for seeding, edge BCs
part.Set(edges=part.edges[0:1], name='Edge')

# Cell set — for solid section assignments
part.Set(cells=part.cells, name='AllCells')

# Select via bounding box (more stable than coordinate findAt)
faces = part.faces.getByBoundingBox(
    xMin=0.0, yMin=0.0, zMin=0.0,
    xMax=100.0, yMax=10.0, zMax=10.0,
)
if not faces:
    raise ValueError('FrontFace selection is empty')
part.Set(faces=faces, name='FrontFace')
```

### Surfaces (for Contact, Pressure, Convection)

```python
# Create Surface from an existing named Set
part.Surface(side1Faces=part.sets['TopFace'].faces, name='TopSurface')
```

## Named Sets vs. Coordinate Picking

```python
# Preferred: named Set (resilient across geometric tweaks)
part.Set(
    faces=part.faces.getByBoundingBox(xMin, yMin, zMin, xMax, yMax, zMax),
    name='Top',
)

# Avoid: hardcoded coordinates (fragile if dimensions change)
face = part.faces.findAt(((100.0, 50.0, 0.0),))
```

## Verification Checklist

- [ ] Named Sets created immediately after Part creation
- [ ] Regions selected via `getByBoundingBox` or topological filtering instead of hardcoded `findAt`
- [ ] Unit scaling checked on CAD import (e.g., meter-unit STEP files scaled to mm if required)
- [ ] `PartFromGeometryFile.geometryFile` uses the `AcisFile` returned by `mdb.openStep`/`openIges`, not a file path string
- [ ] Return any needed confirmation metadata directly in the minimal `result` payload of the same script rather than launching an unnecessary extra read-only round trip after a successful write
