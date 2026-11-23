# `analysis_spec` Analysis Task Contract

Before creating steps, submitting a job, or interpreting results, capture the user requirements in a structured `analysis_spec`. It is a task contract, not an Abaqus input file, and it does not replace subsequent versioned API contract queries.

## When to Use

- Not mandatory for pure queries, geometry-only edits, or read-only inspection.
- Mandatory when creating or reusing a complete analysis workflow, submitting a job, or extracting and evaluating results.
- Not required for standalone material, mesh, or load edits that do not submit a job or claim analysis validity.
- When engineering data are missing, preserve omissions and report them rather than fabricating materials, units, boundary conditions, contact settings, `nlgeom`, or acceptance thresholds.

Machine-readable constraints are defined in `references/analysis-spec.schema.json`. After saving the spec to JSON, run:

```bash
python scripts/validate_spec.py analysis_spec.json
```

This single call performs both schema normalization and profile-aware engineering semantic checks. Run it once after configuring the analysis and before the first job submission; re-run only when the specification changes before the next submission or result gate check—not after every modeling milestone.

- `PASS`: Available specification evidence passes all rules; does not prove solver results are verified.
- `WARN`: Configuration may be valid but requires user confirmation or engineering justification; never modify silently.
- `FAIL`: Definite missing items, unknown fields, or internal contradictions exist; halt writes or submission.
- `UNSUPPORTED`: The rule set does not cover this solver procedure; do not substitute a neighboring analysis type.

Exit code `0` corresponds to `PASS`/`WARN`, and exit code `2` corresponds to `FAIL`/`UNSUPPORTED`. Always inspect the top-level JSON `status` field rather than relying solely on the exit code.

## Top-Level Fields

| Field | Meaning | Key Constraints |
|---|---|---|
| `schema_version` | Contract version | Currently fixed to `1.0` |
| `analysis_type` | Solver procedure | Use a canonical value from the schema |
| `units` | Consistent unit convention | Explicitly declare length, force, mass, time, and temperature units |
| `materials` | Materials and assignment intent | Explicitly write `[]` when no material is needed; never omit |
| `geometry` | Parts, instances, or existing model references | At least one item; record selected regions in `regions` |
| `steps` | Analysis steps and key parameters | At least one item; `kind` must match the target procedure |
| `boundary_conditions` | Constraints and BCs | Explicitly write `[]` for unconstrained tasks such as free-free modal |
| `connections` | Tie constraints, couplings, contact, etc. | Explicitly write `[]` when no connections exist |
| `loads` | Loads, predefined fields, initial conditions | Write `[]` for unloaded modal analysis |
| `mesh` | Geometry-to-element-library/type mapping | Analytical rigid bodies may use `NONE` and an empty element list |
| `outputs` | Required field and history outputs | At least one item; variable names must be listed explicitly |
| `acceptance_criteria` | Evaluable acceptance criteria | At least one item; minimum checks solver terminal state |

`name`, `model_name`, `job_name`, and `metadata` are optional tracking fields. Place unrecognized domain metadata inside `parameters`, `properties`, or top-level `metadata` rather than inventing similarly spelled fields.

Names passed to Abaqus `name=` parameters must satisfy official CAE naming rules rather than assuming kernel repository acceptance equals validity: names must not begin or end with underscores or spaces, must not contain periods, double quotes, or backslashes, and `Assembly` is reserved. Model and Job names have exceptions for leading digits and their own forbidden character sets. Part, Model, Instance, Set, Surface, Feature, and Job names allow up to 80 characters; most other objects allow up to 38 characters. Plain Python variable names, `mesh.id`, and acceptance criterion IDs are not Abaqus object names and do not follow those limits.

## Analysis Types

Canonical values:

- `static`
- `modal`
- `dynamic_implicit`
- `dynamic_explicit`
- `heat_transfer_steady`
- `heat_transfer_transient`
- `coupled_temp_displacement`

Contact is an analysis feature, not a solver procedure. For contact statics, specify `analysis_type: "static"` and add `kind: "contact"` under `connections`; never put `contact` in `analysis_type`.

## Checks by Analysis Type

| Analysis Type | Primary Checks |
|---|---|
| Static | StaticStep, Standard elements, material assignments, constitutive law, rigid-body control, load path |
| Modal | FrequencyStep, elasticity and density, Standard elements, free vs. constrained BC intent, mode shape output |
| Implicit Dynamic | ImplicitDynamicsStep, density, Standard elements, positive event duration and dynamic excitation |
| Explicit Dynamic | ExplicitDynamicsStep, density, Explicit elements, duration, excitation, energy history, mass-scaling evidence |
| Steady Heat Transfer | HeatTransferStep, conductivity, thermal elements, thermal BCs/sources, temperature output |
| Transient Heat Transfer | Steady heat checks plus density, specific heat, and positive duration |
| Coupled Temp-Displacement | Coupled step, thermo-mechanical properties, coupled elements, thermal BCs, mechanical constraints, U/NT outputs |
| Contact Add-on Checks | Contact properties, formulation, surface roles, initial clearance, contact outputs, `nlgeom` decision for finite sliding |

Contact checks overlay the primary analysis profile. For example, contact statics runs both static and contact rules; contact itself is not an `analysis_type`.

### Common Pitfalls

- Free-free modal analysis allows `boundary_conditions: []`, provided `FrequencyStep.parameters.boundary_mode` is explicitly set to `free_free`.
- Modal analysis does not require ordinary external loads; present loads trigger a warning rather than being treated as modal excitation.
- Analytical/discrete rigid bodies do not require materials or meshes; hybrid models require material assignments and elements only for deformable geometry.
- Plasticity or contact alone does not mandate `nlgeom=ON`; finite sliding with `nlgeom=OFF` triggers a warning without auto-enabling it.
- Transient heat transfer requires both density and specific heat; steady-state heat transfer does not.
- Pair contact requires `main`/`secondary` surfaces; general contact does not enforce `master`/`slave` roles.
- Spec validation inspects declared evidence only. Whether sets are non-empty, sections are assigned, or job diagnostics/ODB fields exist is confirmed by downstream Model, Job, and ODB inspectors.

## Minimal Example

```json
{
  "schema_version": "1.0",
  "name": "cantilever-static",
  "analysis_type": "static",
  "units": {
    "system": "N-mm-s-tonne-degC",
    "length": "mm",
    "force": "N",
    "mass": "tonne",
    "time": "s",
    "temperature": "degC"
  },
  "materials": [
    {
      "id": "steel",
      "kind": "elastic_isotropic",
      "properties": {"youngs_modulus": 210000.0, "poisson_ratio": 0.3}
    }
  ],
  "geometry": [
    {
      "id": "beam",
      "kind": "solid",
      "source": "parametric",
      "parameters": {"length": 1000.0, "width": 50.0, "height": 100.0},
      "regions": ["FIXED_END", "TIP"]
    }
  ],
  "steps": [
    {
      "id": "LoadStep",
      "kind": "StaticStep",
      "previous": "Initial",
      "parameters": {"nlgeom": false, "timePeriod": 1.0}
    }
  ],
  "boundary_conditions": [
    {
      "id": "fixed-end",
      "kind": "EncastreBC",
      "step": "Initial",
      "region": "FIXED_END"
    }
  ],
  "connections": [],
  "loads": [
    {
      "id": "tip-force",
      "kind": "concentrated_force",
      "step": "LoadStep",
      "region": "TIP",
      "components": {"cf2": -1000.0}
    }
  ],
  "mesh": [
    {
      "id": "beam-mesh",
      "geometry": "beam",
      "element_library": "STANDARD",
      "element_types": ["C3D8R"],
      "seed": 20.0
    }
  ],
  "outputs": [
    {
      "id": "main-field",
      "kind": "field",
      "variables": ["U", "S", "RF"],
      "step": "LoadStep",
      "region": "MODEL"
    }
  ],
  "acceptance_criteria": [
    {
      "id": "solver-completed",
      "metric": "solver_terminal_state",
      "operator": "==",
      "limit": "COMPLETED",
      "required": true
    },
    {
      "id": "tip-displacement",
      "metric": "displacement_magnitude",
      "operator": "<=",
      "limit": 5.0,
      "unit": "mm",
      "region": "TIP",
      "source": "design requirement",
      "required": true
    }
  ]
}
```

## Details Never Handled Silently

- Abaqus does not store or convert unit systems; `system` is a project label, so physical quantities must remain dimensionally consistent.
- Numeric values for density, specific heat, conductivity, etc. keep user inputs as-is; the normalizer performs no unit conversions.
- `loads: []` may be valid for free modal analysis; `materials: []` may be valid for analytical rigid bodies. Validity is evaluated in the same profile check rather than rejected unconditionally during schema normalization.
- Free-free modal analysis must explicitly declare `boundary_conditions: []`; never auto-add fixed supports because the list is empty.
- `element_library` accepts only `STANDARD`, `EXPLICIT`, or `NONE`. Normalization uppercases values without rewriting element types.
- `outputs` must list variables needed for evaluation rather than omitting them on account of Abaqus defaults.
- Every numeric acceptance threshold must specify `source`. If design limits are absent, retain `solver_terminal_state` alone rather than presenting rules of thumb as design allowables.
