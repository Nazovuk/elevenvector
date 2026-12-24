# P0 product continuity qualification — 2026-11-13

Baseline: `0bbaf71f8cd82627e1fcca80c88c1947ef1c482d` (remote main and canonical READY deployment independently verified). Isolated branch; unrelated authority/recovery work excluded.

## Proven failure and bounded correction

Production receipts `d2ebff4f-f692-4b0b-aca5-4a2d7ab29b73` and `fa3af073-2fbb-442c-a6f0-d7962efc4f23` repeatedly resumed decision/statistics ahead of features. Decision's 300,000-byte estimate plus the next owed statistics reservation of 420,000 exceeded usable capacity of 718,000; debt waited 13 then 14 cycles. A checkpoint could yield outside phase admission without recording the unvisited phases' debt.

The oldest owed phase now receives its own unchanged admission check when its additional downstream reservation cannot fit. Outer continuation records unvisited debt. Every resumed queue includes canonical phases, independently of whether statistics work exists. No budget, model, eligibility, quality or retry policy changes.

Weekly reads expose actual feature attempt state/time/retry and distinguish waiting, unavailable, failed, ineligible and completed evidence. Scope incompatibility does not falsely imply feature ineligibility.

## Current Production evidence (read-only, 15:00 UTC)

London November 9–15: 57 fixtures, bulletin COMPLETE. 14 feature snapshots and 9 Shadow forecasts; 56 governed decisions, all PASS_DATA in the baseline audit. Zero current market prices/complete intelligence. Of 43 missing features, none has a materialization attempt: 34 scheduled inside the forecast window, five outside, four completed past fixtures. This is unattempted evidence, not measured zero quality. No future scheduled market-policy-eligible fixtures were returned through November 30 by the bounded selector. Policy remains Championship/Ligue 2/2. Bundesliga.

## Genuine retained market qualification

Retained Odds-API.io response observed `2026-11-04T16:23:08.680021Z`, fingerprint `f1fb4bb8b15ad9a840b85736cf138304cf812d4928eb25533fc4410fe0572f39`, canonical response SHA256 `167c8a73ddb465c6c443f3aa0010ff1562dfe68298232b135ae90531c3773540`. Export hash independently matched. Raw provider payload remains private local evidence, not committed.

Actual Wrexham–Middlesbrough prices 4.40/3.90/1.67 and Bristol City–Wolves 3.25/3.30/2.15 were replayed unchanged through the existing normalizer, matching, immutable quote/snapshot persistence, de-vig, intelligence, BAQ and governed decisions in disposable PostgreSQL 17. Six quotes/two snapshots persisted; duplicate persistence retained one snapshot per fixture. Both responses were already STALE at acquisition. No fake fresh prices or model probabilities: NO_CHAMPION intelligence and PASS_DATA/PREDICTION_INCOMPATIBLE are expected.

Production itself contains the corresponding two COMPLETE/STALE snapshots and successful natural attempt outcomes. No corresponding intelligence/decision was found in the specifically inspected acquisition interval; isolated replay is not claimed as live downstream proof.

Local browser displayed actual retained WH prices, fair probabilities, STALE timestamp, BAQ40, unavailable forecast and deterministic Why. Local fixture IDs/registry were disposable scaffolding. No provider calls.

## Verification

- Clean disposable PostgreSQL 17: 299 passed, 38 established optional retained-capture skips; 599 non-database tests deselected.
- Focused integration: 35 passed; additional persisted-debt crash/restart sequence passed across three cycles.
- Fairness: market within first two opportunities; at least four first-feature services per cycle; 16 decision fixtures when admitted and at least 32 within three cycles. Resource deferrals retain debt.
- Weekly SQL: 7 passed. Weekly rendering: 8 passed.
- `make verify`: passed (599 non-database tests, lint/format, secret guard, repository sanity, typecheck).
- Production build and `git diff --check`: passed.
- Candidate desktop 1440×1000/mobile390×844: seven dated groups, no horizontal overflow; match and Why work.
- Existing Production real Leganes–Burgos Shadow: 22.3/31.4/46.3, FEQ47, BAQ0, truthful PASS_DATA and absent WH.

Limits remain 45 seconds, 750,000 application bytes, four provider calls and Highlightly reserve20. No migrations, recovery, champion or fabricated evidence. Release adoption and natural post-release progress require separate live verification; this document qualifies the candidate only.
