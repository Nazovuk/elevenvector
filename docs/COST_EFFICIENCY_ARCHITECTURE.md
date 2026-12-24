# ElevenVector Cost-Efficiency Architecture

**Status:** Canonical design constraint

## Objective

ElevenVector must target maximum prediction quality per unit of external cost, request budget, compute, storage and AI usage. Cost efficiency is not a later optimisation; it is a first-class architectural constraint.

The preferred design is the cheapest design that preserves materially equivalent predictive quality, robustness and user experience.

The default product must remain useful with **zero paid AI/API spend beyond already-held/free-tier services**. Paid or token-metered augmentation is optional and must never become an invisible prerequisite.

## 1. Cost hierarchy

For every capability prefer, in order:

1. already-stored canonical data;
2. locally derived features;
3. cached provider response still within freshness policy;
4. cheap/batched free-tier structured API;
5. selective provider request for shortlisted fixtures;
6. optional AI evidence extraction/synthesis;
7. paid provider only if a demonstrated quality gap cannot be solved legitimately with caching, modelling or another free source.

No paid dependency is justified merely because it is convenient or technically possible.

## 2. Zero-surprise spending rule

ElevenVector must never initiate a metered paid action whose maximum or conservative expected cost is unknown to the user/system policy.

Before any optional token-metered AI call or paid API operation, the system must be able to expose a preflight estimate containing at least:

- provider/model/service;
- operation purpose;
- estimated input tokens/units/requests;
- configured maximum output tokens/units where applicable;
- current published unit price stored in the cost catalogue;
- estimated low/base/high monetary cost;
- remaining daily/monthly budget;
- remaining provider quota;
- whether a free/local alternative exists;
- expected value-of-information reason;
- whether explicit user approval is required.

If pricing cannot be determined reliably, the paid action is blocked by default.

## 3. Cost catalogue

Maintain a versioned `CostCatalogue` rather than hard-coding prices in business logic.

Conceptual fields:

```text
CostCatalogueEntry {
  provider
  service_or_model
  billing_unit
  input_unit_price?
  output_unit_price?
  request_unit_price?
  free_allowance?
  currency
  effective_from
  observed_at
  source
  pricing_version
}
```

Prices change. Every preflight estimate records the pricing version used.

Subscription-based connectors may have zero marginal per-call monetary price but still have usage/rate limits; those limits must be displayed separately rather than pretending the resource is unlimited.

## 4. AI token preflight

Before a metered LLM request:

1. construct the intended prompt/evidence payload without sending it;
2. estimate input tokens with the provider/model tokenizer or a conservative compatible estimator;
3. apply a configured `max_output_tokens` ceiling;
4. calculate base and worst-case monetary estimates from the current cost catalogue;
5. compare against per-call, daily and monthly budgets;
6. show/record the estimate before execution;
7. block if any hard cap would be exceeded.

Conceptually:

`Cost_base = Tin_est * Pin + Tout_expected * Pout`

`Cost_max = Tin_est_high * Pin + Tout_max * Pout`

where prices are expressed per token after unit conversion.

Do not advertise a false exact cost when tokenisation/output length is uncertain. Show an estimate/range and a hard maximum where the API supports enforceable output limits.

## 5. Paid API preflight

For request-metered services estimate:

`Cost_request = endpoint_units * unit_price`

and show:
- requests/credits this operation will consume;
- quota remaining before and estimated after;
- monetary equivalent if the plan has a measurable marginal/overage price;
- whether the operation can be batched or served from cache.

If a service uses monthly prepaid credits, expose both **credit consumption** and the user's effective monetary cost basis where known.

## 6. Approval modes

Canonical spend modes:

- `FREE_ONLY` — no paid/metered action allowed;
- `ASK_BEFORE_PAID` — default recommended mode; show preflight and require explicit approval;
- `AUTO_WITHIN_CAPS` — optional; paid actions may run only inside explicit per-call/day/month hard caps;
- `PAID_DISABLED_BY_QUOTA` — budget exhausted; degrade gracefully.

A future UI must make the active mode obvious.

## 7. Hard budget hierarchy

Support independently configurable:

- per-call monetary cap;
- per-fixture deep-analysis cap;
- daily AI/API spend cap;
- monthly AI/API spend cap;
- provider request/credit reserve;
- automatic-mode cap;
- user-selected analysis cap.

Hard caps are enforcement controls, not notifications after money is spent.

No operation may split itself into multiple calls to evade a cap.

## 8. Cost ledger

Every external operation writes a cost/usage ledger entry:

```text
UsageLedgerEntry {
  operation_id
  fixture_id?
  provider
  endpoint_or_model
  reason
  cache_status
  estimated_units
  actual_units?
  estimated_cost
  actual_cost?
  currency
  pricing_version
  quota_before?
  quota_after?
  timestamp
  decision_stage
  approval_mode
}
```

Where providers return actual token/request usage, reconcile estimate versus actual.

The system must be able to answer: **what did today cost, what consumed the quota, and what value did it produce?**

## 9. Cost dashboard requirements

Internal/user settings should eventually show:

- today's spend;
- month-to-date spend;
- configured caps;
- spend by provider/model;
- free-tier quota remaining;
- AI tokens used;
- requests/credits used;
- cache hit rate;
- deep analyses performed;
- actionable selections produced;
- forecast/report operations with highest cost;
- projected month-end spend at current run rate.

Warnings occur before thresholds, e.g. 50/75/90/100%, not only after exhaustion.

## 10. Local-first computation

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

## 11. Immutable completed-match cache

Completed fixtures, reconciled scores, lineups and statistics become durable local evidence.

Once reconciled, do not refetch them during ordinary card opens or daily ranking runs.

Refresh completed matches only when:
- provider correction/reconciliation policy requires it;
- a data-integrity audit flags inconsistency;
- a newly added feature needs raw evidence not previously persisted.

Historical form should be a database query, not an API workflow.

## 12. Freshness tiers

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

## 13. Daily funnel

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

Any metered S3 action passes cost preflight first.

### S4 — Near-kickoff critical refresh

Only user-selected fixtures, WATCH/CANDIDATE/ACTIONABLE fixtures, and final Top selections receive near-kickoff refreshes such as confirmed XI/current odds.

## 14. Value-of-information gating

Before requesting expensive evidence ask:

`Can this information plausibly change the decision?`

Define approximate expected value of information (EVI):

`EVI = P(decision_changes | new_evidence) * expected_decision_value_change`

The exact EVI model may evolve, but the architectural rule is immediate:

- if a fixture is clearly `PASS_NO_EDGE`, do not spend requests researching its fifth injury detail;
- if a candidate is near the actionability boundary and rotation uncertainty is large, deeper evidence has high value;
- if confirmed XI cannot change ranking materially, avoid unnecessary polling.

A paid call additionally requires EVI to clear a higher policy threshold than a free-tier call.

## 15. Screening recall before savings

Cost reduction must not destroy candidate quality.

Track:

`S1_recall = final_actionable_candidates_retained / all_final_actionable_candidates`

Cost optimisation is accepted only if shortlist recall remains near the validated target.

A cheaper screen that misses valuable candidates is not efficient.

## 16. Request budgeting by provider

Each provider has an independent quota ledger:

- quota window;
- calls used;
- calls remaining;
- estimated cost per endpoint;
- reserved critical capacity;
- reset time;
- current degradation mode.

Provider budgets are never pooled conceptually because one exhausted service may have a working fallback.

## 17. Reserved quota

Never consume 100% of a scarce provider quota on low-priority discovery.

Reserve capacity for:
- user-selected deep analysis;
- high-ranking candidates;
- near-kickoff XI checks;
- odds refresh;
- provider anomaly recovery.

Example policy bands are provider-specific and empirically tuned.

## 18. Current odds-routing economy

Design direction from empirical Gate 1 tests:

- Odds-API.io: broad William Hill fixture discovery and 1X2 primary candidate;
- The Odds API: scarce quota used selectively for BTTS/O-U and verification/fallback;
- do not call The Odds API for every daily fixture merely because the endpoint exists.

The football shortlist is generated before scarce binary-market enrichment whenever possible.

## 19. Highlightly economy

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

## 20. AI usage policy

AI is optional augmentation, not mandatory inference infrastructure.

Never send routine deterministic calculations to external language models.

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

## 21. AI subscription connectors

Optional external language models subscription integration may reduce marginal API cost for personal use, but the core system must not assume a proprietary subscription session is always available.

AI adapters must expose:
- provider/model;
- invocation reason;
- evidence supplied;
- output schema;
- estimated tokens before execution;
- estimated monetary cost/range before execution where metered;
- actual token/cost usage where returned;
- timestamp;
- whether output affected a model feature or only narrative.

A subscription with no visible per-call price is still quota-constrained and must expose usage/limit state where available.

## 22. AI cache

AI extraction is cached by content hash + extraction schema version.

If the source text has not changed, do not pay tokens again.

Narrative generation can be regenerated cheaply from structured decision evidence, but source-analysis calls should be deduplicated.

## 23. Structured-before-AI rule

If the same fact exists reliably in structured data, use structured data.

Examples:
- confirmed lineup from sports feed > AI reading a preview article;
- suspension record from official/structured feed > inferred absence from prose;
- kickoff/weather API > AI guessing weather from city/date.

AI should solve unstructured ambiguity, not replace databases.

## 24. Compute economy

Most V1 models are cheap enough to run locally/serverlessly.

Prefer:
- incremental latent-state updates rather than full retraining for every page view;
- scheduled/background training rather than request-time training;
- vectorised score-matrix calculations;
- cached calibrated model artifacts;
- deterministic feature materialisation.

Do not run Bayesian MCMC or heavy hyperparameter search for live predictions if an offline fitted artifact can serve the same purpose.

## 25. Training economy

Heavy research workloads are separated from production inference.

Research may benchmark sophisticated models periodically.

Production should load frozen artifacts and perform low-cost inference.

Promotion requires evidence that additional model complexity earns enough forecast gain to justify its compute/maintenance cost.

## 26. Complexity budget

Every new module has two costs:
- computational/request cost;
- engineering/maintenance/data-dependency cost.

Module promotion therefore requires:

`predictive_gain > complexity_cost_threshold`

The threshold is qualitative initially and later quantified through latency/request/maintenance measurements.

A tiny log-loss gain that requires a paid data feed and fragile pipeline may be rejected.

## 27. Storage economy

Store canonical evidence necessary for reproducibility, model training and user experience.

Prefer compressed raw snapshots or selective raw retention when licensing permits.

Do not duplicate provider payloads across derived tables.

Derived features can often be recomputed from canonical raw observations; materialise only expensive/high-frequency derivations.

## 28. Request deduplication

Before every provider call check:
- identical request already in flight;
- valid cached response exists;
- another endpoint response already contains the required field;
- another provider already supplies authoritative evidence;
- user action really requires refresh.

Concurrent users/card opens must not multiply identical external requests.

## 29. Batch before per-entity calls

Prefer:
- date/global fixture query over one request per league;
- league/season query over one request per team;
- multi-event odds endpoint over event-by-event odds when quota economics are superior;
- bulk DB feature queries over player loops.

Per-player/per-team endpoints are reserved for evidence that cannot be obtained economically in bulk.

## 30. Progressive enrichment

Cards should open immediately from cached canonical state.

Fresh enrichment can update only when needed; UX must not block on every external source.

This improves both cost and perceived latency.

## 31. Failure/degradation modes

When a quota or monetary budget is low/exhausted:

1. keep local football model operational;
2. use cached evidence and expose freshness;
3. disable low-value enrichment;
4. reserve remaining free calls for critical candidates;
5. use fallback providers where legitimate;
6. block paid calls that exceed caps;
7. never fabricate fresh data.

A quota/budget failure cannot crash the prediction engine.

## 32. Cost observability

Every daily run should eventually report internal operations metrics:

- fixtures discovered;
- fixtures screened locally;
- fixtures deeply enriched;
- external calls by provider/endpoint;
- cache hit rate;
- AI calls/tokens;
- model inference count;
- estimated and actual monetary cost;
- candidates/actionable selections produced;
- requests per actionable selection.

Useful efficiency metric:

`CostPerActionable = total_external_cost / max(actionable_count, 1)`

Also track `requests_per_deep_analysis` and `AI_tokens_per_actionable`.

## 33. Quality-adjusted efficiency

Raw cost reduction is not the objective.

Track forecast/decision quality versus cost:

- log-loss improvement per 1,