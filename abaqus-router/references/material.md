# Abaqus Material Definition Reference

## Material Property Requirements by Analysis Type

| Analysis Type | Required Material Properties |
|---|---|
| Static Linear Elastic | `E`, `nu` |
| Static Elastic-Plastic | `E`, `nu`, `sigma_y` (yield stress), plastic stress-strain table |
| Modal Analysis | `E`, `nu`, `rho` (density) |
| Heat Transfer | `k` (conductivity), `c` (specific heat), `rho` |
| Coupled Thermal-Stress | Elastic properties + thermal properties + thermal expansion `alpha` |
| Explicit Dynamics | `E`, `nu`, `rho`, plasticity data, damage parameters if applicable |
| Fatigue Analysis | Elastic properties + S-N / cyclic curve data |

## Section Type Selection

| Part Type | Section Class | Typical Application |
|---|---|---|
| 3D Solid | `HomogeneousSolidSection` | General metal/polymer components |
| Shell | `HomogeneousShellSection` | Thin plates, pressure vessels |
| Beam | `BeamSection` (requires `Profile`) | Frames, skeletons |
| Composite | `CompositeShellSection` | Carbon-fiber laminates |
| Truss (axial only) | `TrussSection` | Two-force members |

## Abaqus Python API Patterns

### Creating Materials

```python
from abaqus import mdb
from abaqusConstants import *

model = mdb.models['Model-1']

# Linear elastic
mat = model.Material(name='Steel')
mat.Elastic(table=((210000.0, 0.3),))       # E=210 GPa, nu=0.30
mat.Density(table=((7.85e-9,),))            # rho=7850 kg/m^3 -> 7.85e-9 tonne/mm^3

# Elastic-plastic (piecewise linear isotropic hardening)
plastic_mat = model.Material(name='Steel-Plastic')
plastic_mat.Elastic(table=((210000.0, 0.3),))
plastic_mat.Plastic(table=((235.0, 0.0),     # Initial yield point (zero plastic strain)
                           (300.0, 0.02),    # 2% plastic strain
                           (350.0, 0.05)))   # 5% plastic strain

# Hyperelastic (rubber-like)
mat = model.Material(name='Rubber')
mat.Hyperelastic(
    type=MOONEY_RIVLIN,
    testData=OFF,
    table=((0.5, 0.1, 0.01),),
)
```

Hyperelastic analyses typically require `nlgeom=ON` in the active step; never inject illustrative materials into unrelated linear verification models.

### Creating Sections

```python
# Assumes referenced materials and BeamProfile already exist in the active model.
# Solid section
model.HomogeneousSolidSection(name='SolidSection', material='Steel')

# Shell section (thickness = 2 mm)
model.HomogeneousShellSection(
    name='ShellSection',
    material='Aluminum',
    thickness=2.0,
)

# Beam section (uses a pre-created Profile)
model.BeamSection(
    name='BeamSection',
    profile='BeamProfile',
    material='Steel',
    integration=DURING_ANALYSIS,
)
```

### Section Assignment

```python
# Use a named Set (recommended for stability)
part.SectionAssignment(
    region=part.sets['Set-Beam'],
    sectionName='BeamSection',
)

# `region` must be a Set whose entity dimension matches the section:
# cells for solids, faces for shells, edges for beams/trusses.
# Avoid passing raw `part.cells[0:1]` directly as `region`.
```

## Verification Checklist

Verify after section assignment:
- [ ] Material names match exact casing
- [ ] Unit consistency verified (`E`, `nu`, `sigma_y` in target units)
- [ ] Density defined (mandatory for modal and dynamic analyses)
- [ ] Sections assigned using named Sets (not raw entity slices)
- [ ] Return created material/section names in script `result`, or confirm with one read-only inspection call

## Typical Engineering Material Reference Values (`mm-N-MPa`)

The figures below illustrate typical orders of magnitude only; they never override user-specified grades, standards, test data, or temperatures, and must never overwrite existing model materials.

| Material | E | nu | rho (tonne/mm^3) | sigma_y | Expansion alpha |
|---|---|---|---|---|---|
| Carbon Steel Q235 / A36 | 206000 | 0.3 | 7.85e-9 | 235 | 1.2e-5 |
| Low-Alloy Steel Q345 | 206000 | 0.3 | 7.85e-9 | 345 | 1.2e-5 |
| Medium Carbon Steel 45# | 209000 | 0.3 | 7.85e-9 | 355 | 1.17e-5 |
| Stainless Steel 304 | 193000 | 0.31 | 7.93e-9 | 215 | 1.73e-5 |
| Aluminum 6061-T6 | 69000 | 0.33 | 2.70e-9 | 276 | 2.36e-5 |
| Aluminum 7075-T6 | 72000 | 0.33 | 2.81e-9 | 505 | 2.36e-5 |
| Titanium TC4 / Ti-6Al-4V | 110000 | 0.34 | 4.43e-9 | 880 | 8.6e-6 |
| Concrete C30 | 30000 | 0.20 | 2.40e-9 | — | 1.0e-5 |
| Cast Iron HT200 | 120000 | 0.25 | 7.20e-9 | — | 1.04e-5 |
| Nylon 6 | 2500 | 0.39 | 1.14e-9 | 55 | 9.0e-5 |
| PMMA (Acrylic) | 3000 | 0.35 | 1.19e-9 | 70 | 7.0e-5 |
