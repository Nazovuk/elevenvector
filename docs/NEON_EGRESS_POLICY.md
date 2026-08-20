# Neon Egress Policy

## M13.25 decision

Neon is a canonical persistence plane, not the research notebook, browser
read model, or general-purpose analytics warehouse. M13.25 hardens the access
boundary without querying production Neon, acquiring provider data, upgrading
Neon, or deploying.

The required operating posture is:

- target monthly transfer: `< 1 GB`;
- operating ceiling: `< 2 GB`;
- warning: `2.5 GB`;
- investigation: `3.5 GB`;
- emergency: `4.0 GB`;
- Free-plan hard limit: `5 GB`.

Crossing a band is an operational stop signal, not permission to upgrade or
continue spending. The exact Neon billable decomposition must come from Neon
telemetry; application estimates below are deliberately labelled estimates.

## Likely source of the prior 6.25 GB

The strongest explanation is repeated analytical replay, not one normal user
page:

| Source | Confidence | Evidence and control |
| --- | --- | --- |
| Full M6 research scans and independent reproduction | High | `ResearchDatasetBuilder.build()` reads completed fixtures and recomputes eligible features; the prior closure attempt spent about an hour in this path. Run from immutable local snapshots. |
| Full feature rebuilds and shadow activation preparation | High | `persist_feature_snapshots=True` and `prepare_team_specific_shadow_activation()` can repeat historical feature/history reads. Restrict to explicit cohorts and reuse local snapshots. |
| Wide artifact, prediction, market, and context projections | Medium | Several bounded reads still use `SELECT *` or JSON-heavy rows in `registry.py`, `persistence.py`, `market.py`, `context.py`, and `product_refresh.py`. Replace with named projections by workload. |
| Repeated product materialisation/retries | Medium | A long transaction can reread current fixtures and related market/context evidence; use short batch transactions and idempotent high-water marks. |
| Normal UI/browser traffic | Low to medium | The web pool is server-only, read-only, max three connections, and has a five-second statement timeout. Date and limit bounds exist, but Today and detail payloads remain wider than necessary. |

No exact percentage is asserted without provider telemetry.

## Read-path inventory and query contracts

Every production read must have an owner, purpose, explicit projection,
positive row bound, frequency, and environment. The pure contract validator
and application-payload estimator live in
`python/src/elevenvector_quantitative/egress.py`.

| Workload | Current path | Required contract |
| --- | --- | --- |
| Historical M6 research | `python/src/elevenvector_quantitative/research.py` / `ResearchDatasetBuilder.build` | One bounded export to a local immutable snapshot; no recurring hosted scan. |
| Shadow fitting/activation | `registry.py` / `prepare_team_specific_shadow_activation` | Consume the same local snapshot; never rebuild the full historical cohort as a side effect. |
| Feature refresh | `research.py`, `product_refresh.py`, feature/history queries | Explicit competition/date cohort, named columns, reuse cached snapshots, batch by cohort. |
| Product forecast materialisation | `product_refresh.py` / `_materialize_forecasts` | Current horizon only, named artifact columns, bounded fixture set, short idempotent batches. |
| Shadow evidence materialisation | `shadow.py` / `materialize_product_evidence` | Upcoming fixture IDs only; bounded market/context reads; no raw provider payloads. |
| Today board | `apps/web/src/lib/db.ts` / `getDailyFixtures`, `getTopSelections` | Date and decision limits are mandatory; return a compact card projection. |
| Fixture detail | `apps/web/src/lib/db.ts` / detail loaders | Lazy per-fixture read; no prefetch; named columns and bounded history. |
| Markets | `market.py`, `product_refresh.py`, `db.ts` | Latest quote/snapshot columns only; never select raw JSON for a card. |
| Registry/artifacts | `registry.py` | One artifact or explicitly limited compatible set; select metadata separately from fitted JSON. |
| Context/evidence | `context.py` | Fixture/team ID predicates, named columns, and no unbounded observation scan. |
| Provider cache/audit | `persistence.py` and audit tools | Exact fingerprint/response only for ingestion diagnostics; never part of a product read. |

`SELECT *` is prohibited for new production queries. Existing uses are bounded
technical debt and must be removed when the owning path is next changed.

## Runtime guardrails

- M6 hosted reads fail closed unless one explicit
  `--allow-production-read --export-snapshot` command is supplied.
- Snapshot mode opens no database connection and makes no provider call.
- Research database connections use autocommit so offline model compute cannot
  hold an idle transaction.
- Product reads remain server-only, read-only, date/fixture bounded, and
  statement-timeout constrained.
- Analytical work runs against local snapshots; production persistence is only
  for compact, idempotent materialisation after a separate gate.
- No raw provider response, market JSON, or fitted artifact blob is sent to a
  Today card or list when a compact column is sufficient.
- A quota warning stops retries and escalation. It does not trigger a Neon
  plan change, provider reacquisition, or an unbounded fallback query.

## Monthly transfer model

This is a planning model for application payloads, not a Neon measurement.
It excludes local snapshot files and provider calls. The normal case assumes
one compact response per listed operation per day unless stated otherwise.

| Scenario | Main assumptions | Estimated monthly transfer |
| --- | --- | ---: |
| Lean | 600 Today reads at 0.25 MB, 150 lazy details at 0.35 MB, 30 compact refreshes at 1.0 MB, 30 market reads at 0.8 MB, 30 materialisation batches at 1.0 MB, small admin traffic | ~0.4 GB |
| Expected | 1,200 Today reads at 0.35 MB, 300 details at 0.6 MB, 30 refreshes at 2 MB, 60 market reads at 1.5 MB, 30 materialisation batches at 3 MB, small admin traffic | ~1.0 GB |
| High normal | 2,000 Today reads at 0.5 MB, 600 details at 0.8 MB, 60 refreshes at 3 MB, 120 market reads at 2 MB, 60 materialisation batches at 5 MB, small admin traffic | ~2.3 GB |
| Stress | High-normal traffic plus repeated failed/retried jobs and oversized legacy projections | investigate before continuing; must remain below the 5 GB hard limit |

The expected case is acceptable only if local research removes full historical
scans and the product projections are compact. At 2.5 GB, stop nonessential
refreshes and inspect telemetry; at 3.5 GB, stop analytical and retry traffic;
at 4.0 GB, stop all nonessential reads and escalate.

## Telemetry minimum

For each database-backed workload, record only non-secret metadata: workflow,
environment, row count, projection name, duration, estimated application
payload bytes, cache hit/miss, and success/error class. The byte estimate must
be computed after projection and labelled as an application estimate. Compare
it with Neon usage at the monthly boundary; do not infer billed transfer from
row count alone.

## M13.25 boundary

This milestone is PASS only when the local snapshot contract, guards, query
contracts, and local tests are present. It does not claim production Neon
recovery, a current quota reading, a deployment, or a new provider acquisition.
