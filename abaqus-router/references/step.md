# Abaqus Step Configuration Reference

## Step Class Selection

| Analysis Goal | Step Class | `nlgeom` | Time | Incrementation |
|---|---|---|---|---|
| Static stress/displacement | `StaticStep` | `OFF`/`ON` | `1.0` | `initialInc=0.1` |
| Natural frequencies | `FrequencyStep` | — | — | `numEigen=10` |
| Linear buckling | `BuckleStep` | — | — | `numEigen=5` |
| Smooth transient response | `ImplicitDynamicsStep` | `ON` | Physical time | `initialInc=0.01` |
| Impact / crash | `ExplicitDynamicsStep` | `ON` | ~ms | Automatic |
| Steady heat conduction | `HeatTransferStep (STEADY_STATE)` | — | `1.0` | — |
| Transient heat conduction | `HeatTransferStep (TRANSIENT)` | — | Physical time | `deltmx=5.0` |
| Coupled thermal-stress | `CoupledTempDisplacementStep` | `ON` | `1.0` | `initialInc=0.1` |

## `nlgeom` Selection Rules

| Condition | `nlgeom` | Typical Scenario |
|---|---|---|
| Small deformation, linear elasticity | `OFF` | Default, fastest convergence |
| Large rotations / large displacements | `ON` | Slender beams, cables, thin membranes |
| Plasticity | Depends on strain/rotation scale | Material nonlinearity does not automatically require `nlgeom=ON` |
| Contact | Depends on sliding/deformation | Finite sliding with appreciable motion usually uses `ON` |
| Post-buckling | `ON` | Nonlinear collapse and snap-through |

## Incrementation Controls

| Convergence Difficulty | `initialInc` | `minInc` | `maxInc` | `maxNumInc` |
|---|---|---|---|---|
| Easy (linear) | `1.0` | `1e-6` | `1.0` | `100` |
| Moderate | `0.1` | `1e-8` | `0.2` | `200` |
| Difficult (contact, plasticity) | `0.01` | `1e-12` | `0.05` | `500` |

## Abaqus Python API Patterns

### Static Steps

```python
from abaqus import mdb
from abaqusConstants import *

model = mdb.models['Model-1']

# Linear static
model.StaticStep(
    name='LoadStep',
    previous='Initial',
    nlgeom=OFF,
    timePeriod=1.0,
    initialInc=0.1,
    maxNumInc=100,
)

# Nonlinear static (large deformation)
model.StaticStep(
    name='LoadStep',
    previous='Initial',
    nlgeom=ON,
    timePeriod=1.0,
    initialInc=0.01,
    minInc=1e-10,
    maxInc=0.05,
    maxNumInc=500,
)
```

### Modal Frequency Step

```python
model.FrequencyStep(
    name='Modal',
    previous='Initial',
    numEigen=10,
    eigensolver=LANCZOS,
)
```

### Multi-Step Chaining

```python
model.StaticStep(name='Step-1', previous='Initial', timePeriod=1.0)
model.StaticStep(name='Step-2', previous='Step-1', timePeriod=1.0)
model.FrequencyStep(
    name='Modal',
    previous='Step-2',
    eigensolver=LANCZOS,
    numEigen=10,
)
# Here Modal extracts modes around the preloaded state at the end of Step-2;
# for unloaded modal analysis set previous='Initial'.
```

## Common Step Issues

| Symptom | Likely Cause | Resolution |
|---|---|---|
| Too many increments | Slow nonlinear convergence | Reduce `maxInc`, increase `maxNumInc` |
| Negative eigenvalues | Unconstrained DOFs or local buckling | Inspect BCs, add stabilization |
| Time increment too small | Severe contact or material instability | Tune contact/stabilization, verify material curve |
| 0 Hz modal frequencies | Unconstrained rigid-body modes | Add missing supports (unless free-free intended) |

## Verification Checklist

- [ ] Step type matches underlying physics
- [ ] `nlgeom` reflects expected deformation/rotation kinematics
- [ ] Incrementation bounds match convergence difficulty
- [ ] Multi-step `previous` chain is ordered cleanly
