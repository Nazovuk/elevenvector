# M8 William Hill Market Intelligence

## Scope and separation

M8 introduces immutable William Hill market evidence downstream of the M7
intrinsic prediction snapshot. Market prices are never M4 features, M5 model
inputs, M6 training data, or fields in M7 raw prediction snapshots. M8 creates
separate quote, market-snapshot and market-intelligence records. It does not
rank opportunities, select bets, assign ACTION/WATCH/PASS, stake, or recommend.
Those concerns remain unassigned to M9.

The production registry still reports `NO_CHAMPION / INSUFFICIENT_EVIDENCE`.
A complete market can therefore expose its offered price, proportional fair
benchmark and freshness while production model probability, edge and EV remain
absent. Explicit research or shadow prediction snapshots can be compared only
under their labelled non-production scope.

## Provider roles and identity

- Odds-API.io is the broad William Hill fixture-confirmation and 1X2/`ML`
  route. M8 does not infer BTTS or totals support from it.
- The Odds API is the selective William Hill `h2h`, `btts` and `totals` route.
  Canonical totals accept exactly line 2.5.
- Highlightly is not a bookmaker-price source.

Both frozen provider shapes normalize through M2 `AcquisitionResult`; the M8
module has no transport or credential access. Canonical bookmaker identity is
`WILLIAM_HILL`, while the original provider bookmaker key is retained.

Every quote requires a verified provider `FIXTURE` mapping plus exact canonical
competition, home team, away team, orientation, provider event ID and bounded
kickoff agreement. Substring/fuzzy matching and silent home/away reversal are
rejected. PostgreSQL repeats the verified fixture/link checks.

## Evidence and immutable persistence

`WH_CONFIRMED`, `WH_ASSUMED` and `WH_UNAVAILABLE` are stored independently at
fixture and market scope. Missing bookmaker/market responses, unsupported
markets, unqueried evidence and quota blocks remain `WH_ASSUMED`.
`WH_UNAVAILABLE` requires explicit, reliable live evidence in both Python and
PostgreSQL; catalogue gaps cannot create it.

Migration `0006_m8_market_intelligence.sql` adds append-only:

- `william_hill_evidence_observations`;
- `market_quote_observations`;
- `market_snapshots`;
- `market_intelligence_snapshots`.

Quote rows preserve fixture, canonical market/outcome/line, decimal odds,
provider event/bookmaker/market identity, verified mapping, provider timestamp
state, separate observed/retrieved timestamps, optional M2 request/usage links,
evidence, schema version and deterministic hash. New prices create new rows.
UPDATE and DELETE are blocked for all M8 evidence/snapshot tables.

A market snapshot groups one coherent provider observation. 1X2 requires
HOME/DRAW/AWAY; BTTS requires YES/NO; `TOTAL_GOALS_2_5` requires OVER/UNDER at
2.5. Incomplete markets retain the available quotes but have no overround,
de-vigged probabilities, edge or EV. No counterpart price is fabricated.

## De-vig, overround and comparison

M8 assigns `proportional-devig-v1.0.0`, the canonical fallback until sufficient
historical William Hill evidence can justify another method. For decimal odds
`o_i`:

```text
q_i = 1 / o_i
overround = sum(q_i) - 1
p_market_i = q_i / sum(q_i)
```

Only finite numeric decimal odds greater than 1.0 are valid. Complete fair
probabilities must sum to one within `1e-10`. Negative and extreme overrounds
are explicit diagnostics; values outside the versioned safety range are
rejected instead of normalized silently. The de-vigged value is a market
benchmark, never labelled truth.

For an equivalent market/outcome and compatible M7 snapshot:

```text
edge = p_model - p_market_fair
edge_pp = 100 * edge
model_fair_odds = 1 / p_model
EV = p_model * offered_decimal_odds - 1
```

Compatible calibrated domain probabilities are preferred. If absent, raw
probability is usable only when the caller explicitly allows fallback and the
snapshot records `RAW`. Every result records `RAW`, `CALIBRATED` or `NONE`.
Positive edge/EV remains descriptive evidence, not a recommendation.

## Freshness, conflict and selective cost routing

`market-freshness-v1.0.0` implements the canonical stage-sensitive William Hill
TTL bands and emits `FRESH`, `AGING`, `STALE` or `UNKNOWN`. Provider update time
is preferred where supplied and retrieval time remains separately persisted.
TTL expiry does not trigger acquisition itself.

Equivalent provider snapshots coexist. M8 selects freshest valid evidence,
then the trusted route for that market, and never averages. A versioned fair-
probability tolerance marks material disagreement `CONFLICTED`; this and the
stored completeness/freshness/identity states are the M8 market-quality inputs
for later BAQ policy. M8 does not turn them into actionability.

Current selection compares the latest immutable snapshot per provider using
provider update time (or retrieval only when source time is absent). The exact
selected snapshot remains the provenance reference for downstream market
intelligence. `product-refresh-v1.3.0` may acquire The Odds API for the audited
high-FEQ Ligue 2 stale-evidence route, but acquisition routing never receives
model edge or EV.

The routing planner accepts one exact fixture/event and an explicit market set.
It is cache-first, estimates one request plus The Odds API market-credit usage,
and contains no all-daily-fixture method. The dry-run CLI prints the preflight;
`--live` is deliberately blocked because execution remains governed by M2:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.market \
  --provider the_odds_api \
  --fixture 10000000-0000-0000-0000-000000000001 \
  --provider-event-id toa-event-17 \
  --market btts --market total_goals_2_5 --dry-run
```

Focused verification is network-free:

```sh
make market-test PYTHON=.venv/bin/python
```

All provider cases use frozen payloads, read no credentials, consume no quota,
invoke no AI and have external monetary cost `£0.00`.
