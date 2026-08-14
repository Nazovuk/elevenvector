# M13.18 Full Canonical Football Universe

## Product boundary

The five M13.10 competitions were a development pilot, not product policy.
`canonical-football-universe-v1.0.0` now defines the target independently from
provider quota: Europe T1+T2, CONMEBOL T1, MLS, J1 League, K League 1 and Chinese
Super League. Only senior men's domestic leagues are eligible.

The executable registry is
`python/src/elevenvector_quantitative/competition_universe.py`; its persisted
read model is introduced by migration
`0016_m13_18_canonical_football_universe.sql`.

## Catalogue audit and classification

The provider catalogue was acquired through governed M2 `FREE_ONLY` acquisition
using `GET /leagues?season=2026&limit=100&offset=0`. Highlightly reports 551
current-season rows, so a complete catalogue requires six pages. The 2026-08-14
ledger allowed exactly one unit while preserving the 20-unit reserve: usage moved
from 79 to 80 at £0.00.

The acquired page and previously retained exact K League 1 and Süper Lig
catalogue identities support 38 active mappings. Two Welsh rows remain
`REVIEW_REQUIRED` because professional status is not established. Unacquired
country pages remain explicit `PROVIDER_UNAVAILABLE` targets with a quota reason;
they are not silently omitted and are not guessed active.

Classification is fail-closed. Exact provider ID, name, country code and active
season must match the explicit registry. Audited T3 rows and deterministic cup,
women, youth/reserve, friendly and international exclusions cannot enter the
product. Every other unknown row is `REVIEW_REQUIRED`.

## Fixture discovery

The refresh no longer performs league-count multiplied by date-count requests.
It requests the date-scoped match feed, paginates at most ten 100-row pages per
Europe/London product date, and filters locally by exact active registry ID and
exact provider name. Today through +7 London dates therefore has a conservative
80-request maximum, stopping earlier at provider pagination completion. Cache and
the protected free reserve remain authoritative; a blocked refresh delays
population but never changes registry scope.

All canonical fixtures are persisted before forecast, market, XI, context,
comparison or decision work. Today derives its competition filter from persisted
fixtures and summarizes matches, analysed fixtures, market-priced fixtures and
opportunities separately. Browser reads join the product-enabled registry and do
not contact providers.

## Governance retained

- no synthetic fixture, history or market evidence;
- no model refit, calibration change or M9 threshold change;
- no Production champion promotion;
- no paid operation, AI inference, betting or scheduler upgrade;
- external monetary cost remains £0.00.
