# M13.77 phase-level runtime admission safety

## Failure and control flow

M13.76 proved that retained debt can safely commit multiple chunks and yield with
`RUNTIME_BUDGET_CONTINUATION`. The scheduler then continued its phase queue. Its generic
phase preflight rejected runtime only at zero remaining internal headroom, while the
transport refused requests at the earlier network deadline. A normal, non-owed `far`
phase therefore entered provider acquisition with about 3.69 seconds before the internal
boundary and failed before issuing a provider request.

| Phase | Provider/network capable | Prior runtime admission | Byte admission | Safe defer |
|---|---|---|---|---|
| retained debt | no; retained evidence only | 10-second atomic subchunk guard | 300,000 phase / 100,000 next chunk | runtime/application continuation |
| near discovery | yes | zero-headroom generic guard; 10 seconds only when owed | 180,000 | runtime/application continuation |
| features/B3 | no; deterministic DB/model path | zero-headroom generic guard; 10 seconds when owed | 220,000 / 160,000 fixture | runtime/application continuation |
| lifecycle/results | yes | zero-headroom generic guard; 10 seconds only when owed | 180,000 | runtime/application continuation |
| far discovery | yes | zero-headroom generic guard; 10 seconds only when owed | 180,000 | runtime/application continuation |

The first incorrect control-flow decision was admitting a network operation based only on
the generic phase preflight after a prior phase had consumed runtime. The phase loop used a
fresh byte check but did not apply the network operation's deadline requirement.

## Admission contract

Every actual provider operation through the scheduler's governed transport now rechecks
runtime immediately before the underlying transport is invoked. The existing 3-second
connect and 7-second read allowances must both fit before the unchanged 40-second network
deadline. That deadline remains three seconds before the unchanged 43-second internal
safety boundary, preserving bounded persistence and finalization time.

Expressed in the scheduler's existing internal-headroom measure, a network-capable phase
requires 13 seconds: 10 seconds of provider operation allowance plus the existing
three-second gap between network and internal deadlines. Exactly 13 seconds is admitted;
anything below it yields `RUNTIME_BUDGET_CONTINUATION`. The guard runs only when eligible
work reaches provider transport, so authoritative no-work results create no phantom
fairness debt. Owed network phases use the same 13-second rule before their service
opportunity is recorded.

Network-capable phases are exactly `near`, `lifecycle`, and `far`. Retained debt and
features remain governed by their existing local/atomic runtime rules. The 60/45/43/40
second boundaries, 750,000-byte limit, 32 KB finalization reserve, debt chunk policy,
four-call provider ceiling, 20-unit reserve and five-phase fairness bound are unchanged.

## Qualification

A deterministic disposable PostgreSQL 17 regression reproduces the M13.76 sequence: four
retained-debt chunks commit 46 rows, debt yields with about 3.69 seconds of internal
headroom, `far` is runtime-deferred, the underlying transport is never invoked, and the
scheduler returns governed partial forward progress. A reconstructed run retains the
`far` debt, prioritizes it, admits it with safe headroom and clears the debt.

Boundary tests cover ample headroom, the exact safe boundary, one microsecond below it and
the production-shaped 3.69-second case. Additional database tests prove fresh checks across
`near -> lifecycle -> far`, lifecycle defer/recovery, no-work without phantom debt, durable
fairness, unchanged multi-chunk debt and HTTP 200 propagation for `PARTIAL`. No schema
migration or production action is required for qualification.
