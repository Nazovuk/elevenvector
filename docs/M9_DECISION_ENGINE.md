# M9 Daily Funnel and Decision Engine

## Scope

M9 turns persisted canonical fixtures, M4 quality evidence, M7 prediction
snapshots and M8 market intelligence into a deterministic, auditable daily
decision set. It does not recompute probabilities or market edge, fetch a
provider, place a bet, size a stake, use AI, or implement M10 player/XI logic.

The active registry remains `NO_CHAMPION / INSUFFICIENT_EVIDENCE`. Production
runs therefore emit no `ACTIONABLE` selections. Research and shadow runs may
exercise the same policy but remain explicitly non-production.

## S0 to S4 funnel

- S0 accepts only scheduled senior-men fixtures on the exact canonical
  competition allowlist. All tier-one domestic leagues with active coverage
  are eligible; Championship, Ligue 2 and 2. Bundesliga are the only tier-two
  exceptions. William Hill state is an overlay and never defines the universe.
- S1 uses only local/cached FEQ, prediction and 1X2 market evidence. It is a
  conservative `UNVALIDATED_HIGH_RECALL_POLICY`; only definite data failures or
  complete negative-edge cases are removed. S1 performs no enrichment.
- S2 produces a demand-driven preflight plan. Cache hits cost zero, The Odds
  API is available only to survivors or user-selected fixtures, reserve limits
  block scarce calls, and any positive monetary cost is blocked.
- S3 consumes immutable M7/M8 snapshot references and their existing edge/EV.
- S4 applies hard blockers, the provisional actionability policy and ranking.

User-selected mode retains every selected eligible fixture through S1 so its
football analysis and PASS reasons remain visible. Cost and quota preflight
still applies. Automatic mode screens before selective enrichment.

## State and evidence policy

The append-only states are `PASS_DATA`, `PASS_MARKET`, `PASS_NO_EDGE`,
`PASS_UNCERTAINTY`, `WATCH`, `CANDIDATE`, `ACTIONABLE`, `WITHDRAWN` and
`EXPIRED`. Every snapshot has structured reason codes, an explicit `as_of`,
upstream IDs, policy versions and a deterministic content hash. A later state
references the prior snapshot; PostgreSQL prevents UPDATE and DELETE.

Hard blockers are evaluated before rank: identity/model/timestamp failures,
unsupported route, missing production champion, low FEQ, incomplete/stale/
conflicted/unconfirmed market, low BAQ and blocking integrity warnings.

FEQ stays the upstream football-evidence score. `baq-v1.0.0` independently
implements the six canonical M8-owned dimensions: bookmaker confirmation,
quote freshness, market completeness, market identity/overround validity,
provider consistency and prediction/quote timestamp integrity. It applies the
canonical weights and hard caps. Neither score is a probability or confidence.

## Provisional policy and ranking

`decision-v1.0.0-provisional-research` centralises per-market FEQ, BAQ, point
edge and EV thresholds. These defaults are not claimed profitable and must not
be tuned on the current small sample. Rigorous probability intervals do not yet
exist, so M9 never invents `p_lower`, conservative EV or R3. R2 is calibrated,
quality-supported point-edge evidence; R3 remains unavailable.

`decision-ranking-v1.0.0-lexicographic` orders only `ACTIONABLE` candidates by
robustness, FEQ, BAQ, EV, edge and stable identifiers. Forecast-confidence
ranking is separate from betting-opportunity ranking. Near ties are flagged.
At most five primary selections are returned, never a forced five. Only one
primary is allowed per fixture; alternate markets remain secondary with a
correlation reason.

## Cost contract

The permanent order is local persistence, local derivation, valid cache,
free-tier structured acquisition, then selective enrichment. M9 only plans;
it cannot execute transport. The provider-neutral summary reports used,
planned, known remaining, reserve, cache hits, real requests, blocks, monetary
cost and status. Normal mode is `FREE_ONLY / NO_AUTOMATIC_PAID_OPERATION`.
Unknown provider quota stays unknown.

The local planner is intentionally empty-data safe:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.decision \
  --date 2026-08-12 --mode production --dry-run
```

It prints `NO_PRODUCTION_CHAMPION`, zero production selections, zero provider
units and `£0.00`. Focused verification is network-free:

```sh
make decision-test PYTHON=.venv/bin/python
```
