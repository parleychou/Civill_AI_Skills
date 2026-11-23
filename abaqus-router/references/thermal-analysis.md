# Abaqus Heat Transfer Analysis Reference

Heat transfer solves for temperature and heat flux only—it does not compute thermal stresses automatically. Thermal stress/deformation requires sequential or fully coupled thermo-mechanical simulation; consult `coupled-analysis.md`.

## Steady-State vs. Transient

- `heat_transfer_steady`: Evaluates equilibrium temperature distribution; requires conductivity.
- `heat_transfer_transient`: Evaluates time-varying temperature; requires density, specific heat, and physical duration.

Never default to steady-state just because a final temperature field is desired; use transient whenever thermal inertia, heat-up duration, or cool-down time affects engineering conclusions.

## Units and Materials

Abaqus performs no unit conversions. Independently verify every thermal constant:

- Conductivity: `energy / (time * length * delta_T)`
- Specific heat: `energy / (mass * delta_T)`
- Density: `mass / length^3`
- Film coefficient: `energy / (time * area * delta_T)`
- Surface heat flux: `energy / (time * area)`
- Body heat flux: `energy / (time * volume)`

Example (`N-mm-s-tonne`): `1 J = 1000 N*mm`. Converting `J/(kg*K)` to `N*mm/(tonne*K)` adjusts both energy and mass factors—never copy generic magnitudes without checking unit derivations.

Versioned API paths:

- `Material.Conductivity(table=...)`
- `Material.SpecificHeat(table=...)`
- `Material.Density(table=...)`
- `Model.HeatTransferStep(name, previous, response=..., ...)`

Always check temperature-dependent column ordering in the current release contract.

## Thermal BCs, Loads, and Interactions

- `Model.TemperatureBC`: Prescribed temperature using `region`.
- `Model.SurfaceHeatFlux`: Surface flux load requiring `region` and `magnitude`.
- `Model.BodyHeatFlux`: Volumetric heat source requiring `region` and `magnitude`.
- `Model.FilmCondition`: Convective heat exchange interaction requiring `surface` and `definition` (not `region`).
- Radiation requires absolute temperature scale (offset `absoluteZero`), emissivity, and ambient sink temperature—never insert degC directly into Stefan-Boltzmann absolute radiation terms.

At least one thermal driver (temperature gradient, boundary, flux, or film/radiation condition) must exist. A uniform initial temperature without sources or BCs solves trivially without modeling heat transfer.

## Step and Mesh Requirements

- Steady state (`response=STEADY_STATE`): `timePeriod` does not denote physical heat-up duration.
- Transient: `timePeriod` is physical time; set incrementation bounds and max temperature change per increment (`deltmx`).
- Assign thermal element families (`DC*`/`DS*`)—never use pure structural `C3D*` elements in a heat-transfer step.
- Refine mesh locally across thin sections, contact thermal resistance gaps, concentrated heat sources, and steep thermal gradients.

## Outputs and Acceptance

Typical outputs: `NT`/`NT11` (nodal temperatures), `HFL` (heat flux), plus reaction flux `RFL` where energy balance applies. After completion:

1. Verify actual ODB fields and `position`.
2. For steady state, confirm global heat input vs. output balance.
3. For transient runs, audit energy balance, time steps, and temperature histories.
4. Compare target temperatures/fluxes across at least two mesh densities; watch for corner flux singularities.
5. Benchmark against analytical solutions, experiments, or sourced engineering limits rather than color contour plots alone.
