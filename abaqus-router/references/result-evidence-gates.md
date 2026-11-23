# Result Evidence Gates

Solver `COMPLETED` indicates job termination, not validated engineering results. First verify available fields via `scripts/inspect_model.py --odb`, organize deterministic extractions per `references/result-evidence.schema.json`, and run:

```bash
python scripts/evaluate_evidence.py analysis_spec.json result_evidence.json
```

The evaluator recomputes metrics directly from raw vectors, time series, and mesh samples—text claims such as "balanced" or "converged" are rejected. Any missing mandatory evidence, unsourced acceptance threshold, or violated limit evaluates to `FAIL`. Missing evidence may be tagged `BLOCKED_BY_ENVIRONMENT` only when backed by at least two controlled reproduction attempts documenting Abaqus version, runtime mode, diagnostics, and alternative evidence—even then it marks an environmental block, **never a pass or verified result**.

Each entry in `environment_limitations` must identify `gate_ids`, `capability`, `reason`, `environment`, at least two failed `attempts` with differing configuration diagnostics, and `alternative_evidence` for human review. It applies strictly to evidence blocked by environment limits—never to hide solver errors, violated metrics, or mismatched contact states.

## Evidence Layers

1. `provenance`: ODB path, step, frames, regions, coordinate system, position, averaging, and extractor.
2. `solver`: Terminal state, analysis error count, warning count, and diagnostic lines.
3. `equilibrium`: Applied vs. reaction force vectors and moments about a shared reference point in one coordinate system.
4. `energy`: Explicit dynamics `ALLKE`, `ALLIE`, `ETOTAL` series (plus `ALLAE` recommended).
5. `contact`: Confirmed contact outputs, total vs. active count, penetration, and slip metrics.
6. `mesh_convergence`: Coarse-to-fine ordered sample list (minimum 2 levels) of the target quantity.
7. `stress_singularity`: Coarse-to-fine sample series (minimum 3 levels) comparing raw maximum stress against a robust stress metric away from singularities.

## Required Gates by Profile

| Analysis Profile | Mandatory Evidence |
|---|---|
| All profiles | Provenance, solver terminal state, mesh convergence |
| Static, Coupled Temp-Displacement | Plus force balance and moment balance about a declared reference point |
| Explicit Dynamic | Plus energy balance; artificial energy ratio when `ALLAE` is present |
| Contact present | Plus contact outputs and expected engagement state validation |
| Static/Coupled declaring `S` output | Plus stress singularity and robust-stress mesh study |

## Threshold Rules

- Every numerical criterion comes from `analysis_spec.acceptance_criteria`, linked by `criterion_id`.
- The criterion's `metric` must match the computed metric name and carry an explicit `source`.
- Never hardcode generic defaults such as "0.5% force balance" or "3% mesh change" as design allowables without citing project specifications, tests, standards, or approved engineering procedures.
- Criteria using the `review` operator require human sign-off and never auto-pass.

Common computed metric names:

- `force_balance_relative_error`
- `moment_balance_relative_error`
- `energy_balance_relative_error`
- `artificial_energy_ratio`
- `kinetic_internal_ratio_final`
- `max_contact_penetration`
- `max_contact_slip`
- `min_contact_active_fraction`
- `mesh_convergence.<evidence.metric>`
- `stress_robust_mesh_change.<region>`

## Computation Details

- Force and moment residuals compute `applied + reaction`, normalized by the maximum of the vector norms and an optional characteristic scale—zero scale never fakes a 0% error.
- Moment balance uses a common reference point combining `r x RF` and nodal reaction moments `RM` during extraction.
- Explicit energy drift evaluates max deviation of `ETOTAL` from its initial value normalized by max `|ALLIE| + |ALLKE|`.
- Mesh convergence requires strictly decreasing coarse-to-fine `mesh_size` values and checks relative change between the final two levels.
- If `raw_max` grows monotonically faster than `robust_value` (>5%), the gate flags potential singularity (`raw_max_usable: false`) so raw peak stress cannot be used as a strength allowable.
