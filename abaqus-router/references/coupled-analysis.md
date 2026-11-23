# Abaqus Coupled Thermal-Stress Analysis

First determine whether the physics require one-way sequential coupling or two-way fully coupled thermo-mechanical interaction—never choose fully coupled analysis solely because "thermal stress" is requested.

## Path Selection

| Physical Coupling | Workflow |
|---|---|
| Temperature affects stress/strain; mechanical response does not feed back into heat | Thermal analysis -> Temperature field mapping -> Structural analysis |
| Frictional heating, plastic dissipation, or large geometry change alters heat transfer | `CoupledTempDisplacementStep` |

Sequential coupling comprises two independently verifiable analyses. Record the thermal ODB, step, frame, source region, target region, mesh matching status, and interpolation/mapping scheme; never claim temperature import is verified based solely on a file path.

## Materials and Reference Temperature

Fully coupled or thermal-stress analyses typically require:

- Mechanical constitutive model (e.g., elasticity parameters).
- `Material.Conductivity`.
- `Material.Expansion` with explicit `zero` or reference temperature.
- For transient response: `Material.Density` and `Material.SpecificHeat`.

Initial temperature, zero-thermal-strain reference temperature, and imported temperature fields must share a consistent datum. Missing or mismatched reference temperatures turn valid temperature differences into spurious thermal strains.

## Fully Coupled Analysis

Primary versioned API entries:

- `Model.CoupledTempDisplacementStep(name, previous, response=..., ...)`
- `Material.Expansion(type=..., zero=..., table=...)`

Steady-state vs. transient response, `timePeriod`, `deltmx`, `nlgeom`, and incrementation follow the governing physics. Use coupled elements carrying temperature DOFs (such as `C3D8T`, `C3D8RT`, or `C3D10MT`); never substitute pure thermal `DC*` or pure structural `C3D8R` elements.

## Sequential Coupling

1. Solve the thermal model with `HeatTransferStep` and thermal elements.
2. Confirm temperature field availability, step, frame, and time points in the thermal ODB.
3. Define a predefined Temperature field in the structural model referencing the thermal result file; query the exact Temperature API contract before coding.
4. Separately verify node/region coverage whether using compatible meshes or dissimilar-mesh interpolation.
5. Solve the structural model with structural elements, mechanical BCs, and structural steps.

Never swap element codes from `DC*` to `C3D*` on an existing part while assuming node ordering, sets, and field mapping match automatically.

## BCs, Outputs, and Verification

- Thermal side requires temperature, flux, convection, or radiation BCs.
- Mechanical side requires rigid-body motion restraint—absence of external mechanical loads does not remove support requirements.
- Standard outputs: `NT`/`NT11`, `U`, `S`, plus heat flux and thermal/mechanical strain as needed.
- Fully coupled models must verify both temperature and displacement fields exist in the ODB.

Verify thermal energy balance, force/moment equilibrium, reference temperature consistency, thermal strain magnitude check, mapping coverage, and mesh convergence. Check peaks near fixed boundaries or material interfaces for stress singularity rather than treating global max Mises as directly allowable.
