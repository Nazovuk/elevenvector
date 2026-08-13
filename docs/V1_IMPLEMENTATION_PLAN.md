# ElevenVector V1 Implementation Plan

**Status:** Execution plan

## Principle

Build the smallest end-to-end vertical slice that proves canonical data → local features → mathematical prediction → William Hill comparison → daily ranking before expanding data/model sophistication.

Do not start with UI polish or advanced modelling before the pipeline can reproduce one fixture deterministically.

## M0 — Repository foundation

Deliver:
- `AGENTS.md` governance;
- Python package skeleton;
- TypeScript/shared-contract skeleton only where immediately needed;
- test runner/lint/format baseline;
- environment example with names only, no secrets;
- local data/cache directories ignored;
- deterministic verification script.

Acceptance:
- clean clone installs/runs tests with documented commands;
- no credentials required for pure math tests;
- secret scanning/basic guard passes.

## M1 — Canonical identity + persistence

Deliver:
- first Postgres-compatible migrations;
- competition/team/fixture/provider-mapping tables;
- provider request + usage ledger tables;
- local DB bootstrap/dev workflow;
- identity resolver primitives.

Acceptance:
- same provider entity maps deterministically;
- conflicting mapping remains unresolved/conflicted;
- fixtures distinguish youth/women/reserve/senior correctly;
- migration roundtrip tested.

## M2 — Provider acquisition layer

Deliver:
- provider-neutral acquisition interface;
- Odds-API.io adapter for William Hill discovery/1X2;
- Highlightly adapter for structured football evidence;
- The Odds API adapter for selective binary markets;
- request fingerprint/cache/dedup/quota ledger;
- no direct provider calls outside acquisition layer.

Acceptance:
- existing saved local configuration works without exposing values;
- cache hit consumes zero request;
- provider failure degrades safely;
- 429 does not retry-storm;
- audit shows request/usage counts.

## M3 — Historical canonical ingestion

Deliver:
- fixture/result/stat/lineup normalisers;
- immutable completed-match persistence;
- incremental history update;
- local last-five/next-three queries;
- initial coverage-class handling.

Acceptance:
- a sampled team history is reconstructible locally with no repeated provider call;
- last-five includes official cross-competition history where available;
- completed fixture refetch test passes.

## M4 — V1 feature engine

Deliver:
- feature snapshot contract;
- Elo/result strength;
- attack/defence strength baseline;
- home/away state;
- recency/opponent-adjusted form;
- rest/load baseline;
- FEQ inputs;
- frozen fixture unit tests.

Acceptance:
- deterministic identical feature snapshot for identical evidence/version;
- missing evidence remains explicit;
- no future timestamp leakage;
- feature dictionary allowlist enforced.

## M5 — Mathematical model core

Deliver:
- independent Poisson benchmark;
- Dixon–Coles implementation;
- adaptive score grid/tail tolerance;
- 1X2/BTTS/O-U derivation;
- model diagnostics;
- mathematical unit tests from canonical spec.

Acceptance:
- probability/coherence assertions pass;
- monotonic attack/defence tests pass;
- low-score correction valid;
- inference uses no external/AI calls;
- frozen inputs reproduce exact output.

## M6 — Research/backtest harness

Deliver:
- walk-forward dataset builder;
- historical cutoff enforcement;
- baseline league prior/Elo/Poisson/DC comparisons;
- hyperparameter inner validation;
- log loss/Brier/RPS reports;
- calibration candidates;
- immutable evaluation reports.

Acceptance:
- random final split unavailable by default;
- final holdout untouched during tuning;
- model cannot promote without benchmark comparison;
- report contains cost/complexity alongside quality.

## M7 — Calibration + champion registry

Deliver:
- calibrated probability artifacts;
- artifact/version registry;
- champion/challenger promotion mechanics;
- prediction snapshots.

Acceptance:
- calibration trained from out-of-fold predictions;
- incompatible calibrator/model blocked;
- historical prediction remains immutable after champion changes.

## M8 — William Hill market intelligence

Deliver:
- quote snapshot persistence;
- de-vig baseline + selected V1 method;
- edge/EV calculation;
- BAQ;
- freshness/identity blockers;
- selective BTTS/O-U enrichment.

Acceptance:
- target WH odds never enter intrinsic model;
- raw/fair/EV probability concepts remain separate;
- stale/conflicted market blocks actionability;
- quote timestamp integrity tested.

## M9 — Daily funnel + decision engine

Deliver:
- S0 universe discovery;
- S1 local high-recall screen;
- S2 enrichment;
- decision states/PASS;
- daily ranking, max five not quota five;
- correlation-aware one-primary-pick-per-fixture default;
- cost/quota dashboard data.

Acceptance:
- clear PASS fixtures consume negligible enrichment;
- normal day fits frozen free-tier envelope;
- no automatic paid operation;
- ranking reproducible by decision-policy version.

## M10 — Player/XI/rotation reduced V1

Deliver:
- reduced player impact;
- availability/start probability baseline;
- expected minutes;
- XI baseline and DeltaXI;
- analytic expected-XI adjustment;
- confirmed-XI snapshot update.

Heavy Monte Carlo remains conditional challenger.

Acceptance:
- no full player value double counting;
- star already absent in baseline not penalised twice;
- confirmed XI creates new prediction snapshot rather than overwrite;
- ablation framework can measure module gain.

## M11 — Context reduced V1

Deliver only objective context variables already defined:
- competition state;
- aggregate state;
- rest asymmetry;
- adjacent fixture pressure;
- manager regime flag;
- neutral venue;
- validated weather inputs when available.

No AI dependency.

Acceptance:
- no arbitrary motivation bonus;
- context effects owned once;
- missing context degrades quality rather than inventing value.

## M12 — Web product vertical slice

Deliver:
- Today's Matches module;
- league/William Hill filtering;
- match card/detail;
- last-five/H2H/schedule/availability evidence;
- EV probability + WH fair probability + odds/edge;
- FEQ/BAQ/confidence;
- WATCH/CANDIDATE/ACTIONABLE/PASS;
- daily Top selections;
- cost/quota view;
- progressive disclosure.

UI reads persisted/cached state and does not fan out provider calls on every card open.

## M13 — Prospective shadow mode

Deliver:
- scheduled EARLY/PRE_XI/CONFIRMED_XI/FINAL snapshots;
- an immutable non-production `SHADOW_ELIGIBLE` baseline for prospective collection;
- outcome join;
- live calibration/performance dashboards;
- enrichment cost attribution;
- champion/challenger shadow comparison.

No claim of proven bookmaker-beating edge before sufficient prospective evidence.
Shadow collection does not weaken M6/M7 production-promotion gates.

## Implementation order guard

Do not jump directly from M0 to M12. A polished UI on an unverified data/model core is not progress.

However, thin UI prototypes may be used after M4/M5 to validate interaction design as long as they consume real contracts and do not create parallel fake data models.

## First coding milestone

Start now with **M0**, then M1. M0 must be deliberately small: package/test/governance foundation only. Once M0 verification is green, canonical persistence begins.
