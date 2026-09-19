# ElevenVector Product UX Specification

**Status:** Implementation-ready product design; runtime implementation is not
authorised by this document.

**Design baseline:** production at commit
`e5ac23bd2ea0a4ef2042bb1c78afd2ffc58f9cff`, inspected on 2026-08-13.

## 1. Purpose and boundary

ElevenVector is a football decision-intelligence application, not an
engineering dashboard. Its primary workflow is:

> Open ElevenVector, scan the upcoming matches, identify what deserves
> attention, understand the model and William Hill disagreement, inspect the
> evidence, and move to the next match without losing context.

This specification consolidates the current product into that workflow. It
does not authorise a model, ranking-policy, database, provider, scheduler,
calibration, deployment or infrastructure change. It preserves:

- Production as the default mode;
- an empty Production surface while no champion is promoted;
- explicit Shadow governance;
- immutable prediction, market and decision evidence;
- FEQ and BAQ as separate evidence scores;
- model probability, market probability and confidence as different concepts;
- William Hill prices as downstream evidence, never intrinsic model input;
- read-only page rendering and zero provider acquisition from the UI.

## 2. Current UX diagnosis

The production inspection found a sound data product exposed through the wrong
information architecture:

1. Seven primary destinations split one daily football task across Today, Top,
   Decisions and Markets, while Cost and System receive equal prominence.
2. Today starts with six KPI cards and a large filter block before the first
   match. The user sees system inventory before football.
3. Desktop fixture rows contain useful values but present model, evidence,
   operational states and raw EV with almost equal visual weight.
4. A raw `+131.0%` Shadow EV can visually overpower `FEQ 15 — Very low` and
   `PASS_DATA`.
5. Current detail pages are separate destinations. Reviewing ten fixtures
   requires ten navigations and repeated recovery of the daily list position.
6. The detail hierarchy exposes implementation language such as Challenger,
   Raw, artifact evidence and lifecycle before answering the football question.
7. Current detail selects an arbitrary first comparison in some cases. For
   Guingamp–Boulogne, Today presents the ranked Away divergence `+31.7 pp`,
   while detail labels the Home comparison `-42.6 pp` as “Best”. The new UX
   defines both concepts explicitly rather than overloading “best”.
8. Missing forecast and comparison states each occupy a large empty panel.
   Wolves–Blackburn therefore devotes most of the first viewport to absence.
9. On a 390 px mobile viewport, the first fixture card exposes only kickoff,
   teams and `PASS_DATA`; model probabilities, divergence and evidence are
   hidden. This removes the core decision hierarchy.
10. Performance leads with scheduler status, next cycle and funnel diagnostics
    even though the user’s first question is whether any real forecasts have
    been evaluated.

The redesign keeps the restrained dark identity but changes navigation,
hierarchy, interaction and terminology.

## 3. Product information architecture

### 3.1 Primary navigation

The primary navigation is exactly:

1. **Today**
2. **Performance**

There is no separate primary Opportunities destination. Opportunities is a
view of the same daily fixture universe and must preserve the same date, mode
and competition context.

### 3.2 Secondary menu

A compact `More` or settings menu contains:

- **System & data** — health, versions, migrations, data coverage, storage and
  scheduler state;
- **Usage & cost** — provider request, quota, reserve and monetary-cost state;
- **Decision audit** — the immutable decision ledger;
- **Market monitor** — raw persisted market snapshots, conflicts and freshness.

The existing `/system`, `/cost`, `/decisions` and `/markets` routes may remain
during implementation, but they are secondary/audit routes and are absent from
the primary navigation. The current `/top` route becomes a compatibility
redirect to Today with `view=opportunities`.

### 3.3 Global chrome

The 44 px system ribbon is removed from the normal football workflow.

- In Production, a compact inline state appears only when relevant:
  `Production model not yet approved`.
- In Shadow, one persistent mode treatment appears below or inside the compact
  Today controls: `SHADOW · Not production validated`.
- Database, paid-operation and scheduler health move to the secondary menu.
- A small non-colour-only status indicator may appear in the menu trigger when
  system health is degraded; healthy infrastructure does not occupy a banner.

## 4. Today Decision Board

Today is the default route and the place for approximately 80% of ordinary
use.

### 4.1 Compact control header

The first viewport begins with a single compact control region:

- previous date button;
- selected date, including a `Today` shortcut when viewing another date;
- next date button;
- Production/Shadow segmented control;
- `All matches | Opportunities` segmented view;
- competition selector;
- optional `More filters` disclosure.

The six KPI cards are removed. A quiet summary line is sufficient:

`10 matches · 9 forecasts · 1 forecast unavailable`

Secondary filters—decision, market availability, evidence and forecast
availability—belong in `More filters`. Applying a filter updates the URL and
the same fixture universe; it does not create a new page.

### 4.2 Grouping and order

Fixtures are grouped chronologically by kickoff time. Within a kickoff group:

1. competition;
2. current canonical ranking for Opportunities, or team name for All matches;
3. stable fixture ID as final tie-break.

When one kickoff group contains multiple competitions, compact competition
subheadings appear inside that group. Kickoff is shown once in the group header
on wide desktop and repeated in each card’s accessible name. On mobile it is
shown on each card because sticky grouping cannot be assumed.

Postponed fixtures remain in place with a visible postponed state. Completed
fixtures do not silently enter the upcoming board.

### 4.3 View semantics

#### All matches

Shows every filtered canonical fixture, including compact reasons for missing
forecast or market evidence. It is chronological and does not imply selection.

#### Opportunities

Uses existing persisted ranking outputs; this UX task does not alter ranking
math or thresholds. It shows at most the canonical five ranked outcomes.

The screen remains fixture-oriented. If two ranked outcomes belong to one
fixture, render one fixture card using the highest-ranked outcome and add a
quiet line such as `Also ranked: Draw #5`. Do not silently promote rank six to
manufacture five distinct fixtures.

An empty Opportunities view is a valid compact state:

`No matches pass the current opportunity policy.`

It must not weaken policy or fill a quota.

## 5. Canonical fixture intelligence card

One canonical card is used in All matches and Opportunities. It is a semantic
article inside a link/button target, not a miniature dashboard.

### 5.1 Desktop anatomy

The desktop card has five ordered regions:

1. **Identity**
   - kickoff;
   - competition;
   - home and away team;
   - restrained Shadow/Production state.
2. **ElevenVector forecast**
   - H / D / A probabilities;
   - expected goals as `1.39 – 1.17` when available;
   - user-facing stage only when it changes interpretation.
3. **William Hill**
   - offered H / D / A decimal odds;
   - fair probabilities on hover/focus or a second compact line;
   - freshness as quiet text, not a dominant badge.
4. **Difference and trust**
   - outcome and signed edge in percentage points;
   - separate football-evidence and market-evidence states;
   - raw EV in a subordinate line only when mathematically available.
5. **Decision**
   - user-facing state;
   - one concise reason;
   - XI and Context indicators only when they add information.

Target desktop card height is 108–132 px. Teams, H/D/A and disagreement are
the largest elements. Operational badges are not allowed to form a badge wall.

### 5.2 Mobile anatomy

The mobile card must retain the decision hierarchy rather than hiding it:

1. row one: kickoff, competition, mode;
2. row two: teams;
3. row three: H / D / A;
4. row four: strongest disagreement and the relevant WH price;
5. row five: football evidence, market evidence and decision reason.

Expected goals, all three WH prices, EV, XI and Context may be secondary, but
H/D/A, disagreement, evidence and decision may not be hidden. Target card
height is 144–176 px with no horizontal table.

### 5.3 Missing forecast card

A missing forecast does not create an empty panel. Example:

```text
20:00  Championship
Wolves — Blackburn
Forecast unavailable · Not enough team history
William Hill available · Context partial
Decision: Not assessed
```

The card remains inspectable because market, context and schedule evidence may
still exist.

## 6. Difference magnitude versus evidence quality

This separation is a hard UX invariant.

### 6.1 Definitions

- **Difference magnitude** is the signed model-minus-WH fair probability in
  percentage points. It says how far the views differ, not whether the model is
  right.
- **Football evidence** is FEQ and says how complete and reliable the football
  inputs are.
- **Market evidence** is BAQ and says whether the bookmaker comparison is
  operationally usable.
- **Decision state** applies the canonical policy. It is the only product state
  allowed to imply decision readiness.
- **Raw EV** is descriptive arithmetic and is never a confidence score.

### 6.2 Exact visual rules

1. Edge is labelled `Difference`, `Above WH` or `Below WH`; never `profit` or
   `value bet`.
2. Edge uses an amber/neutral divergence scale, not the mint success colour.
3. FEQ and BAQ use labelled bars or text bands with different visual channels;
   they are never averaged.
4. Decision state is shown immediately beside the reason.
5. EV is at least one typography level smaller than edge and never appears in
   a card headline when calibration is unavailable or FEQ is below 55.
6. A large edge with FEQ below 40 is prefixed `Large disagreement` and paired
   in the same visual block with `Evidence very low · Not decision-ready`.
7. Positive and negative direction are communicated with words and signs, not
   colour alone.
8. `BAQ 99` may be shown as `Market evidence strong`; it must not compensate
   visually for `Football evidence very low`.
9. Shadow cards never use production-selection styling, even when edge and EV
   are positive.

Display-only magnitude labels are fixed and do not affect policy or ranking:

| Absolute edge | Display label |
|---:|---|
| under 3 pp | Close to market |
| 3–7.9 pp | Moderate disagreement |
| 8–14.9 pp | Clear disagreement |
| 15 pp or more | Large disagreement |

These labels are explanatory UI bins, not empirical actionability thresholds.

### 6.3 Two comparison concepts

To remove the current “Best” ambiguity:

- **Largest disagreement** means maximum absolute edge across comparable
  outcomes.
- **Ranked opportunity** means the exact positive outcome returned by the
  existing opportunity policy/rank.

All matches uses Largest disagreement. Opportunities uses Ranked opportunity.
The drawer shows both if they are different.

## 7. Match Intelligence Drawer

### 7.1 Desktop

Selecting a fixture from Today opens a right-side drawer over the retained
board. The drawer is `clamp(720px, 60vw, 980px)` wide, with a restrained
backdrop that leaves list context visible.

The drawer:

- has a sticky identity/close header;
- keeps the Today scroll position and filters;
- contains previous and next controls;
- scrolls independently;
- restores focus to the originating fixture card on close;
- closes with its close button or Escape;
- does not close when interacting with its content;
- is represented in browser history and supports deep linking.

### 7.2 Mobile

The same content becomes a full-screen sheet. It has:

- sticky back/close, fixture identity and previous/next controls;
- safe-area-aware padding;
- vertically stacked comparison rows rather than horizontal tables;
- 44 px minimum touch targets;
- no hidden core H/D/A, disagreement, evidence or decision information.

### 7.3 URL and routing contract

The canonical deep link remains `/matches/[fixtureId]`.

Implement an App Router intercepted parallel route:

```text
app/@match/default.tsx
app/@match/[...catchAll]/page.tsx
app/@match/(.)matches/[fixtureId]/page.tsx
app/matches/[fixtureId]/page.tsx
```

- Soft navigation from Today renders the intercepted drawer while retaining
  Today in the background.
- A direct URL load renders the same shared intelligence content as a full
  page.
- Fixture links include allowlisted board state:
  `mode`, `date`, `view`, `competition` and active secondary filters.
- Opening uses `router.push(..., { scroll: false })`.
- Previous/next uses `router.replace(..., { scroll: false })`, so browser Back
  closes the drawer instead of stepping through every inspected fixture.
- Close uses `router.back()` when opened from Today. A direct-load close/back
  link reconstructs Today only from allowlisted query fields.
- Add `#fixture-[id]` as a restoration fallback. If native history restoration
  fails, close scrolls that anchor into view without animation.

### 7.4 Previous and next universe

Previous/next is derived from the exact current filtered Today universe and
order. A small read-model query reuses the date, mode, view and filters to
return ordered fixture IDs. It must not use unfiltered global fixtures.

Controls are disabled at the first/last fixture and announce their target team
names. Optional `J`/`K` shortcuts are active only while the drawer owns focus
and never intercept typing in inputs, selects or editable content.

## 8. Drawer information hierarchy

### A. Decision strip

The first viewport answers the decision question:

- fixture, competition, kickoff and mode;
- decision state and human reason;
- football evidence and market evidence;
- ElevenVector H/D/A;
- William Hill fair H/D/A and offered odds;
- Largest disagreement;
- Ranked opportunity when different;
- raw EV as subordinate evidence.

Only one Shadow warning is shown in the sticky header.

### B. Why ElevenVector sees it this way

This is deterministic structured evidence, never AI prose.

Every row has:

- a human label;
- direction/state;
- an optional exact interpretable magnitude;
- one provenance status: `Model driver`, `Context only`, `Unavailable`, or
  `Not applicable`.

#### Causality guard

An available feature may be labelled `Model driver` only when the exact
persisted prediction can be linked to that input or adjustment. Merely finding
an M4, M10 or M11 value is insufficient.

The read model reconstructs the goal-intensity components from the linked
feature snapshot, artifact configuration/parameters, and M10/M11 adjustment
links. Reconstructed lambdas must match the persisted lambdas within `1e-9`.
If they do not, suppress causal rows and show:

`Driver breakdown unavailable · Forecast values remain valid.`

#### Signal mapping

| User-facing row | Source | Deterministic presentation |
|---|---|---|
| Competition scoring environment | M4 competition rates / artifact intercept | expected scoring baseline; active only when used |
| Home advantage | artifact and neutral-venue adjustment | active, removed, or unavailable |
| Home attack | linked team attack contribution | above / near / below baseline; `exp(contribution)-1` when active |
| Away attack | linked team attack contribution | same rule |
| Home defence | linked defence-suppression contribution | stronger / near / weaker suppression |
| Away defence | linked defence-suppression contribution | same rule |
| Recent form | M4 residuals and effective sample size | direction plus sample adequacy; context-only unless active |
| Home/away split | M4 split deltas | direction; context-only unless active |
| Rest and schedule | M4/M11 schedule evidence | exact rest days and asymmetry; model-driver only if linked |
| XI | M10 prediction adjustment link | stronger/weaker/neutral versus baseline, or unavailable |
| Competition context | M11 adjustment link | objective state; model-driver only for an actual linked adjustment |
| Manager/weather | M11 state | objective state or unavailable; never inferred |

For the current pooled M13.4 artifact, the honest model-driver explanation is
the pooled baseline and generic home effect. Team-specific M4 form, schedule
and context may be shown as `Context only`; they must not be presented as causes
of the pooled forecast. Guingamp’s older artifact follows its own persisted
configuration and sample count.

### C. Forecast

Use compact horizontal H/D/A bars, then one secondary row:

- expected goals/lambdas;
- BTTS yes/no;
- Over/Under 2.5.

`Uncalibrated` replaces `Raw` in normal UX. Model family, training sample count
and artifact role move to provenance, except a concise `Insufficient evidence`
state beside football evidence.

### D. William Hill comparison

Render one responsive 1X2 comparison:

| Outcome | ElevenVector | WH fair | WH odds | Difference |
|---|---:|---:|---:|---:|

- sort Home, Draw, Away, not database insertion order;
- highlight Largest disagreement and, separately, Ranked opportunity;
- show raw EV in a quiet secondary line or expanded detail;
- show freshness and observation time in the section header;
- label WH fair probability as a de-vigged benchmark, not truth;
- on mobile, render three stacked outcome rows.

### E. Evidence quality

Show FEQ and BAQ separately:

```text
Football evidence   15 / 100 — Very low
Market evidence     99 / 100 — Strong
Decision            Pass — evidence too weak
```

Numeric scores remain available because they are persisted, but the band and
plain explanation carry more visual weight. No combined confidence score is
created. Component detail is expanded only when real component evidence is
available.

### F. Team intelligence

One progressive section contains:

- Last 5 as W/D/L chips with opponent, H/A and score;
- H2H only when canonical meetings exist;
- previous fixture, rest, next fixture and congestion.

Last 5 is historical context, not automatically a forecast cause. H2H is
display-only by default and never receives empty vertical space.

### G. Player / XI

When real M10 evidence exists, show Expected or Confirmed XI, quality, notable
availability, DeltaXI, expected changes, continuity and uncertainty. Expected
and Confirmed must remain visually distinct.

When absent, render one compact row:

`XI · Not available`

No player, absence or starter is inferred.

### H. Objective context

Show only persisted objective states:

- competition phase/leg/aggregate;
- neutral venue;
- rest and adjacent pressure;
- manager regime;
- weather when genuinely available.

Unknown optional fields are compact rows. Motivation, morale, “must win” prose
and causal manager/weather claims are prohibited.

### I. Technical provenance

Collapsed by default and last. It may contain IDs, hashes, model family,
artifact, schema/policy versions, timestamps, snapshot references, source and
decision lifecycle. Engineering vocabulary belongs here.

## 9. Production and Shadow UX

Production is the default on every fresh session and URL without `mode`.

### Production

- reads only champion predictions and Production decisions;
- when no champion exists, shows a compact state:
  `Production model not yet approved`;
- does not show Shadow values, rankings or reasons;
- offers a clearly separate `View Shadow` control, never an automatic fallback.

### Shadow

- uses an amber/neutral persistent mode chip, not production mint styling;
- shows `Not production validated` once in the sticky control/header context;
- describes probabilities as `Uncalibrated` when calibration is unavailable;
- never uses production-selection language or styling;
- retains FEQ/BAQ and decision reasons beside large divergence;
- never substitutes into a Production URL or query.

Changing mode preserves date/view/filters but closes an open drawer before the
new mode is rendered, preventing mixed-mode content during transition.

## 10. Performance

Performance remains a primary destination, redesigned around user questions.

### Current zero-evaluation state

The first section should say:

```text
Too early to judge
10 real prospective forecasts captured
0 completed forecasts evaluated
200 required before calibration assessment
```

Current product coverage (`9/12` forecast, `12/12` WH, `9/12` compared) may
appear as a secondary evidence-progress strip. Scheduler state, next cycle,
skip funnel and quota blocks move to System.

### When evaluated evidence exists

Present in this order:

1. evaluated sample count and sufficiency;
2. 1X2 log loss, Brier and RPS;
3. calibration with explicit sample warning;
4. BTTS and O/U proper scoring;
5. model versus baseline/market comparison when genuinely implemented;
6. stage and matched-artifact comparison;
7. recent evaluated fixtures.

No ROI headline, win-rate vanity metric or model-quality claim appears without
canonical evidence. A missing chart becomes a compact explanation, not a giant
blank panel.

## 11. System and Usage

System & data contains operational material currently spread across the
global ribbon and Performance:

- database and migration state;
- production champion state;
- canonical coverage and evidence counts;
- scheduler health, stage funnel and terminal reasons;
- model/research readiness;
- versions and provenance;
- Neon storage.

Usage & cost contains:

- provider requests and units;
- quota/reserve/blocked state;
- cache hits;
- planned operations;
- external monetary cost.

These remain inspectable and governed but do not compete with football in the
primary navigation.

## 12. Empty-state policy

Large screen-level empty states are permitted only when:

- the selected date has no canonical fixtures;
- the database is unavailable/not configured;
- the entire filtered Today universe is empty.

Inside cards and drawers, use one compact row:

- `Forecast · Not enough team history`
- `William Hill · Price unavailable`
- `XI · Not available`
- `H2H · No canonical meetings`
- `Next fixture · Not available`
- `Weather · Not available`
- `Performance · No completed evaluations yet`

Missing is not zero, and unavailable is not negative evidence.

## 13. Human terminology

Canonical codes remain in persistence and provenance. Normal UX uses:

| Canonical/internal | Primary UX |
|---|---|
| `PASS_DATA` | Pass — evidence too weak |
| `PASS_MARKET` | Pass — market evidence incomplete |
| `PASS_NO_EDGE` | Pass — no qualifying disagreement |
| `PASS_UNCERTAINTY` | Wait — uncertainty too high |
| `WATCH` | Watch |
| `CANDIDATE` | Candidate |
| `ACTIONABLE` | Actionable — Production only |
| `NO_DECISION` | Not assessed |
| `MODEL_BASIC` | Basic evidence route |
| `MODEL_DEGRADED` | Limited evidence route |
| `RAW` | Uncalibrated |
| `CHALLENGER` | Shadow model |
| `CHAMPION` | Production model |
| `WH_CONFIRMED` | William Hill available |
| `FRESH` | Current |
| `AGING` | Aging |
| `STALE` | Stale |
| `SHADOW_ELIGIBLE` | Hidden outside provenance/System |
| `Artifact` | Hidden outside provenance/System |
| `R0/R1/R2` | Hidden outside decision audit/provenance |
| `FEQ` | Football evidence |
| `BAQ` | Market evidence |

Tooltips may include canonical acronyms for expert audit users.

## 14. Visual hierarchy

Preserve the current dark, premium, restrained identity and mint accent.

### Typography

- screen title: 28–32 px desktop, 24–28 px mobile;
- card teams: 18–20 px desktop, 17–19 px mobile;
- H/D/A and principal edge: 16–18 px tabular numerals;
- body/reasons: minimum 13 px desktop, 14 px mobile;
- metadata: minimum 11 px; uppercase only for short labels;
- use tabular numerals for probabilities, odds, edge and timestamps.

### Spacing and density

- base spacing scale: 4, 8, 12, 16, 24, 32 px;
- card padding: 16–20 px desktop, 14–16 px mobile;
- drawer section gap: 12–16 px;
- border radius: retain approximately 12–14 px;
- avoid more than three simultaneous badge-like pills per card.

### Colour semantics

- mint: brand, active control, selected navigation and model probability bars;
- amber/neutral: market disagreement and Shadow mode;
- slate intensity/text: evidence quality;
- red: integrity failure or explicit negative state, not ordinary model-market
  disagreement;
- green never means “bet”.

Every colour-coded state also has a sign, label or icon.

## 15. Loading, performance and state preservation

- Server-render the initial date, mode, filters and fixture cards.
- Keep database reads batched and read-only.
- Stream drawer sections behind a skeleton matching the Decision/Forecast/
  Market geometry; do not show a blank full drawer.
- Continue parallel fixture-detail reads; add no client data waterfall.
- Disable automatic prefetch for every fixture card. Ten automatic detail
  queries are unnecessary Neon work. Optional intentional hover/focus prefetch
  may begin after a short dwell for one fixture only.
- URL query state is the source of truth for date, mode, view and filters.
- Filter changes use replace navigation with a visible pending state and
  preserve scroll when the selected card remains in the universe.
- Drawer previous/next content may reuse server cache within the request, but
  no stale cross-mode prediction may be reused.
- Page rendering never calls providers, fits models or writes snapshots.

## 16. Accessibility

- Today view controls use semantic links/buttons or an accessible tablist with
  visible selected state.
- Every fixture card has an accessible name containing kickoff, teams, mode,
  decision and forecast availability.
- The drawer uses `role=dialog`, `aria-modal=true`, an explicit title, focus
  trap and inert background.
- Escape closes; close restores focus to the originating fixture.
- Previous/next buttons announce target fixture names and disabled boundaries.
- J/K shortcuts are optional enhancement, documented in a keyboard-help hint,
  and inactive in editable controls.
- All interactive targets are at least 44×44 px on mobile.
- Contrast meets WCAG AA: 4.5:1 body text and 3:1 large text/UI boundaries.
- Probability bars include numeric text and accessible labels.
- Direction and evidence do not rely on colour.
- Motion honours `prefers-reduced-motion`; drawer motion is short and can be
  removed entirely.
- Mobile comparison content is a semantic list, not a clipped desktop table.

## 17. Existing-data coverage matrix

Classification:

- **A** — data exists; UI exposure/composition only;
- **B** — data exists; small read-model or deterministic transformation needed;
- **C** — infrastructure exists; current production evidence is missing;
- **D** — genuine backend capability is missing.

| UX element | Existing source | Available now? | Backend/schema change? | UI/read transformation | Class |
|---|---|---|---|---|---|
| Fixture identity/kickoff/competition | fixtures, teams, competitions | Yes | No | Compose card identity | A |
| Production/Shadow isolation | registry role and decision mode | Yes | No | Preserve mode in every query/URL | A |
| H/D/A | prediction snapshots | 9/12 Shadow | No | Compact probability row | A |
| Expected goals | prediction raw lambdas | 9/12 Shadow | No | Format home–away | A |
| BTTS and O/U | prediction probabilities | 9/12 Shadow | No | Compact secondary forecast | A |
| William Hill odds | market snapshot + quotes | 12/12 | No | Join ordered H/D/A | A |
| WH fair probabilities | market snapshots | 12/12 | No | Label de-vigged benchmark | A |
| Edge/model fair odds/EV | market intelligence snapshots | 9/12 | No | Outcome rows and subordinate EV | A |
| Largest absolute disagreement | three persisted comparison rows | Yes when compared | No | Stable max-absolute selector | B |
| Ranked positive opportunity | existing Top/decision read | Yes | No math change | Merge rank into fixture card | B |
| FEQ/BAQ aggregate | decision/prediction snapshots | Yes for compared fixtures | No | Bands and plain labels | A |
| Full FEQ component detail | M4 partial FEQ JSON; M10/M11 states | Partial | No schema for partial display | Compose only persisted components | B/C |
| Full six-part BAQ breakdown | decision snapshot component evidence | New component-aware snapshots; legacy explicitly unavailable | Additive M13.100 snapshot columns | Bounded snapshot-coherent disclosure; never reconstruct legacy components | A/C |
| Decision state/reasons | decision snapshots | 27 Shadow rows | No | Human terminology and one primary reason | A |
| Decision history | immutable decision snapshots | Yes | No | Move to audit/provenance | A |
| Forecast unavailable reason | feature route/window/artifact checks | Yes | No | Compact plain-language reason | A |
| Filtered previous/next | daily fixtures plus URL filters | Data exists | No | Shared ordered-universe read model | B |
| Desktop drawer/deep link | existing fixture route | Route exists | No | Intercepted parallel route | B |
| Exact active-driver decomposition | artifact params, feature snapshot, prediction adjustment links | Inputs exist | No schema expected | Versioned reconstruction + lambda parity | B |
| Persisted contribution snapshot | none | No | Only if reconstruction proves inadequate | Future fallback | D |
| Last 5 | canonical completed fixture query | Yes, sparse | No | W/D/L sequence | A/C |
| H2H | canonical completed fixture query | Yes, often empty | No | Compact conditional section | A/C |
| Schedule/rest | M4 feature snapshot + local fixtures | Yes for named fixtures | No | Team-paired summary | A |
| Expected/confirmed XI | M10 snapshots | Infrastructure only; 0/12 current | No UI-blocking change | Compact unavailable until evidence | C |
| XI Delta/uncertainty | M10 snapshot fields | When XI exists | No | Direction and quality rows | A/C |
| Objective context | M11 context snapshots | 12/12 partial | No | Plain objective state | A |
| Manager regime | M11 fields | Unknown in current examples | No | Compact unknown | C |
| Weather | M11 interface | Backtest-ineligible/unavailable | No | Hide/compact unavailable | C |
| Validated model confidence | no canonical confidence model | No | New future model/evaluation capability | Keep explicit unavailable | D |
| Prospective count/scoring | prospective observations/evaluations | 10/0 | No | User-first performance composition | A/C |
| Calibration chart | evaluator fields | No evaluated sample | No for eventual display | Render only when sufficient | C |
| Market/baseline performance comparison | not yet in current performance read model | No | Future evaluator/read contract | Do not imply | D |
| System, usage, quota and storage | existing System/Cost reads | Yes | No | Relocate to secondary menu | A |
| Personal watchlist | no user persistence | No | New capability required | Omit from this milestone | D |

The implementation milestone must prioritise A and B. C remains honest and
compact. D does not block the product redesign and must not be improvised.

## 18. Validation against real production fixtures

All values below were read from production on 2026-08-13. No example data is
invented.

### 18.1 Annecy–Rodez

Proposed card:

```text
19:45 · Ligue 2 · SHADOW
Annecy — Rodez                  H 42.1  D 26.4  A 31.5
Ranked difference: Away +2.8 pp       Raw EV +0.7% (quiet)
Football evidence Very low · Market evidence Not actionable / stale
Pass — evidence too weak
```

Drawer context: lambdas `1.39–1.17`; Annecy won 1–0 at Pau, Rodez won 3–1
against Laval; both have six rest days; rest is balanced; context is partial;
XI is unavailable. Those history/schedule facts are `Context only` for the
current pooled artifact.

### 18.2 Grenoble–Metz

Proposed card:

```text
19:45 · Ligue 2 · SHADOW
Grenoble — Metz                 H 42.1  D 26.4  A 31.5
Large disagreement: Home +15.3 pp     Raw EV +43.1% (quiet)
Football evidence Very low · Market evidence Strong / current
Pass — evidence too weak
```

Drawer comparison: model Home `42.1%`, WH fair Home `26.8%`, offered `3.40`,
model fair `2.38`. Grenoble lost 2–4 at Dunkerque; Metz beat Guingamp 2–1;
both have six rest days. The design makes the large disagreement visible but
keeps the pass reason and FEQ in the same block.

### 18.3 Guingamp–Boulogne — large Shadow anomaly

Proposed Opportunities card:

```text
#1 · 19:45 · Ligue 2 · SHADOW
Guingamp — Boulogne              H 9.6  D 37.9  A 52.5
Ranked opportunity: Away +31.7 pp      Raw EV +131.0% (subordinate)
Football evidence Very low · Market evidence Not actionable / stale
Pass — evidence too weak
Also ranked: Draw #5
```

The drawer separately reports Largest disagreement: Home `-42.6 pp`, because
the model Home probability is `9.6%` versus WH fair `52.3%`. This removes the
current conflict between “best” and “ranked positive”. Guingamp lost 1–2 at
Metz; Boulogne drew 0–0 with Nancy; both have six rest days; XI is unavailable.
The older artifact has ten eligible fit samples and remains uncalibrated.

### 18.4 Wolves–Blackburn — forecast unavailable

Proposed card:

```text
20:00 · Championship · SHADOW
Wolves — Blackburn
Forecast unavailable · Not enough team history
William Hill available / current · Context partial
Not assessed
```

The drawer leads with one compact unavailability row while still showing the
real William Hill market and objective context. Both Last 5 lists are empty;
rest and next fixture are unknown; adjacent pressure is incomplete; XI is
unavailable. No large empty Forecast or Comparison panel is rendered.

## 19. Final design acceptance

1. **Understand important matches in under 30 seconds?** Yes. Football cards
   begin immediately and Opportunities is one Today view.
2. **Inspect ten fixtures without losing place?** Yes. Intercepted drawer,
   previous/next, replace navigation and focus/scroll restoration provide one
   continuous review session.
3. **Understand model versus William Hill without another page?** Yes. Every
   card has the strongest comparison and the drawer has complete 1X2 rows.
4. **Distinguish magnitude from evidence quality?** Yes. Difference, FEQ, BAQ,
   decision and EV have separate labels and visual channels.
5. **Understand why the model differs?** Yes, where active-driver linkage can
   be reconstructed exactly; otherwise the UI explicitly limits itself to
   context-only evidence.
6. **Never confuse Production and Shadow?** Yes. Mode-specific queries, URL
   state and one persistent Shadow treatment prevent substitution.
7. **Compact empty states?** Yes. Component absence becomes one row.
8. **Technical infrastructure outside primary workflow?** Yes. It moves to the
   secondary menu.
9. **Mobile preserves decision hierarchy?** Yes. H/D/A, disagreement, evidence
   and decision remain visible.
10. **Mostly existing data?** Yes. The matrix is dominated by A/B work; C/D
    gaps are explicitly non-blocking and cannot be fabricated.

The central test therefore passes at design level: the proposed product lets a
user scan, identify, understand, inspect and advance through real matches with
minimal friction while retaining every governance boundary.
