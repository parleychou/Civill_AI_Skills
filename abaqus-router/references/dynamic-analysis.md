# Abaqus Dynamic Analysis Reference

Select implicit or explicit integration from the underlying physics—never replace physical judgment with arbitrary duration cutoffs such as "10 ms / 100 ms".

## Procedure Selection

| Characteristic | Implicit Dynamic | Explicit Dynamic |
|---|---|---|
| Smooth, longer-duration response | Generally well-suited | Can be costly due to stable time increment |
| Severe contact, impact, strong geometric/material nonlinearity | Convergence may struggle | Typically more robust |
| Quasi-static loading | Solvable directly | Viable only with quantitative proof of negligible inertia |
| High-frequency wave propagation | Requires fine time/spatial resolution | Widely used |

Event duration, minimum element size, material wave speed, loading frequency content, nonlinearity, and output needs jointly govern solver selection—never pick solely from user phrasing like "fast" vs. "slow".

## Required Specification

- Deformable materials require density consistent with the active unit system.
- `timePeriod` must be the physical event duration and strictly positive.
- Explicitly define loading amplitudes over time or initial velocities; avoid default step/instantaneous amplitudes unless impact step loading is intended.
- Match element library to solver: Implicit uses `STANDARD`, Explicit uses `EXPLICIT`.
- If contact is active, also consult `contact-analysis.md`.

## Versioned API Paths

- `Model.ImplicitDynamicsStep(name, previous, ...)`
- `Model.ExplicitDynamicsStep(name, previous, ...)`
- `Model.Velocity(name, region, velocity1, velocity2, velocity3, omega, axisBegin, axisEnd, ...)`

`Model.Velocity` is an initial predefined field and does not accept `createStepName`. Never copy BC or FieldOutputRequest keyword arguments onto `Velocity`. Even when angular velocity is unused, supply all required `omega`/`axisBegin`/`axisEnd` parameters per the exact version contract instead of assuming omission.

## Implicit Dynamic Checks

- Set `initialInc`/`minInc`/`maxInc` from loading frequency content and response time scales rather than copying static-step defaults.
- Numerical damping, `application`, and half-increment residual tolerance alter dynamic response; set them intentionally.
- Never use `noStop` to accept unconverged increments.
- Ensure output frame frequency resolves the highest target response mode; start/end frames alone miss transient peaks.

## Explicit Dynamic Checks

- Identify which smallest or distorted element governs the stable time increment.
- Mass scaling alters mass and inertial response: document strategy, added-mass fraction, and explicit acceptance criteria whenever enabled.
- Quasi-static explicit simulations require quantitative energy ratios proving quasi-static behavior—never judge solely because loading "looks slow".
- Avoid declaring `C3D8R` or any element universally optimal; weigh locking, hourglass control, contact behavior, and distortion resistance.

## Outputs and Result Gates

Typical field outputs: `U`, `S`, `V`, `A` (plus `PEEQ` when plastic). Explicit dynamics should plan `MODEL`-scope history outputs:

- `ALLKE`: Kinetic energy.
- `ALLIE`: Internal energy.
- `ETOTAL`: Total energy balance.
- `ALLAE`: Artificial strain energy (to audit hourglass/reduced-integration energy).
- `ALLWK`: External work (when checking work-energy balance).

Verify actual variable availability against the completed ODB. Result gates evaluate terminal state, time coverage, energy drift, artificial energy ratio, mass scaling added mass, contact activity, and temporal/spatial convergence.
