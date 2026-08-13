# M12 Web Product Vertical Slice

## Product boundary

M12 turns the persisted M0-M11 system into one production-first analytical workflow:

`Today -> fixture detail -> forecast/market/evidence -> decision -> Top -> cost/system`

The web application remains a read-only Next.js App Router layer over PostgreSQL. It does not run Python quantitative logic, acquire provider data, mutate canonical state, use AI, or create recommendations. Missing persisted evidence stays missing.

## Routes and information architecture

- `/` is the main Europe/London daily view. It summarizes fixtures, competitions, production predictions, William Hill confirmation, decision distribution, Top count and external monetary cost. Date, competition, William Hill, decision, prediction and market filters operate over persisted rows.
- `/top` reads only persisted primary `ACTIONABLE` M9 decisions and applies a database `LIMIT 5`. Production is the default; shadow and research require an explicit labeled mode.
- `/matches/[fixtureId]` leads with fixture identity, decision reason, FEQ/BAQ, forecast and model-versus-market evidence. Native expandable sections contain market detail, lifecycle, Player/XI, Context, Last Five, H2H, Schedule and technical provenance.
- `/decisions` is the immutable decision audit with mode/state/competition/market filtering. PASS records are not hidden.
- `/markets` shows immutable offered odds, raw implied probability, William Hill proportional fair probability, overround, freshness, provider and conflict state.
- `/cost` shows free-only provider usage/reserve state, real requests, cache hits, unknown quota without zero-filling, latest decision run and Neon storage budget.
- `/system` shows DB/migration health, production champion state, provider request/unit totals, M10/M11 evidence, storage and executable versions.

## Presentation semantics

Forecast probability, FEQ, BAQ and confidence remain distinct. Probability source and registry role are explicit. Confidence displays `Confidence model not yet validated` until a canonical uncertainty model exists. Market edge uses percentage points; expected value uses percent. William Hill fair probability is displayed separately from raw implied probability and model probability.

The current production `NO_CHAMPION / INSUFFICIENT_EVIDENCE` state produces no production prediction substitution and no Top picks. Research and shadow evidence never appears in production mode. Five is a maximum rather than a display quota.

## Evidence and empty states

Last Five and H2H are local official-fixture queries; friendlies are excluded by canonical competition policy. Schedule uses the latest persisted M4 feature snapshot plus local previous/next fixtures. M10 expected XI and confirmed XI remain visually distinct. M11 contains objective state only; no motivation, morale, derby or AI narrative exists.

Every missing domain has a deliberate state: fixture, prediction, market, model-market comparison, decision, XI, context, H2H, schedule and Top. No production fixture, player, probability, price or decision is fabricated.

## Read-only, performance and security

All DB queries execute inside `BEGIN READ ONLY`, use parameterized inputs, bounded results and small connection limits. Daily fixture reads are batched; fixture-detail domains run in parallel. There are no route handlers, client fetch waterfalls, polling, WebSockets or provider dependencies. `DATABASE_URL` remains server-only, no credential is exposed to the client, and page rendering cannot change the provider request ledger.

The layout retains the approved restrained dark visual identity, compact data density, semantic headings, keyboard focus and native `<details>` disclosure. Desktop tables use bounded horizontal overflow; primary mobile fixture content keeps kickoff, teams and decision state while secondary evidence reflows or remains expandable.

## Current limitations

Real hosted history and market evidence remain limited. Production has no promoted champion; current M10/M11 hosted snapshots may be empty. These are product states rather than UI failures. M13 prospective shadow operation, scheduled refresh, authentication, staking, AI and paid services remain outside M12.

Production URL: <https://elevenvector.vercel.app>

External monetary cost: `£0.00`.
