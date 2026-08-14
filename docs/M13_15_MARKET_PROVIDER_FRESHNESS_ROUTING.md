# M13.15 Market provider freshness routing

## Decision

The bounded 2026-08-14 audit proved that the existing canonical The Odds API
route can provide materially fresher, compatible William Hill 1X2 evidence for
the four high-FEQ Ligue 2 fixtures. Routing is therefore justified for that
audited scope. Model probabilities, FEQ, BAQ, M9 thresholds, bookmaker identity,
and freshness semantics remain unchanged.

## Governed universe before acquisition

The current seven-day universe contained 43 fixtures and 33 forecasts. The
pre-call provider matrix classified four fixtures as FEQ >= 70 with stale
Odds-API.io William Hill evidence, 16 as forecast plus stale market, 13 as
forecast plus no market, and 13 as unsupported by the current Odds-API.io
competition route. The Odds API advertised active sport keys for Championship,
2. Bundesliga, Ligue 2, K League 1, and Eliteserien. No The Odds API fixture
mapping or market snapshot existed before the audit.

## Credential and economics

The server-side credential variable is `THE_ODDS_API_KEY`. It was configured
locally and absent from Vercel Production at audit start. A governed M2
`/sports` probe validated the credential and reported 497 credits remaining;
the provider documents that endpoint as zero-credit. The canonical reserve is
250 of the 500-credit free allowance.

The initial critical audit used one `soccer_france_ligue_two` `h2h` request,
region `uk`, exact bookmaker `williamhill`, at one credit. A safe-output spelling
filter omitted Saint-Étienne from the displayed subset, so one disclosed
corrective request was required. Final remaining provider credits were 495.
External monetary cost was `£0.00`.

## Critical evidence

| Fixture | Odds-API.io source time | The Odds API source time | The Odds API 1X2 | Result |
| --- | --- | --- | --- | --- |
| Guingamp–Boulogne | 13:46:06.136Z | 15:41:37Z | 1.80 / 3.25 / 4.40 | The Odds API fresher |
| Nancy–Montpellier | 05:22:43.600Z | 15:41:37Z | 2.62 / 3.20 / 2.50 | The Odds API fresher |
| Reims–Dunkerque | 12:08:23.756Z | 15:41:37Z | 1.80 / 3.50 / 4.00 | The Odds API fresher |
| Saint-Étienne–Clermont | 13:19:51.572Z | 15:42:41Z | 1.44 / 4.40 / 6.00 | The Odds API fresher |

Every returned event had exact kickoff `2026-08-14T18:45:00Z`, bookmaker key
`williamhill`, bookmaker title `William Hill`, complete `h2h`, and matching
bookmaker and market `last_update`. The source timestamp is provider-supplied
bookmaker/market update time; retrieval time remains separate.

## Routing policy

`product-refresh-v1.3.0` sends only non-fresh Ligue 2 fixtures at or above the
unchanged M9 FEQ floor to The Odds API after free-credit and 250-credit reserve
preflight. Existing fresh evidence causes no request. Other current routes stay
on Odds-API.io until equivalent fixture-level evidence justifies expansion.

Each provider snapshot remains immutable and separate. Current evidence
selection compares the latest complete snapshot per provider, selects by
provider source timestamp, and uses the existing trusted-provider tie break
only when timestamps are equivalent. Material fair-probability disagreement
above the unchanged tolerance is `CONFLICTED`; prices are never averaged.
The selected market-intelligence row references its exact market snapshot, and
the product-refresh run persists the acquisition route and reason.

Prospective freeze selection applies the same per-provider source-time and
conflict policy while retaining the existing prediction-cutoff checks. It does
not rewrite historical prospective observations.
