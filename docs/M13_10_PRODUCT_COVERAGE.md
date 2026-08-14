# M13.10 Production Match Universe and Decision Coverage

> Historical milestone note: M13.10 established the five-league development
> pilot. M13.18 supersedes that pilot as product scope with the versioned full
> canonical target registry. The table below remains historical evidence only.

## Operational universe

The broad geography in `COVERAGE_UNIVERSE.md` remains the Gate 1 candidate
policy. Competitions are not operational merely because that policy names an
association or a provider catalogue contains a league. The currently approved,
empirically mapped `ACTIVE` product universe is exactly:

| Competition | Association | Tier | Highlightly league ID |
| --- | --- | ---: | --- |
| Championship | GB-ENG | 2 | `34824` |
| 2. Bundesliga | DE | 2 | `68013` |
| Ligue 2 | FR | 2 | `53546` |
| K League 1 | KR | 1 | `249276` |
| Eliteserien | NO | 1 | `88437` |

M13.10 does not promote the remaining unaudited candidate universe and does not
let William Hill define product coverage.

## Horizon and completeness

The product horizon is execution time through seven days ahead, inclusive of
the execution date. Fixture discovery uses exactly one bounded 100-row
Highlightly request for each governed league and date: five requests per date,
40 requests at most. This avoids unrelated global-feed pagination while keeping
the same protected ceiling. Every provider row is checked against exact
governed league ID and exact canonical league name. No substring or fuzzy
competition matching is permitted.

A completed fixture refresh is reused for six hours, including a six-hour
tolerance at the rolling horizon boundary. This makes unchanged intraday runs
consume zero fixture units while bounding the only possible far-edge staleness
to the same schedule TTL.

The latest append-only `product_refresh_runs` and `product_refresh_items` rows
retain the provider-visible denominator, canonical fixture link, exact identity
state and missing reason. A competition with no source fixture in the horizon
is explicit rather than treated as an ingestion failure. Existing provider
fixture identity is reused for reschedules; the first kickoff is retained in
`original_kickoff_at`.

## Coverage SLOs

These are observed metrics, not invented targets:

- fixture coverage: persisted expected fixtures / provider-visible covered fixtures;
- forecast coverage: legitimate current Shadow forecasts / persisted upcoming fixtures;
- team-specific coverage: strict B3 forecasts / persisted upcoming fixtures;
- William Hill coverage: current admissible complete 1X2 / persisted upcoming fixtures;
- decision coverage: fixtures with current structured Shadow decision state / persisted upcoming fixtures;
- rich analysis coverage: fixtures with both usable Last-5 histories, with schedule,
  H2H, context and XI reported independently.

System displays the current percentages, latest refresh and next daily schedule.
Today remains the decision board and never invokes a provider.

## Forecast and decision routing

Each fixture is retained regardless of downstream availability. Current feature
and context snapshots are built locally. Forecast routing is deterministic:

1. `Dixon–Coles · Team-specific` when the newest governed strict B3 artifact is
   compatible with competition, both teams, data class and stage;
2. `Independent Poisson · Pooled baseline` when the existing governed pooled
   artifact is compatible;
3. an explicit unavailable reason otherwise.

Current William Hill evidence is refreshed only when missing, aging, stale or
unknown. Fresh evidence causes no odds call. The existing M8 freshness, identity,
de-vig and quality rules remain authoritative. M9 Shadow thresholds are unchanged.
Fixtures without forecasts or markets still receive explicit persisted decision
states, and the Opportunities read model orders positive observational decisions
by the canonical robustness, FEQ, BAQ, EV and edge hierarchy rather than raw EV.

From `product-refresh-v1.4.0`, current decision evidence uses one temporal chain.
After bounded market acquisition, a stage-compatible fixture receives a new local,
market-independent feature and challenger prediction only when newly persisted
football evidence or a market timestamp is later than its prior prediction cutoff.
Market selection for comparison requires provider update (when present), observed,
retrieved and persistence timestamps all at or before the selected prediction
cutoff. An unchanged second run is idempotent and creates no replacement forecast.

## Operational commands

Read-only preflight:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.product_refresh \
  plan --environment production
```

Controlled live refresh:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.product_refresh \
  live --environment production
```

The preflight reports bounded fixture, history and market request maxima, units,
allowances, protected reserves, prediction synchronization, comparison, decision
and prospective-capture counts, and £0.00 expected cost before live execution.

Vercel Hobby permits a cron expression to run only once per day and provides
hour-level timing precision. The authenticated Python product endpoint therefore
runs daily at `03:17 UTC`. Intraday refresh is the controlled CLI above; no paid
scheduler or ungoverned web mutation endpoint is introduced. The outcome join
remains a separate lower-priority daily job.

## Governance invariants

- M2 remains the sole transport and quota boundary.
- Fixture, prediction, market, decision and refresh evidence remains append-only
  except the canonical fixture reschedule state allowed by M1.
- Historical availability and M13.9.1 market-freeze cutoffs are unchanged.
- No production champion, calibration artifact, AI runtime, automatic bet or
  paid fallback is created.
- External monetary cost is constrained to `£0.00`.
