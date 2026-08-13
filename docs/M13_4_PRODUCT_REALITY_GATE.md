# M13.4 Product Reality Gate

## Outcome

M13.4 exposes existing, persisted Shadow football intelligence without weakening
the production boundary. Production remains the default product mode and stays
empty while the registry reports `NO_CHAMPION`. Shadow forecasts are raw,
uncalibrated challenger evidence and are labelled **not production validated**.

This milestone adds no provider, weather, manager, AI, staking, auto-betting,
paid action, champion assignment, calibration claim, or performance claim.

## Pre-implementation production audit

The exact next-12 matrix on 2026-08-13 contained:

- 12 scheduled fixtures across Ligue 2, Championship and 2. Bundesliga;
- 12/12 persisted William Hill 1X2 snapshots, 36 quotes total;
- 10 `MODEL_BASIC / EARLY` routes and two `MODEL_DEGRADED / EARLY` routes;
- nine Ligue 2 fixtures with one prior result per team, one 2. Bundesliga
  fixture with one prior result per team, and two Championship fixtures with
  zero prior results per team;
- 12/12 persisted M11 context snapshots and 0/12 M10 XI snapshots;
- one fixture with existing shadow forecasts and zero shadow model-market
  comparisons or M9 decisions.

The former M13.1 artifact was compatible only with Guingamp–Boulogne. Eight
other Ligue 2 basic-route fixtures failed fitted-team scope, the 2. Bundesliga
fixture was outside the 48-hour EARLY window, and the two Championship fixtures
correctly remained degraded because mandatory team history was unavailable.

## Governed provisional model route

The hosted M6 dataset contains 140 completed fixtures, of which exactly 76 are
timestamp-safe and M6-eligible: 63 Eliteserien and 13 K League 1. M13.4 fits
only those 76 rows. The immutable artifact records the exact eligible-sample
fingerprint, cutoff, training competitions, 28 training teams, inference scope,
fixed configuration and source commit.

The route is the existing `B2_INDEPENDENT_POISSON` family with the fixed M13
180-day half-life and L2 penalty 1.0. It uses complete shrinkage to one pooled
competition prior across the explicitly listed active domestic-league scope;
fixture-team attack and defence effects are zero-prior values. This permits a
transparent broad baseline for unseen basic-route teams without using their
target William Hill prices or inventing a data fallback. `MODEL_DEGRADED`
fixtures remain blocked.

Governance metadata remains:

- role `CHALLENGER` and artifact status `SHADOW_ELIGIBLE`;
- `INSUFFICIENT_EVIDENCE_FOR_PRODUCTION`;
- calibration `UNAVAILABLE`;
- fixed configuration, not selected on performance;
- no production promotion allowed and no performance claimed.

## Persisted Shadow product evidence

The ordinary M13 scheduler remains the only creator of prospective observations
and enforces real wall-clock stage windows. M13.4 does not backdate observations.
An existing prediction can still be displayed even when its prospective stage
was captured earlier; prediction existence and prospective validity remain
separate facts.

For every latest compatible challenger prediction, the local product
materializer consumes the latest immutable William Hill snapshot and persists:

- outcome-level model probability and model fair odds;
- proportional William Hill fair probability and offered decimal odds;
- exact `edge = p_model - p_market_fair` and
  `EV = p_model * offered_odds - 1`;
- probability source `RAW`, market freshness and evidence quality;
- M9 observational SHADOW decisions with structured reasons.

Shadow never emits production `ACTIONABLE`. Qualifying observations cap at
`CANDIDATE`; lower-quality or incomplete evidence remains `WATCH` or a typed
`PASS_*` state. Top Shadow ranks at most five genuine positive persisted
comparisons and never implies staking.

## Product surfaces

Production/Shadow is a primary control on Today, Top, Decisions and Markets,
with Production as the default. The selected mode controls the registry role,
comparison scope and decision mode in every read-only query.

- Today shows persisted 1X2, market state, best edge/EV and exact unavailable
  reason instead of repeating large empty panels.
- Fixture detail shows 1X2, lambdas, BTTS, O/U 2.5, model family, artifact,
  76-sample evidence label, calibration state, William Hill comparison and
  structured M4/M10/M11 evidence.
- Top Shadow displays up to five observational positive comparisons.
- Decisions exposes immutable SHADOW WATCH/CANDIDATE/PASS evidence.
- Markets places offered price, model probability, William Hill fair
  probability, edge and EV side by side.
- Performance reports forecast, William Hill and comparison coverage over the
  exact next-12 window plus grouped unavailable reasons. It makes no outcome or
  profitability claim before completed prospective evidence exists.

Page rendering remains read-only and cannot acquire data, infer missing prices,
run model fitting or create snapshots.

## Cost and invariants

The artifact fit, forecast inference, market comparison, decision materializer
and web rendering are deterministic local/database operations. Provider calls,
network acquisition, AI calls and external monetary cost for M13.4 are all
zero. Production champion assignment is unchanged and Shadow evidence is never
selected by a Production query.

## Verification

Required executable verification is:

```sh
make shadow-test decision-test market-test registry-test research-test \
  model-test feature-test context-test player-test db-test verify \
  PYTHON=.venv/bin/python
npm run typecheck
npm run build
git diff --check
```

Production acceptance additionally requires live read-only inspection of Today
Production, Today Shadow, Top Shadow, Decisions Shadow, Markets Shadow, at least
five Shadow fixture details and Performance. The gate fails if those Shadow
surfaces do not show real persisted percentages, prices, edge and EV.

## Production Reality Gate acceptance — 2026-08-13

The governed artifact registered as
`c63e9e8b-1546-525e-818e-63884b35e941` and the live scheduler/materializer
improved the exact next-12 window from 1/12 to 9/12 Shadow forecasts. William
Hill evidence remained 12/12; forecast-plus-William-Hill overlap,
model-versus-market coverage and Shadow decision coverage each reached 9/12.
The materializer persisted 27 outcome comparisons and 27 decisions, all
`PASS_DATA` because FEQ is currently too low. No production champion was
assigned and no Shadow decision became actionable.

The forecasted fixtures were Reims–Dunkerque, Red Star–Sochaux, Annecy–Rodez,
Grenoble–Metz, Nancy–Montpellier, Saint-Étienne–Clermont,
Guingamp–Boulogne, Laval–Nantes and Dijon–Pau. Exact non-forecast reasons were:

- Wolves–Blackburn — `TEAM_HISTORY_UNAVAILABLE`;
- Cardiff–Wrexham — `TEAM_HISTORY_UNAVAILABLE`;
- Kaiserslautern–Karlsruhe — `EARLY_WINDOW_NOT_OPEN`.

The production Vercel deployment passed Chromium inspection on Today in both
modes, Top Shadow, Decisions Shadow, Markets Shadow, Performance and five
Shadow fixture details. Those details visibly exposed 1X2, BTTS, O/U, William
Hill fair probability, offered/model fair odds, edge and EV. Today Production
showed zero forecasts and no Shadow substitution. Browser console errors were
zero. Persisted provider usage was 87 requests / 86 units both before and after
the inspection, and Chromium observed no provider request from rendering.

The final product answer to the Reality Gate question is **yes**: a user can
open ElevenVector, select Shadow, understand the model's raw view of real
upcoming matches, compare it with William Hill, and see why every current
decision remains non-actionable. The result is provisional intelligence, not
validated performance, calibration or a betting recommendation.
