# Linear & Nonlinear Static Simulation Workflow

Standard static simulations progress through three decoupled milestones: **Build & Validate Model -> Submit Solver asynchronously -> Poll Status / Inspect ODB in a follow-up turn**.

```text
Geometry & Sets -> Material & Section -> Assembly Instance -> StaticStep
  -> Boundary Conditions & Loads -> Structured/Free Mesh -> Async Job Submit
  -> (Separate Turn) Job Completion Check -> (Separate Turn) Field Extraction
```

## Milestone 1: Model Construction

Validate uniqueness before mutating `mdb.models` or `mdb.jobs` so pre-existing work is never overwritten silently.

```python
from abaqus import mdb
from abaqusConstants import *
from mesh import ElemType

MODEL_ID = 'Cantilever-Static'
JOB_ID = 'Cantilever-Job'
if MODEL_ID in mdb.models or JOB_ID in mdb.jobs:
    raise RuntimeError('Refusing to overwrite existing model or job in MDB')

mdl = mdb.Model(name=MODEL_ID)

# 1. Parametric solid extrusion (or import via mdb.openStep / PartFromGeometryFile)
sk = mdl.ConstrainedSketch(name='CrossSection', sheetSize=200.0)
sk.rectangle(point1=(0.0, 0.0), point2=(10.0, 10.0))
bar = mdl.Part(name='Bar', dimensionality=THREE_D, type=DEFORMABLE_BODY)
bar.BaseSolidExtrude(sketch=sk, depth=100.0)

eps = 1.0e-6
bar.Set(cells=bar.cells, name='SolidDomain')
base_faces = bar.faces.getByBoundingBox(
    xMin=-eps, yMin=-eps, zMin=-eps, xMax=10.0 + eps, yMax=10.0 + eps, zMax=eps
)
tip_faces = bar.faces.getByBoundingBox(
    xMin=-eps, yMin=-eps, zMin=100.0 - eps, xMax=10.0 + eps, yMax=10.0 + eps, zMax=100.0 + eps
)
if len(base_faces) != 1 or len(tip_faces) != 1:
    raise RuntimeError('Expected unique end faces via bounding box')
bar.Set(faces=base_faces, name='ClampedRoot')
bar.Surface(side1Faces=tip_faces, name='TipTractionFace')

# 2. Consistent material units (mm-N-MPa) and solid section assignment onto cells
steel = mdl.Material(name='CarbonSteel')
steel.Elastic(table=((210000.0, 0.3),))
mdl.HomogeneousSolidSection(name='BarSolidSec', material='CarbonSteel')
bar.SectionAssignment(region=bar.sets['SolidDomain'], sectionName='BarSolidSec')

# 3. Assembly instance and static analysis step
asm = mdl.rootAssembly
inst = asm.Instance(name='Bar-1', part=bar, dependent=ON)
mdl.StaticStep(
    name='AxialLoad',
    previous='Initial',
    nlgeom=OFF,
    timePeriod=1.0,
    initialInc=0.1,
    maxNumInc=100,
)

# 4. Clamped root BC and tip compressive pressure
mdl.EncastreBC(name='RootFix', createStepName='Initial', region=inst.sets['ClampedRoot'])
mdl.Pressure(name='TipComp', createStepName='AxialLoad', region=inst.surfaces['TipTractionFace'], magnitude=1.0)

# 5. Structured hexahedral mesh
bar.seedPart(size=5.0)
bar.setMeshControls(regions=bar.cells, elemShape=HEX, technique=STRUCTURED)
bar.setElementType(regions=(bar.cells,), elemTypes=(ElemType(elemCode=C3D8R, elemLibrary=STANDARD),))
bar.generateMesh()
```

## Milestone 2: Asynchronous Solver Launch

Submit without blocking inside CAE (`waitForCompletion()` must not be invoked):

```python
import os

job = mdb.Job(name=JOB_ID, model=MODEL_ID)
job.submit()
result = {'job_name': JOB_ID, 'status': str(job.status), 'odb_path': os.path.abspath(JOB_ID + '.odb')}
```

## Milestone 3 (Follow-Up Turn): Non-Blocking Status Check

Query job completion using the exact `workspace_dir` from submission:

```python
from abaqus import mdb
from abaqusConstants import COMPLETED

if JOB_ID not in mdb.jobs:
    raise KeyError('Job missing from CAE session: %s' % JOB_ID)
job = mdb.jobs[JOB_ID]
result = {'job_name': JOB_ID, 'status': str(job.status), 'ready': job.status == COMPLETED}
```

## Milestone 4 (After `COMPLETED`): Read-Only ODB Extraction

```python
import os
from abaqus import mdb
from abaqusConstants import COMPLETED
from odbAccess import openOdb

if mdb.jobs[JOB_ID].status != COMPLETED:
    result = {'job_name': JOB_ID, 'ready': False, 'status': str(mdb.jobs[JOB_ID].status)}
else:
    odb = openOdb(os.path.abspath(JOB_ID + '.odb'), readOnly=True)
    try:
        final_fr = odb.steps['AxialLoad'].frames[-1]
        u_vals = final_fr.fieldOutputs['U'].values
        s_vals = final_fr.fieldOutputs['S'].values
        result = {
            'job_name': JOB_ID,
            'ready': True,
            'max_displacement': max(v.magnitude for v in u_vals),
            'max_vonMises': max(v.mises for v in s_vals),
        }
    finally:
        odb.close()
```

## Pre-Submission Review Gates

- Confirm unit consistency (`mm / N / MPa / tonne / s`) across modulus, dimensions, and loads.
- Eliminate all six rigid-body DOFs (or justify inertia relief explicitly).
- Verify boundary conditions and surface normals point in the physical load direction.
- Confirm through-thickness element resolution (at least two elements across bending thickness).
- Confirm `StaticStep` is active and job name is unique in the working directory.
