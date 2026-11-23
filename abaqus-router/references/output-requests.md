# Abaqus Output Requests Reference

Derive output requests from `analysis_spec.outputs` and acceptance criteria rather than trusting default `PRESELECT` or dumping `ALL`. Under-requesting blocks verification; over-requesting inflates ODB files and slows I/O.

## Field vs. History Output

| Category | Purpose | Typical Scope |
|---|---|---|
| Field Output | Contour maps, spatial fields, region extrema | Full model or targeted sets across sampled frames |
| History Output | Time/frequency traces, energy balances, probe nodes | Specific Set, Surface, Interaction, or `MODEL` |

Versioned API entry points:

- `Model.FieldOutputRequest(name, createStepName, ...)`
- `Model.HistoryOutputRequest(name, createStepName, ...)`

While parameters such as `variables`, `region`, `frequency`, `timeInterval`, and `numIntervals` share names, valid combinations differ. Read exact version contracts before scripting and never copy parameters blindly across the two APIs.

## Planning Variables by Procedure

- **Static**: `U`, `S`, `RF` (reaction forces needed for equilibrium checks).
- **Modal**: `U` for mode shapes; frequencies read from frame `frequency`/`mode` metadata rather than text descriptions.
- **Dynamic**: `U`, `S`, `V`, `A`, plus `PEEQ` when plastic.
- **Explicit Energy**: `MODEL`-level history outputs such as `ALLKE`, `ALLIE`, `ETOTAL`, `ALLAE`, `ALLWK`.
- **Thermal**: `NT`/`NT11`, `HFL`, plus reaction heat fluxes (`RFL`) when checking heat balance.
- **Contact**: Supported procedure outputs `CSTRESS`/`CPRESS`, `CDISP`/`COPEN`, `CSLIP`.

Variable validity depends on procedure, element family, material model, and target domain. Document lists are candidates, not guarantees—verify actual availability in the ODB after completion.

## Frequency and Output Volume

- `frequency=1` writes every increment, not an automatic "balanced default".
- `numIntervals` sets evenly spaced output points; dynamic workflows must resolve the target frequency bandwidth without aliasing peaks.
- `LAST_INCREMENT` is suitable only when strictly terminal values are needed.
- Scoping output requests to relevant regions, variables, and section points is safer than manually deleting files later.
- Check existing default request names before modifying (`F-Output-1`/`H-Output-1` may differ).

## Position and Averaging

Specify integration-point, centroidal, element-nodal, or averaged-at-nodes output consistently in `analysis_spec`. Position and nodal averaging change peak stresses and must never change silently during post-processing. Specify section points for shells and composites.

## Pre-Submission Checklist

- Requests created in the active step with non-empty target regions.
- All variables required by acceptance criteria included.
- Explicit dynamics requests energy via `HistoryOutputRequest` rather than assuming a generic `ENER` field output.
- Sampling interval captures critical transient instants without losing peaks.
- Projected ODB size fits available disk storage.
