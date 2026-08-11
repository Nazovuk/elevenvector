# ElevenVector Cost-Efficiency Architecture

**Status:** Canonical design constraint

## Objective

ElevenVector must target maximum prediction quality per unit of external cost, request budget, compute, storage and AI usage. Cost efficiency is not a later optimisation; it is a first-class architectural constraint.

The preferred design is the cheapest design that preserves materially equivalent predictive quality, robustness and user experience.

## 1. Cost hierarchy

For every capability prefer, in order:

1. already-stored canonical data;
2. locally derived features;
3. cached provider response still within freshness policy;
4. cheap/batched free-tier structured API;
5. selective provider request for shortlisted fixtures;
6. optional AI evidence extraction/synthesis;
7. paid provider only if a demonstrated quality gap cannot be solved legitimately with caching, modelling or another free source.

No paid dependency is justified merely because it is convenient.

## 2. Local-first computation

The following should normally be computed locally once sufficient raw history exists:

- last 5 display history;
- rolling 5/10/15-match form;
- opponent-adjusted form;
- home/away strength;
- Elo/result strength;
- attack/defence latent states;
- rest days;
- next-three schedule extraction;
- fixture congestion;
- player minute loads;
- suspension counters when rules/data allow;
- lineup baseline strength;
- model predictions;
- calibration;
- score simulations;
- market correlation;
- ranking/decision policy.

Repeated API calls for information derivable from stored observations are prohibited.

## 3. Immutable completed-match cache

Completed fixtures, reconciled scores, lineups and statistics become durable local evidence.

Once reconciled, do not refetch them during ordinary card opens or daily ranking runs.

Refresh completed matches only when:
- provider correction/reconciliation policy requires it;
- a data-integrity audit flags inconsistency;
- a newly added feature needs raw evidence not previously persisted.

Historical form should be a database query, not an API workflow.

## 4. Freshness tiers

Use domain-specific TTLs to avoid waste.

### Very durable
- completed result;
- reconciled historical statistics;
- historical lineups;
- historical H2H.

### Slow-changing
- competition metadata;
- stadium/venue;
- player profile;
- historical transfer record;
- provider capability profile.

### Medium-changing
- squad registration;
- current transfer state;
- manager;
- season schedule.

### Fast-changing
- injury/availability;
- projected XI;
- current news/context;
- weather near kickoff;
- bookmaker odds.

Only fast-changing evidence deserves frequent refresh.

## 5. Daily funnel

Canonical automatic daily operation:

### S0 — Universe discovery

Use the cheapest provider capable of confirming William Hill-listed fixtures inside approved competitions. Local filtering removes excluded leagues.

Output: daily fixture pool.

### S1 — Local cheap screen

For every pool fixture use cached/local evidence:
- latent team strength;
- opponent-adjusted recent form;
- home/away state;
- basic schedule/rest;
- cached squad/player state;
- available 1X2 price.

No expensive per-player AI/news workflow.

Output: high-recall shortlist.

### S2 — Selective structured enrichment

Only shortlisted matches receive missing/high-value structured evidence:
- fixture-specific player/lineup information;
- richer match/player statistics if not cached;
- next fixtures/rotation context if unavailable locally;
- current availability evidence;
- BTTS/O-U odds where needed.

### S3 — Selective context intelligence

Only candidates whose actionability can materially change receive deeper current-context research:
- official club/manager evidence;
- rotation hints;
- critical injury uncertainty;
- unusual tactical/competition context;
- optional AI extraction/synthesis.

### S4 — Near-kickoff critical refresh

Only user-selected fixtures, WATCH/CANDIDATE/ACTIONABLE fixtures, and final Top selections receive near-kickoff refreshes such as confirmed XI/current odds.

## 6. Value-of-information gating

Before requesting expensive evidence ask:

`Can this information plausibly change the decision?`

Define approximate expected value of information (EVI):

`EVI = P(decision_changes | new_evidence) * expected_decision_value_change`

The exact EVI model may evolve, but the architectural rule is immediate:

- if a fixture is clearly `PASS_NO_EDGE`, do not spend requests researching its fifth injury detail;
- if a candidate is near the actionability boundary and rotation uncertainty is large, deeper evidence has high value;
- if confirmed XI cannot change ranking materially, avoid unnecessary polling.

## 7. Screening recall before savings

Cost reduction must not destroy candidate quality.

Track:

`S1_recall = final_actionable_candidates_retained / all_final_actionable_candidates`

Cost optimisation is accepted only if shortlist recall remains near the validated target.

A cheaper screen that misses valuable candidates is not efficient.

## 8. Request budgeting by provider

Each provider has an independent quota ledger:

- quota window;
- calls used;
- calls remaining;
- estimated cost per endpoint;
- reserved critical capacity;
- reset time;
- current degradation mode.

Provider budgets are never pooled conceptually because one exhausted service may have a working fallback.

## 9. Reserved quota

Never consume 100% of a scarce provider quota on low-priority discovery.

Reserve capacity for:
- user-selected deep analysis;
- high-ranking candidates;
- near-kickoff XI checks;
- odds refresh;
- provider anomaly recovery.

Example policy bands are provider-specific and empirically tuned.

## 10. Current odds-routing economy

Design direction from empirical Gate 1 tests:

- Odds-API.io: broad William Hill fixture discovery and 1X2 primary candidate;
- The Odds API: scarce quota used selectively for BTTS/O-U and verification/fallback;
- do not call The Odds API for every daily fixture merely because the endpoint exists.

The football shortlist is generated before scarce binary-market enrichment whenever possible.

## 11. Highlightly economy

Highlightly should be treated as a structured football evidence source, not a page-view API.

Persist useful responses locally:
- completed fixtures;
- lineups;
- stats;
- box scores;
- player summaries;
- player historical statistics;
- transfers/injury history;
- competition identity/capability observations.

Current fixture-specific refreshes are demand-driven.

## 12. AI usage policy

AI is optional augmentation, not mandatory inference infrastructure.

Never send routine deterministic calculations to ChatGPT/Gemini.

AI is eligible for:
- extracting structured evidence from current unstructured news/official text;
- reconciling ambiguous contextual statements;
- summarising decision drivers for user-facing analysis;
- exceptional tactical/context research.

AI is not used for:
- Poisson calculations;
- rolling averages;
- ranking arithmetic;
- fixture filtering;
- deterministic injury-date parsing where structured data exists;
- repeated analysis of unchanged evidence.

## 13. AI subscription connectors

Optional ChatGPT/Gemini subscription integration may reduce marginal API cost for personal use, but the core system must not assume a proprietary subscription session is always available.

AI adapters must expose:
- provider/model;
- invocation reason;
- evidence supplied;
- output schema;
- token/cost estimate where measurable;
- timestamp;
- whether output affected a model feature or only narrative.

## 14. AI cache

AI extraction is cached by content hash + extraction schema version.

If the source text has not changed, do not pay tokens again.

Narrative generation can be regenerated cheaply from structured decision evidence, but source-analysis calls should be deduplicated.

## 15. Structured-before-AI rule

If the same fact exists reliably in structured data, use structured data.

Examples:
- confirmed lineup from sports feed > AI reading a preview article;
- suspension record from official/structured feed > inferred absence from prose;
- kickoff/weather API > AI guessing weather from city/date.

AI should solve unstructured ambiguity, not replace databases.

## 16. Compute economy

Most V1 models are cheap enough to run locally/serverlessly.

Prefer:
- incremental latent-state updates rather than full retraining for every page view;
- scheduled/background training rather than request-time training;
- vectorised score-matrix calculations;
- cached calibrated model artifacts;
- deterministic feature materialisation.

Do not run Bayesian MCMC or heavy hyperparameter search for live predictions if an offline fitted artifact can serve the same purpose.

## 17. Training economy

Heavy research workloads are separated from production inference.

Research may benchmark sophisticated models periodically.

Production should load frozen artifacts and perform low-cost inference.

Promotion requires evidence that additional model complexity earns enough forecast gain to justify its compute/maintenance cost.

## 18. Complexity budget

Every new module has two costs:
- computational/request cost;
- engineering/maintenance/data-dependency cost.

Module promotion therefore requires:

`predictive_gain > complexity_cost_threshold`

The threshold is qualitative initially and later quantified through latency/request/maintenance measurements.

A tiny log-loss gain that requires a paid data feed and fragile pipeline may be rejected.

## 19. Storage economy

Store canonical evidence necessary for reproducibility, model training and user experience.

Prefer compressed raw snapshots or selective raw retention when licensing permits.

Do not duplicate provider payloads across derived tables.

Derived features can often be recomputed from canonical raw observations; materialise only expensive/high-frequency derivations.

## 20. Request deduplication

Before every provider call check:
- identical request already in flight;
- valid cached response exists;
- another endpoint response already contains the required field;
- another provider already supplies authoritative evidence;
- user action really requires refresh.

Concurrent users/card opens must not multiply identical external requests.

## 21. Batch before per-entity calls

Prefer:
- date/global fixture query over one request per league;
- league/season query over one request per team;
- multi-event odds endpoint over event-by-event odds when quota economics are superior;
- bulk DB feature queries over player loops.

Per-player/per-team endpoints are reserved for evidence that cannot be obtained economically in bulk.

## 22. Progressive enrichment

Cards should open immediately from cached canonical state.

Fresh enrichment can update only when needed; UX must not block on every external source.

This improves both cost and perceived latency.

## 23. Failure/degradation modes

When a quota is low/exhausted:

1. keep local football model operational;
2. use cached evidence and expose freshness;
3. disable low-value enrichment;
4. reserve remaining requests for critical candidates;
5. use fallback providers where legitimate;
6. never fabricate fresh data.

A quota failure cannot crash the prediction engine.

## 24. Cost observability

Every daily run should eventually report internal operations metrics:

- fixtures discovered;
- fixtures screened locally;
- fixtures deeply enriched;
- external calls by provider/endpoint;
- cache hit rate;
- AI calls/tokens;
- model inference count;
- estimated monetary cost;
- candidates/actionable selections produced;
- requests per actionable selection.

Useful efficiency metric:

`CostPerActionable = total_external_cost / max(actionable_count, 1)`

Also track `requests_per_deep_analysis` and `AI_tokens_per_actionable`.

## 25. Quality-adjusted efficiency

Raw cost reduction is not the objective.

Track forecast/decision quality versus cost:

- log-loss improvement per 1,000 requests;
- actionable-candidate recall per request;
- CLV improvement per deep-enrichment call;
- calibration improvement per added feature module;
- AI-context module ablation versus token cost.

This makes cost/quality trade-offs empirical.

## 26. User-selected mode

When the user explicitly requests a fixture analysis, it receives higher budget priority than automatic low-ranked fixtures.

Still reuse cache/local calculations first.

Only missing/stale decision-critical evidence triggers external calls.

## 27. Automatic mode

Automatic daily scan has a strict cost ceiling and funnel.

It must not behave like `analyse every match deeply`.

A default automatic day should be dominated by local computation and a small number of selective current-evidence calls.

## 28. Free-tier acceptance target

The personal-use product is considered cost-architecture successful when representative live-day simulations demonstrate:

- approved William Hill universe discovered reliably;
- local/cached S1 screen covers all fixtures;
- deep analysis limited to a small fraction of fixtures;
- Top selections can be produced without paid sports-data dependency;
- scarce The Odds API quota remains sustainable monthly;
- enough quota remains for user-selected and near-kickoff updates;
- AI usage can be zero on ordinary days without breaking core predictions;
- provider exhaustion degrades gracefully.

## 29. Paid-upgrade rule

A paid service is considered only after documenting:

1. the exact unresolved capability gap;
2. current free-source failure evidence;
3. expected predictive/operational benefit;
4. monthly cost;
5. cheaper alternatives attempted;
6. measurable acceptance criterion for the upgrade.

No subscription by default.

## 30. Canonical optimisation order

When cost pressure appears, optimise in this order:

1. eliminate duplicate requests;
2. improve caching;
3. compute locally;
4. batch queries;
5. reduce refresh frequency according to freshness value;
6. improve S1 shortlist precision while preserving recall;
7. add legitimate free/fallback providers;
8. reduce optional AI usage;
9. simplify low-value modules;
10. only then consider paying.

## 31. Non-negotiable prohibitions

- No API call on every card render.
- No refetching immutable history for routine analysis.
- No expensive enrichment of clear PASS fixtures.
- No AI call for deterministic arithmetic.
- No consuming scarce odds quota on irrelevant fixtures.
- No full model retraining at prediction request time.
- No paid provider merely to avoid engineering caching/normalisation correctly.
- No hiding degraded freshness when quota is exhausted.

## 32. Relationship to model quality

Cost efficiency must never silently lower prediction integrity.

If a cost-saving route materially worsens calibration, shortlist recall or critical evidence quality, it fails validation.

ElevenVector optimisation objective is therefore conceptually:

`maximise predictive/decision utility subject to cost <= budget`

not:

`minimise cost regardless of quality`.
