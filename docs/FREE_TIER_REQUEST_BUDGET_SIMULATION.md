# ElevenVector Free-Tier Request-Budget Simulation

**Status:** Pre-freeze operational validation specification

## Objective

Prove that representative daily ElevenVector operation is sustainable within free-tier/provider quotas before production coding. Estimates alone are insufficient.

## 1. Inputs

Simulation uses real provider quotas and observed endpoint costs where available:
- Highlightly request budget/plan;
- Odds-API.io request/credit rules;
- The Odds API monthly request budget;
- football-data/TheSportsDB fallback usage if retained;
- optional AI budget separately.

Never assume all providers count calls identically.

## 2. Representative day classes

Replay/simulate at least:
- quiet weekday;
- normal weekday;
- busy European weekday;
- normal weekend;
- peak weekend;
- international/cup-heavy day.

Use the approved competition universe and William Hill-listed pool rather than arbitrary fixture counts.

## 3. Pipeline stages measured

For each day record:
- S0 fixtures discovered;
- fixtures surviving league/William Hill filter;
- S1 local screens;
- S2 shortlist size;
- structured enrichment calls by endpoint/provider;
- S3 context/AI candidates;
- S4 near-kickoff refresh count;
- user-selected deep analyses added;
- cache hits/misses;
- retries/errors.

## 4. Scenarios

At minimum test:

### A — automatic free-only
No paid/AI calls. Normal daily scan and ranking.

### B — automatic + near-kickoff
Top/WATCH/CANDIDATE fixtures receive final refresh.

### C — user-selected stress
Automatic day plus several manually requested deep fixture analyses.

### D — provider degradation
One scarce provider reaches reserve threshold or fails; system must degrade gracefully.

## 5. The Odds API constraint

Because empirical plan quota observed in current setup is scarce relative to broad daily universes, The Odds API must not enrich every fixture.

Simulation must measure how many BTTS/O-U calls occur after S1/S2 filtering and project monthly usage:

`monthly_projected = sum(representative_day_usage * expected_day_frequency)`

Maintain a reserve for manual analyses and near-kickoff refreshes.

## 6. Highlightly constraint

Persist completed/history evidence locally. Simulation assumes ordinary daily predictions do not refetch immutable historical match data.

Count only current/stale decision-relevant enrichment plus scheduled ingestion needed to keep the local store current.

## 7. Cache model

Report results under realistic cache states:
- cold-start day;
- warm steady-state;
- partial provider/schema refresh.

Production sustainability is judged primarily on steady-state but cold-start bootstrap cost must be separately planned.

## 8. Acceptance metrics

Track:
- calls/day/provider;
- credits/day/provider;
- projected calls/month;
- quota reserve percentage;
- cache hit rate;
- deep analyses per day;
- requests per deep analysis;
- requests per actionable selection;
- shortlist recall;
- actionable selection count;
- zero-cost core operation success.

## 9. Provisional acceptance targets

Targets are validated/refined empirically, but design intent is:
- normal automatic day completes with no paid dependency;
- The Odds API projected monthly usage remains below plan with meaningful reserve;
- user-selected analyses remain possible after automatic runs;
- no provider routinely exceeds 75-80% of monthly quota under expected usage;
- S1 shortlist preserves near-complete recall of eventual actionable candidates;
- clear PASS fixtures consume negligible deep-enrichment budget.

## 10. Failure response

If simulation fails, optimise in canonical order:
1. deduplicate;
2. improve caching;
3. batch;
4. derive locally;
5. tighten S2 enrichment using recall-safe screen;
6. reduce low-value refresh frequency;
7. use free fallback;
8. only then assess paid upgrade with preflight business case.

## 11. Cost output

Even when all calls are free-tier, show quota consumption as a scarce-resource cost. If optional paid services are introduced, simulation also outputs daily/monthly monetary low/base/high estimates and hard-cap compatibility.

## 12. Required artifact before implementation freeze

Produce a machine-readable simulation report with:
- date/day class;
- actual fixture pool;
- calls by provider/endpoint;
- quota before/after;
- cache statistics;
- shortlisted/actionable IDs;
- projected monthly usage;
- acceptance/failure reasons.

Gate passes only after representative empirical runs demonstrate sustainable operation.
