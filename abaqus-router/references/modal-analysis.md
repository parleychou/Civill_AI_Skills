# Natural Frequency & Mode-Shape Analysis Workflow

Eigenvalue extraction determines structural natural frequencies and mode shapes without static external loading.

## Static vs. Modal Setup Requirements

| Parameter | Linear / Nonlinear Static | Frequency Extraction (Modal) |
|---|---|---|
| Constitutive Inputs | Stiffness (`E`, `nu`) | Stiffness (`E`, `nu`) plus **mass density `rho`** |
| External Loads | Required excitation | **Omitted** (modes are load-free system eigensolutions) |
| Restraints | Must arrest rigid motion | Explicitly declared as `free_free` or `constrained` |
| Solver Step | `StaticStep` | **`FrequencyStep`** |
| Outputs | Displacements, reactions, stresses | Eigenfrequencies and normalized mode shape vectors `U` |

## Model Setup Highlights

Define density strictly via nested sequence tuples in consistent mass units (e.g., `7.85e-9` tonne/mm^3 for steel in `mm-N-MPa`):

```python
steel = mdl.Material(name='Steel')
steel.Elastic(table=((210000.0, 0.3),))
steel.Density(table=((7.85e-9,),))

mdl.FrequencyStep(
    name='EigenModes',
    previous='Initial',
    numEigen=10,
    eigensolver=LANCZOS,
)
```

For constrained modal frequencies, attach supports (`EncastreBC` / `DisplacementBC`) before or at `Initial`; for free-free modes, leave unrestrained and expect ~6 near-zero rigid-body modes (`~0 Hz`). Check eigenfrequency convergence across at least two mesh refinements rather than assuming coarse meshes suffice.

## Async Submission, Status Check, and Frequency Extraction

Submit asynchronously (`job.submit()`, no `waitForCompletion()`), check `job.status == COMPLETED` in a later turn, and read eigenmodes safely from the read-only ODB:

```python
import os
from abaqus import mdb
from abaqusConstants import COMPLETED
from odbAccess import openOdb

JOB_ID = 'ModalRun'
if mdb.jobs[JOB_ID].status != COMPLETED:
    result = {'job_name': JOB_ID, 'ready': False, 'status': str(mdb.jobs[JOB_ID].status)}
else:
    odb = openOdb(os.path.abspath(JOB_ID + '.odb'), readOnly=True)
    try:
        modes = [
            {'mode': fr.mode, 'frequency': fr.frequency}
            for fr in odb.steps['EigenModes'].frames
            if fr.mode > 0
        ]
        result = {'job_name': JOB_ID, 'ready': True, 'numModes': len(modes), 'frequencies': modes}
    finally:
        odb.close()
```

Inspect mode shape displacements (`U`) visually or quantitatively before classifying bending vs. torsional modes—unexpected near-zero frequencies in constrained runs reveal missing ties or unrestrained sub-assemblies.
