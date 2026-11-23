# Abaqus Contact Analysis

Contact is an analysis feature layered onto static, implicit dynamic, or explicit dynamic procedures—not a standalone `analysis_type`. First choose the primary solver procedure, then declare contact under `analysis_spec.connections`.

## Modeling Decisions

| Physical Behavior | Modeling Approach |
|---|---|
| Permanently bonded, no separation/slip | `Tie` or equivalent constraint; do not fake with high-friction contact |
| Contact between two known surfaces | Surface-to-surface contact pair |
| Multi-body, unknown pairs, or explicit impact | General contact with explicit inclusion/exclusion domains |
| Potential self-contact | Self-contact or general contact including `SELF` |

Only contact pairs require explicit `main`/`secondary` roles. Base role assignment on surface discretization, stiffness, curvature, and contact formulation; treating "stiffer = main" is only a preliminary heuristic and never substitutes for model inspection. Never require `master`/`slave` pairs on general contact.

## Pre-Modeling Evidence

- Both Surface names exist, contain nonzero entities, and reside on expected instances.
- Shell `side1`/`side2` definitions and surface normals align with the contact direction; verify rather than guessing from surface names.
- Initial gap, interference, or geometric overclosure state is documented instead of relying silently on automatic adjustment.
- User has specified whether separation is permitted, sliding formulation, friction coefficient data source, and expected contact engagement state.
- Global rigid-body motion of contacting bodies remains controlled by BCs, connections, or inertia.

## Versioned API Paths

Query exact contracts in the bundled database for the target Abaqus release (`2024`–`2026`):

- `Model.ContactProperty`
- `NormalBehavior.NormalBehavior` (actual access: `model.interactionProperties[name].NormalBehavior(...)`)
- `ContactTangentialBehavior.TangentialBehavior` (actual access: `model.interactionProperties[name].TangentialBehavior(...)`)
- `Model.SurfaceToSurfaceContactStd`
- `Model.SurfaceToSurfaceContactExp`
- `Model.ContactStd` / `Model.ContactExp` (general contact)

Required parameters for contact pairs include `name`, `createStepName`, `main`, `secondary`, `sliding`, and `interactionProperty`. Standard and Explicit methods are not interchangeable. General contact argument structures vary across releases and overloads; always read the exact version contract instead of copying contact pair arguments.

## Contact Properties

- Normal behavior (`pressureOverclosure`, `allowSeparation`, constraint enforcement) must match physical intent.
- Tangential behavior defaults to frictionless unless friction coefficients and dependencies are provided by the user or specification.
- Never hardcode generic "typical friction coefficients" (e.g., steel-steel or rubber-metal) without user/spec evidence.
- Contact stabilization, softened contact stiffness, and automatic adjustment alter physical response; use only with diagnostic evidence and record them explicitly.

## `nlgeom` Boundary

Plasticity or contact alone does not automatically dictate `nlgeom=ON`. Decide based on finite rotations, deformation magnitudes, sliding paths, and changing contact normals. Finite sliding with appreciable motion typically calls for geometric nonlinearity, whereas small-sliding, small-deformation cases may explicitly retain `nlgeom=OFF`. The validator warns on mismatches without silently changing `nlgeom`.

## Outputs and Verification

Request and verify contact outputs in the ODB according to procedure and element support:

- `CSTRESS` / `CPRESS`: Contact pressure and shear tractions.
- `CDISP` / `COPEN`: Relative contact displacements and opening/closure state.
- `CSLIP`: Accumulated contact slip.

Verify surface counts before submission; after completion verify:

1. Requested contact variables are present in the ODB.
2. Active/separated contact state agrees with `analysis_spec` intent (not just a single contour plot).
3. Penetration, pressure, and slip pass documented acceptance thresholds.
4. Stress peaks near contact edges undergo singularity and mesh-sensitivity checks before use as strength criteria.

Never automatically blame "too-large time increments" for convergence failure: first inspect empty surfaces, inverted normals, initial overclosure, rigid-body modes, material/unit consistency, and contact property definitions before tuning incrementation or stabilization.
