# ElevenVector V1 Ingestion & Cache Pipeline

**Status:** Implementation blueprint

## Objective

Operationalise the cost-first S0→S4 funnel so normal usage depends primarily on stored canonical data and local computation rather than repeated provider calls.

## 1. Acquisition service contract

Every external request flows through one acquisition service with:
- provider adapter;
- request fingerprint;
- cache lookup;
- freshness/TTL policy;
- in-flight deduplication;
- quota/budget check;
- retry policy;
- provenance logging;
- usage ledger entry.

No UI route or model function calls provider adapters directly.

## 2. Request fingerprint

Fingerprint includes provider, endpoint, canonicalised query parameters and relevant API version. Credentials are excluded.

Equivalent requests deduplicate across jobs/card opens.

## 3. Cache layers

### L0 process/in-flight cache
Prevents concurrent identical calls.

### L1 canonical DB cache
Primary durable cache for parsed observations, fixtures, quotes and historical evidence.

### L2 raw payload cache
Optional/retention-policy dependent; used for debugging/re-normalisation where licensing permits.

The normal model reads L1, not provider payloads.

## 4. S0 Universe discovery

Input: target date/horizon.

Steps:
1. discover William Hill-listed football events through cheapest validated route;
2. canonicalise competition/fixture candidates;
3. apply ElevenVector prediction allowlist;
4. classify supporting-context competitions separately;
5. persist bookmaker-event mappings/1X2 snapshots;
6. expose `WH_CONFIRMED`/unverified state.

Output: daily primary fixture pool.

## 5. S1 local screen

No deep provider calls.

For each eligible fixture:
- load team latent state;
- build cheap feature snapshot from local history;
- compute baseline probabilities;
- join existing fresh 1X2 quote;
- calculate preliminary edge/quality;
- retain high-recall shortlist.

Fixtures clearly outside plausible actionability become cheap PASS candidates.

## 6. S2 structured enrichment

For shortlist only, fetch stale/missing high-value structured evidence according to EVI and data class:
- current lineup/projection evidence;
- availability/player state;
- schedule/context evidence not local;
- richer team/player stats where needed;
- BTTS/O-U William Hill markets selectively.

After each enrichment, normalise/persist and rebuild feature/prediction snapshot if evidence materially changed.

## 7. S3 context intelligence

Only decision-sensitive unresolved candidates proceed.

Structured/official sources first. Optional AI extraction only if unstructured evidence remains decision-relevant and passes cost preflight.

AI output becomes a timestamped evidence observation, never a direct probability override.

## 8. S4 near-kickoff

Scope restricted to:
- user-selected fixtures;
- WATCH/CANDIDATE/ACTIONABLE fixtures;
- current daily top selections.

Refresh:
- confirmed XI when available;
- critical availability changes;
- current odds;
- material context only when evidence changed.

Regenerate immutable prediction/decision snapshots rather than mutating previous stages.

## 9. Historical ingestion

Completed fixture evidence is ingested once, reconciled and then treated as durable.

For a newly covered team/competition, bootstrap required history in staged quota-aware batches. Cold-start bootstrap may span multiple days if free-tier quota requires it.

Production readiness does not justify quota bursts.

## 10. Incremental history update

After matches complete:
1. ingest final result;
2. ingest allowed match/team stats;
3. ingest lineups/player box if available/needed;
4. reconcile provider identity/status;
5. mark fixture historical evidence complete/partial;
6. update team/player feature materialisations;
7. update latent state incrementally.

Do not re-download the entire season.

## 11. Freshness scheduler

Scheduler uses domain TTL policy plus actionability state.

Examples:
- fixture schedule: periodic low-frequency refresh;
- current availability: only for relevant upcoming fixtures;
- odds: tighter near kickoff for candidates;
- historical completed data: no normal refresh.

A TTL expiry creates eligibility for refresh, not an unconditional request.

## 12. Provider routing

V1 routing remains configuration-driven.

Current validated direction:
- Odds-API.io: broad William Hill discovery/1X2;
- The Odds API: selective BTTS/O-U and fallback/verification;
- Highlightly: structured football evidence where empirically supported;
- other saved providers remain fallback/research until promoted.

Do not hard-wire routing into feature logic.

## 13. Quota reserve

Acquisition service maintains reserve thresholds by provider.

When threshold reached:
- stop low-EVI automatic enrichment;
- preserve user-selected/high-ranking/near-kickoff capacity;
- use cached/local state;
- activate validated fallback if available;
- do not auto-upgrade to paid plan.

## 14. Retry policy

Retry only transient failures and respect provider/rate semantics.

No tight loops on 429.

429 response:
- record quota/rate event;
- stop/reduce provider activity;
- schedule later according to reset information if available;
- degrade gracefully.

Authentication/invalid-parameter errors are not retried automatically.

## 15. Idempotency

Jobs should be safe to repeat.

Use observation/quote/request fingerprints and immutable timestamps to avoid duplicate rows while preserving genuinely new observations.

## 16. Material-change detection

Do not regenerate prediction snapshots because a provider returned the same value again.

Canonical observation hash/version determines whether feature-relevant evidence changed.

This reduces compute/storage noise.

## 17. Cost accounting

Each provider call records:
- cache miss reason;
- stage S0–S4;
- fixture/date scope;
- credits/requests;
- quota before/after when observable;
- estimated/actual monetary cost;
- whether result changed evidence/decision.

## 18. Local derivation rules

Once raw history exists, derive locally:
- last five;
- next three;
- rest/fatigue windows;
- Elo/team state;
- home/away splits;
- opponent-adjusted form;
- FEQ dimensions;
- model inference;
- ranking.

No provider endpoint is preferred over a reliable local derivation merely for convenience.

## 19. Cold-start plan

Cold start sequence:
1. identities/competition mapping;
2. fixtures/results;
3. minimum recent team history;
4. lineups/statistics for the history window according to data class;
5. player depth only as required;
6. feature/state materialisation;
7. shadow predictions.

Bootstrap quota is capped daily; incomplete bootstrap produces `LIMITED/DEGRADED` quality rather than spending through limits.

## 20. Verification

Required integration tests:
- cache hit makes zero provider calls;
- concurrent identical requests deduplicate;
- 429 triggers degradation and no retry storm;
- expired-but-irrelevant PASS fixture does not refresh;
- shortlist receives enrichment while non-shortlist does not;
- completed fixture is not refetched in normal operation;
- quote/prediction snapshots remain immutable;
- usage ledger reconciles provider call count;
- `.env.local` values never appear in logs/test snapshots.
