# Abaqus Static Analysis Complete Workflow

## Workflow Overview

```text
1. Geometry -> 2. Material + Section -> 3. Assembly -> 4. Step -> 5. BCs + Loads -> 6. Mesh -> 7. Submit & Return -> 8. Check Status -> 9. Post-Process
```

## Step-by-Step Guide

### 1. Geometry Modeling

```python
from abaqus import mdb
from abaqusConstants import *

model_name = 'Static-Example'
job_name = 'Static-Job'
if model_name in mdb.models or job_name in mdb.jobs:
    raise ValueError('Example model or job already exists; refusing to overwrite')

model = mdb.Model(name=model_name)

# Method A: Create inside Abaqus
sketch = model.ConstrainedSketch(name='BeamProfile', sheetSize=200.0)
sketch.rectangle(point1=(0.0, 0.0), point2=(10.0, 10.0))
part = model.Part(name='Block', dimensionality=THREE_D, type=DEFORMABLE_BODY)
part.BaseSolidExtrude(sketch=sketch, depth=100.0)

# Extruded along Z; create matching sets/surfaces for section, fixed end, and loaded face.
tol = 1.0e-6
part.Set(cells=part.cells, name='AllCells')
fixed_faces = part.faces.getByBoundingBox(
    xMin=-tol, yMin=-tol, zMin=-tol,
    xMax=10.0 + tol, yMax=10.0 + tol, zMax=tol,
)
loaded_faces = part.faces.getByBoundingBox(
    xMin=-tol, yMin=-tol, zMin=100.0 - tol,
    xMax=10.0 + tol, yMax=10.0 + tol, zMax=100.0 + tol,
)
if len(fixed_faces) != 1 or len(loaded_faces) != 1:
    raise ValueError('End face selection failed')
part.Set(faces=fixed_faces, name='FixedEnd')
part.Surface(side1Faces=loaded_faces, name='LoadSurface')

# Method B: Import CAD (STEP/IGES)
# geometry = mdb.openStep(fileName=r'D:\model.step', scale=1.0)
# part = model.PartFromGeometryFile(
#     name='Imported', geometryFile=geometry,
#     combine=False, dimensionality=THREE_D, type=DEFORMABLE_BODY)
```

### 2. Material + Section

```python
# Material
mat = model.Material(name='Steel')
mat.Elastic(table=((210000.0, 0.3),))

# Section
model.HomogeneousSolidSection(name='BeamSection', material='Steel')

# Solid sections must be assigned to cell Sets, never raw face Sets.
part.SectionAssignment(
    region=part.sets['AllCells'],
    sectionName='BeamSection',
)
```

### 3. Assembly

```python
assembly = model.rootAssembly
instance = assembly.Instance(name='Block-1', part=part, dependent=ON)
```

### 4. Step

```python
model.StaticStep(
    name='LoadStep',
    previous='Initial',
    nlgeom=OFF,
    timePeriod=1.0,
    initialInc=0.1,
    maxNumInc=100,
)
```

### 5. BCs + Loads

```python
# Fix Z=0 end face
model.EncastreBC(
    name='FixLeft',
    createStepName='Initial',
    region=instance.sets['FixedEnd'],
)

# Apply 1 MPa inward pressure at Z=100 end face
model.Pressure(
    name='EndPressure',
    createStepName='LoadStep',
    region=instance.surfaces['LoadSurface'],
    magnitude=1.0,
)
```

### 6. Mesh

```python
from mesh import ElemType

part.seedPart(size=5.0)
part.setMeshControls(
    regions=part.cells,
    elemShape=HEX,
    technique=STRUCTURED,
)
part.setElementType(
    regions=(part.cells,),
    elemTypes=(ElemType(elemCode=C3D8R, elemLibrary=STANDARD),),
)
part.generateMesh()
```

### 7. Submit and Return Immediately

```python
import os

job = mdb.Job(name=job_name, model=model_name)
job.submit()
result = {
    'job_name': job_name,
    'status': str(job.status),
    'odb_path': os.path.abspath(job_name + '.odb'),
}
```

Stop here and return control immediately. Never call `waitForCompletion()`, auto-poll, or loop status checks in the same call.

### 8. Subsequent Independent Call: Single Status Check

```python
from abaqus import mdb
from abaqusConstants import COMPLETED

job_name = 'Static-Job'
if job_name not in mdb.jobs:
    raise KeyError('Job does not exist in active CAE session: %s' % job_name)
job = mdb.jobs[job_name]
result = {
    'job_name': job_name,
    'status': str(job.status),
    'ready': job.status == COMPLETED,
}
```

If status is not `COMPLETED`, report current status and stop rather than blocking or polling in a loop. Always pass the same `workspace_dir` used at submission.

### 9. Subsequent Independent Call: Extract ODB After Completion

```python
from abaqus import mdb
from abaqusConstants import COMPLETED
from odbAccess import openOdb
import os

job_name = 'Static-Job'
odb_path = os.path.abspath(job_name + '.odb')  # Same workspace_dir used at submission
job = mdb.jobs[job_name]
if job.status != COMPLETED:
    result = {'job_name': job_name, 'status': str(job.status), 'ready': False}
else:
    odb = openOdb(odb_path, readOnly=True)
    try:
        last_frame = odb.steps['LoadStep'].frames[-1]
        disp = last_frame.fieldOutputs['U']
        stress = last_frame.fieldOutputs['S']
        result = {
            'job_name': job_name,
            'status': str(job.status),
            'ready': True,
            'max_displacement': max(v.magnitude for v in disp.values),
            'max_vonMises': max(v.mises for v in stress.values),
        }
    finally:
        odb.close()
```

## Verification Checklist

- [ ] Material properties match consistent units (`mm-N-MPa`)
- [ ] Constraints eliminate all 6 rigid-body modes
- [ ] Loads applied to correct regions and coordinate directions
- [ ] Mesh density sufficient (at least 2 element layers across bending thickness)
- [ ] Step is `StaticStep` (not dynamic)
- [ ] Unique job name used
