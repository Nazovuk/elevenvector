# M13.13 Broad evidence routing

## Canonical meaning

`MODEL_BASIC` and `MODEL_BROAD` are M4 evidence classes, not different M5
mathematical specifications. Both require the core team state, including Elo,
form-derived attack/defence state and the competition environment. M4 selects
`MODEL_BROAD` when both teams additionally have observed shots-on-target process
evidence and xG is not available for both teams. If both xG and process evidence
are available the class is `MODEL_RICH`; if core Elo is absent it is
`MODEL_DEGRADED`.

The process portion of FEQ measures shots on target, possession and key passes.
Those fields improve and describe the football evidence but are not consumed by
the active `goal-model-v1.0.0` B3 inference bridge. B3 inference selects immutable
fitted competition intercept, home advantage, team attack, team defence and
Dixon-Coles rho parameters from the artifact.

| Capability | MODEL_BASIC | MODEL_BROAD |
|---|---|---|
| competition environment | required core state | same core state |
| Elo/form | required core state | same core state |
| attack/defence | required core state | same core state |
| shots/process | not required | both teams require shots-on-target; process FEQ also scores possession and key passes |
| possession | optional supporting evidence | supporting FEQ evidence; not itself the class gate |
| passing | optional supporting evidence | key-pass evidence supports process FEQ; not itself the class gate |
| schedule | persisted M4 context; not an active B3 input | same |
| XI | separate M10 snapshot/adjustment, not implied by class | same |
| context | separate M11 snapshot/adjustment, not implied by class | same |
| model inputs actually consumed | fitted competition/team strengths, home advantage and rho | exactly the same fitted inputs |

## Governed compatibility

M13.13 selects Path C. The old exact-class check was stricter than the active
mathematical input contract and caused stronger process evidence to make a valid
B3 route unavailable.

Policy `broad-evidence-compatibility-v1.0.0` permits only this additional pair:

`MODEL_BASIC artifact + MODEL_BROAD feature snapshot + goal-model-v1.0.0`.

Feature schema, data contract, prediction stage, model specification, artifact
status and competition/team parameter scope remain enforced. Rich, Degraded and
the reverse Broad-to-Basic direction remain exact-class only. The prediction
snapshot keeps `MODEL_BROAD`; no feature or prediction is relabelled. Snapshot
diagnostics record the active model-input list separately from Broad supporting
football evidence and state that supporting evidence is not consumed by B3.

No artifact is duplicated or refit, no coefficient changes, and no calibration
is fabricated. Market evidence remains downstream of inference.
