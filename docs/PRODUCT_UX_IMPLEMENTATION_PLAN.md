# ElevenVector Product UX Implementation Plan

**Status:** Implemented in the authorised Product UX Consolidation milestone on
2026-08-13. Production browser acceptance remains an external release gate.

**Milestone:** Product UX Consolidation — one milestone with five internal
phases. This plan does not authorise implementation by itself.

## 1. Objective

Implement `docs/PRODUCT_UX_SPEC.md` as one production-quality product change:

```text
Today Decision Board
  -> compact fixture intelligence card
  -> intercepted Match Intelligence Drawer
  -> previous/next within the filtered universe
  -> integrated forecast, William Hill, evidence and Why
Performance
  -> user-first prospective evidence
More
  -> operational and audit surfaces
```

The milestone changes presentation and read models only. It must not change
model probabilities, calibration, FEQ/BAQ policy, opportunity ranking,
decision policy, provider acquisition, persistence schema or immutable data.

## 2. Non-negotiable implementation gates

Before editing:

1. prove the canonical checkout and exact `main`/`origin/main` state;
2. preserve unrelated untracked audit scripts;
3. reread the UX specification plus M8, M9, M10, M11, M12 and M13.4 contracts;
4. audit current production values for the acceptance fixtures;
5. record the exact planned runtime file scope.

During implementation:

- all PostgreSQL transactions remain `BEGIN READ ONLY`;
- no route render may call a provider or Python model process;
- Production reads only champion/Production rows;
- Shadow reads only challenger/Shadow rows;
- missing remains missing;
- no fake confidence, explanation, player, market, history or context value;
- existing ranking policy and maximum-five rule remain unchanged;
- no database migration is expected or permitted without a separately approved
  scope change;
- external monetary cost remains £0.00.

## 3. Target application structure

The target route/component structure is:

```text
apps/web/src/app/
  layout.tsx                         # render children + @match slot
  page.tsx                           # Today server composition
  performance/page.tsx              # user-first Performance
  top/page.tsx                       # compatibility redirect
  matches/[fixtureId]/page.tsx       # canonical direct-load detail
  @match/default.tsx                 # null slot
  @match/[...catchAll]/page.tsx      # null slot after unmatched navigation
  @match/(.)matches/[fixtureId]/
    page.tsx                         # intercepted drawer server route
    loading.tsx                      # drawer-shaped skeleton

apps/web/src/components/
  shell.tsx                          # two primary destinations + More
  today-controls.tsx                 # date/mode/view/filter controls
  fixture-intelligence-card.tsx      # one canonical card
  match-intelligence.tsx             # shared server-renderable content
  match-drawer.tsx                   # minimal client interaction shell
  decision-strip.tsx
  why-model.tsx
  forecast-panel.tsx
  market-comparison.tsx
  evidence-quality.tsx
  team-intelligence.tsx
  secondary-menu.tsx

apps/web/src/lib/
  db.ts                              # read-model composition only
  types.ts                           # Today/detail/Why view types
  filters.ts                         # canonical URL/filter parsing
  format.ts                          # user terminology/presentation
  product-mode.ts                    # optional isolated mode helpers
  why.ts                             # pure, deterministic driver mapping
```

File names may be consolidated where it improves cohesion, but the boundaries
must remain: server data composition, pure presentation transformations and a
small client drawer controller.

The routing pattern follows the official Next.js parallel/intercepted modal
pattern: soft navigation renders the drawer over Today, hard navigation renders
the canonical match page, and a catch-all/default slot prevents stale drawer
content after navigation.

## 4. Read-model contracts

### 4.1 TodayBoardView

Create one batched read model per date/mode:

```ts
interface TodayBoardView {
  date: string;
  mode: "PRODUCTION" | "SHADOW";
  fixtures: FixtureCardView[];
  opportunities: OpportunityReference[];
  competitions: string[];
  summary: {
    fixtures: number;
    forecasts: number;
    unavailableForecasts: number;
  };
}
```

`FixtureCardView` must contain all card-visible values in one read:

- identity and kickoff;
- H/D/A and lambdas;
- ordered H/D/A offered odds and fair probabilities;
- largest-absolute comparison;
- ranked positive opportunity and alternate rank when present;
- FEQ/BAQ;
- decision state and first canonical reason;
- forecast unavailable reason;
- market freshness;
- compact XI/Context states.

Do not issue one query per card. Use CTEs/lateral joins or a small bounded set of
parallel batched queries, then index by fixture ID with `Map`.

### 4.2 FilteredFixtureUniverse

Create one pure filter/order function used by both Today rendering and drawer
navigation. Its input is the complete `TodayBoardView`; its output is ordered
fixture IDs plus previous/next neighbours. This prevents card order and drawer
order from drifting.

Allowlisted URL state:

- `date=YYYY-MM-DD`;
- `mode=SHADOW` (Production omitted as default);
- `view=all|opportunities`;
- `competition=<canonical exact name>`;
- optional exact current filters.

Unknown keys and invalid values are ignored rather than reflected into links.

### 4.3 MatchIntelligenceView

Extend the existing fixture detail read with:

- comparisons explicitly ordered Home, Draw, Away;
- `largestDisagreement` by maximum absolute edge;
- `rankedOpportunity` by the existing persisted rank/policy;
- `previousFixture` and `nextFixture` from filtered universe state;
- a deterministic `why` view;
- compact unavailability rows.

The full-page route and intercepted drawer must consume the same shared
`MatchIntelligenceView` and content component. No duplicated product logic.

### 4.4 WhyModelView

The Why model is a pure read transformation, versioned in source as
`why-presentation-v1.0.0`; it is not persisted model policy.

Required inputs:

- prediction snapshot including feature snapshot ID and persisted lambdas;
- model artifact variant, fitted parameters and fitting configuration;
- canonical competition/home/away IDs;
- linked M10/M11 adjustment records when present;
- M4 display-only form/split/schedule evidence;
- current objective context.

For artifact-based M5 predictions reconstruct:

```text
eta_home = competition_intercept
         + home_advantage
         + home_attack
         - away_defence
         + linked_XI/context adjustments

eta_away = competition_intercept
         + away_attack
         - home_defence
         + linked_XI/context adjustments
```

Then require:

```text
abs(exp(eta_home) - persisted_lambda_home) <= 1e-9
abs(exp(eta_away) - persisted_lambda_away) <= 1e-9
```

If parity fails, the pure mapper returns no causal rows and one diagnostic
presentation state. It must never silently substitute M4 display features for
artifact parameters.

Each output row includes:

```ts
interface WhySignalView {
  label: string;
  state: string;
  direction: "UP" | "DOWN" | "NEUTRAL" | "UNKNOWN";
  role: "MODEL_DRIVER" | "CONTEXT_ONLY" | "UNAVAILABLE" | "NOT_APPLICABLE";
  detail: string | null;
}
```

Current M13.4 complete-shrinkage predictions should show pooled competition
baseline and home effect as active drivers and zero team effects honestly.
M4 Last 5/form/schedule remain Context only unless the exact linked model input
proves otherwise.

## 5. Internal implementation phases

### Phase 1 — Navigation simplification and Today Decision Board

Deliver:

- primary `Today | Performance` navigation;
- compact `More` menu for System & data, Usage & cost, Decision audit and
  Market monitor;
- removal of the global operational ribbon from the football workflow;
- compact date/mode/view/competition controls;
- `All matches | Opportunities` URL state;
- canonical fixture card on desktop and mobile;
- removal of KPI-first summary cards and badge walls;
- compact missing-forecast card;
- `/top` compatibility redirect.

Acceptance:

- first desktop and mobile viewport begins with football;
- mobile card visibly contains H/D/A, difference, evidence and decision;
- Production is still zero and contains no Shadow probability;
- Today’s fixture and opportunity order are deterministic;
- no automatic provider or detail-card query waterfall.

### Phase 2 — Match Intelligence Drawer and navigation continuity

Deliver:

- `@match` parallel route, default and catch-all null routes;
- intercepted fixture route;
- shared full-page/drawer intelligence component;
- accessible desktop dialog and mobile full-screen sheet;
- independent drawer scrolling;
- Escape/close/back behavior;
- focus trap and focus restoration;
- previous/next based on the filtered Today universe;
- `push` for open, `replace` for previous/next;
- URL and hash-based state/scroll restoration fallback;
- drawer loading and error boundaries.

Acceptance:

- review all ten current fixtures without losing board scroll/filter state;
- browser Back closes the drawer after previous/next review;
- direct match URL remains functional and shareable;
- mode changes cannot show stale content from the prior mode;
- keyboard and touch behavior meet the UX specification.

### Phase 3 — Integrated intelligence and deterministic Why

Deliver:

- Decision strip;
- compact Forecast;
- ordered complete 1X2 William Hill comparison;
- explicit Largest disagreement and Ranked opportunity concepts;
- separate FEQ/BAQ presentation;
- deterministic driver/context Why mapping with lambda parity guard;
- Last 5, H2H and Schedule synthesis;
- compact XI and Context sections;
- technical provenance last and collapsed;
- normal-UX terminology mapping.

Acceptance:

- Grenoble’s `+15.3 pp` is paired with FEQ Very low and Pass;
- Guingamp exposes ranked Away `+31.7 pp` separately from largest absolute Home
  `-42.6 pp`;
- Wolves shows one compact forecast reason while retaining market/context;
- no M4/context fact is claimed as causal for the pooled M13.4 forecast;
- reconstructed model-driver lambdas pass exact regression fixtures;
- EV remains subordinate.

### Phase 4 — Performance and secondary operations

Deliver:

- Performance led by evaluated sample count and sufficiency;
- explicit current `10 captured / 0 evaluated / 200 calibration floor` state;
- proper scoring/calibration/model comparison only when available;
- coverage as secondary evidence progress;
- scheduler funnel, next cycle and quota diagnostics moved to System & data;
- existing Cost and System information retained through the secondary menu;
- audit Decisions and Markets remain functional but non-primary.

Acceptance:

- zero evaluations never produce a quality/performance claim;
- scheduler and infrastructure no longer dominate Performance;
- all operational facts remain accessible;
- no data or route is deleted merely because it leaves primary navigation.

### Phase 5 — Responsive QA and production acceptance

Deliver:

- responsive desktop/tablet/mobile layout;
- reduced-motion behavior;
- touch and keyboard QA;
- real-fixture browser assertions;
- production build and deployment only if explicitly authorised by the
  implementation task;
- production screenshots and provider-request before/after proof.

Required browser matrix:

- desktop 1600×1100;
- compact laptop approximately 1280×800;
- mobile 390×844;
- mobile narrow 320×700 where practical;
- Today Production and Shadow;
- All matches and Opportunities;
- Annecy–Rodez;
- Grenoble–Metz;
- Guingamp–Boulogne;
- Wolves–Blackburn;
- previous/next through all current filtered fixtures;
- Performance;
- More menu and each secondary destination.

## 6. Component and rendering boundaries

Keep Server Components for:

- Today page/data composition;
- fixture cards;
- shared intelligence content;
- Forecast, Market, Evidence, Team, XI, Context and provenance data;
- Performance and operational pages.

Use Client Components only for:

- drawer focus trap, close/Escape and transition;
- previous/next router operations;
- optional J/K shortcuts;
- compact mobile/desktop menu state when native disclosure is insufficient;
- optimistic pending indicators where `useLinkStatus` cannot cover the control.

Do not hydrate full fixture data, perform client fetch waterfalls, add a global
state library or replicate server-derived comparisons in the browser.

## 7. Styling implementation

Refactor the current compressed global CSS into logical local files or CSS
modules if useful, while preserving tokens and visual identity. At minimum
define tokens for:

- typography hierarchy;
- card/drawer spacing;
- model mint;
- Shadow/divergence amber;
- evidence slate bands;
- danger/integrity state;
- focus ring;
- reduced motion;
- desktop drawer and mobile sheet breakpoints.

Do not introduce a component framework, charting package or icon dependency for
this milestone. Probability and quality bars remain semantic CSS plus text.

## 8. Verification plan

### 8.1 Unit and static contracts

Add deterministic tests for:

- URL parsing and allowlisting;
- filtered universe order and previous/next;
- largest-absolute comparison selection;
- ranked-opportunity merge and alternate rank;
- FEQ/BAQ terminology and bands;
- edge magnitude display bins;
- missing-state transformations;
- Why role mapping;
- artifact-parameter lambda reconstruction and parity failure;
- Production/Shadow query isolation;
- no provider/HTTP dependency and read-only SQL.

Update existing M12 tests so they assert product invariants rather than obsolete
route prominence or literal old copy. Keep the maximum-five and no-substitution
assertions.

### 8.2 Required repository checks

Run at minimum:

```sh
make shadow-test PYTHON=.venv/bin/python
make decision-test PYTHON=.venv/bin/python
make market-test PYTHON=.venv/bin/python
make registry-test PYTHON=.venv/bin/python
make research-test PYTHON=.venv/bin/python
make model-test PYTHON=.venv/bin/python
make feature-test PYTHON=.venv/bin/python
make context-test PYTHON=.venv/bin/python
make player-test PYTHON=.venv/bin/python
make db-test PYTHON=.venv/bin/python
make verify PYTHON=.venv/bin/python
npm run typecheck
npm run build
git diff --check
```

### 8.3 Browser assertions

Automated browser QA must verify:

- no console/page errors;
- two primary navigation links only;
- Production default and zero Shadow substitution;
- Shadow persistent treatment;
- model %, WH %, odds, signed difference, FEQ, BAQ and decision on cards/drawer;
- EV typography is subordinate by computed style/DOM hierarchy;
- mobile card retains the core hierarchy;
- dialog role, focus trap, Escape and focus restoration;
- previous/next order uses filtered fixtures;
- Back closes after a replace-based sequence;
- scroll position remains within a small measured tolerance;
- direct match deep link renders full page;
- compact absent XI/H2H/forecast states;
- provider request/unit counters unchanged before/after rendering;
- no external provider-domain request in the browser network log.

## 9. Deployment and rollback

Deployment is outside this design task. If the next implementation task
authorises it:

1. deploy the exact verified commit to Vercel Production;
2. confirm the alias points to a READY deployment;
3. rerun the browser matrix against the alias;
4. compare provider request counts before/after;
5. verify Production champion remains unchanged;
6. verify local, `origin/main` and direct remote SHA.

The change is read-only and schema-free, so rollback is the previous Vercel
deployment/commit. Do not reset Neon or remove immutable product evidence.

## 10. Milestone completion criteria

The implementation milestone is complete only when:

1. Today and Performance are the only primary destinations;
2. football appears before dashboard metrics;
3. Opportunities is a Today view using current persisted policy outputs;
4. desktop inspection uses the drawer and mobile uses a full-screen sheet;
5. ten fixtures can be inspected without list-state loss;
6. model, WH, difference, evidence and decision are visible together;
7. raw EV cannot overpower weak evidence;
8. Why distinguishes active drivers from context-only evidence;
9. Production and Shadow remain technically and visually isolated;
10. absent evidence is compact and honest;
11. Performance makes no unsupported claim;
12. technical/usage infrastructure remains accessible but secondary;
13. all repository and browser checks pass;
14. provider usage and external monetary cost do not increase from rendering.

This is one milestone. Any genuine backend capability identified as class D is
recorded for later evidence/model work and must not expand this UX scope.

## 11. Routing references

The drawer route design is based on the current official Next.js contracts:

- [Parallel Routes](https://nextjs.org/docs/app/api-reference/file-conventions/parallel-routes)
  for the named slot, default/catch-all behavior and deep-linked modal pattern;
- [Intercepting Routes](https://nextjs.org/docs/app/building-your-application/routing/intercepting-routes)
  for soft-navigation interception with a canonical hard-navigation page;
- [Link](https://nextjs.org/docs/app/api-reference/components/link) and
  [useRouter](https://nextjs.org/docs/app/api-reference/functions/use-router)
  for `prefetch={false}`, push/replace and `scroll: false` behavior.
