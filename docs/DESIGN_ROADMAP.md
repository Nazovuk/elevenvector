# ElevenVector Design Roadmap

**Status:** Active design programme

The design programme must complete and approve the following gates before implementation begins.

## Gate 0 — Project Charter & Product Definition

Outputs:
- project charter;
- personal-use boundary;
- design-first rule;
- core jobs to be done;
- initial coverage target;
- mandatory prediction outputs;
- explicit out-of-scope list.

Exit criteria:
- product purpose and boundaries are coherent;
- no implementation is authorised.

## Gate 1 — Coverage & Data Architecture

Design and validate:
- exact country and top-flight competition universe;
- required continental competitions for context;
- canonical competition/team/player/fixture identifiers;
- required data dictionary;
- provider-by-provider real coverage matrix;
- free-tier request budgets and refresh frequencies;
- official-source discovery strategy;
- injury/suspension freshness rules;
- transfer data requirements;
- squad value / squad-strength policy;
- historical depth requirements;
- source hierarchy and conflict resolution;
- provenance, timestamps, confidence and staleness states;
- fallback and missing-data rules;
- cache and snapshot policy.

Mandatory validation:
- test representative leagues from Western Europe, Eastern Europe, Scandinavia/Baltics, Balkans, Japan, South Korea, China, Brazil/Argentina and smaller South American leagues;
- measure what the proposed free sources actually return rather than relying on marketing claims.

Exit criteria:
- every mandatory product field has a defined acquisition/derivation/manual/unknown policy;
- free-tier feasibility is quantified;
- unacceptable data gaps are visible before model design is frozen.

## Gate 2 — Football Intelligence Feature Model

Design the football concepts before mathematical implementation:
- team long-term strength;
- league-strength adjustment;
- opponent-adjusted recent form;
- home/away attack and defence;
- player current-form and impact concepts;
- expected XI strength;
- injuries and suspensions impact;
- squad depth and replacement quality;
- transfer/regime-change handling;
- fixture pressure;
- rest and workload;
- rotation probability;
- match importance/incentive;
- travel burden;
- weather significance;
- tactical/context signals that are measurable enough to use;
- low-weight H2H policy;
- confirmed-lineup delta.

Exit criteria:
- every candidate feature has an explicit definition, rationale, data requirement, uncertainty policy and proposed modelling treatment;
- weak or non-measurable factors are removed rather than hand-waved into the model.

## Gate 3 — Prediction Architecture

Design:
- target probabilities: 1/X/2 and BTTS;
- baseline team-strength model;
- goal model (e.g. Poisson/Dixon-Coles family or justified alternative);
- recent-form treatment;
- ensemble architecture;
- context adjustment methodology;
- expected-XI adjustment;
- probability normalisation;
- missing-data behaviour;
- league-specific adaptation policy;
- cold-start handling;
- model versioning;
- reproducibility requirements.

Mandatory decision:
- distinguish statistical baseline from context-adjusted output.

Exit criteria:
- the full mathematical pipeline can be described end-to-end without writing production code;
- no feature enters the model with an undefined mechanism.

## Gate 4 — Confidence, Calibration & Validation Design

Design:
- confidence methodology independent of outcome probability;
- data-quality component;
- model-agreement component;
- lineup certainty component;
- context certainty component;
- prediction stability component;
- Brier score;
- log loss;
- calibration curves/bins;
- 1X2 and BTTS evaluation;
- performance by league, home/away, favourite strength and prediction age;
- baseline-vs-context uplift testing;
- backtest leakage safeguards;
- immutable prediction snapshots;
- confirmed-XI evaluation;
- minimum evidence required before a model version is trusted.

Exit criteria:
- the project has a defensible answer to “How will we know whether ElevenVector is actually good?”

## Gate 5 — Decision & Ranking Architecture

Design:
- probability versus confidence distinction in decisions;
- BET / LEAN / PASS / WAIT-FOR-XI vocabulary or approved alternative;
- Today's Best ranking methodology;
- Top Winners;
- Top BTTS;
- Today's Traps;
- Selection Score;
- uncertainty penalties;
- data-quality penalties;
- model-disagreement penalties;
- optional future market/value layer without contaminating the initial model.

Exit criteria:
- the system cannot manufacture a “best pick” merely because the UI expects five selections;
- PASS and empty/short lists are first-class valid outcomes.

## Gate 6 — UX & Information Architecture

Design all major journeys and information hierarchy:
- Today;
- match selection/search;
- Match Intelligence detail;
- Team detail;
- Best Picks;
- Today's Traps;
- Model Performance;
- source/evidence inspection;
- settings/coverage controls;
- pre-XI versus confirmed-XI states;
- loading/stale/unknown/conflicting-data states;
- responsive desktop/mobile behaviour.

Principle:
- high-value signals first;
- deep evidence, tables, formulas and sources progressively disclosed.

Exit criteria:
- screens and interactions can be implemented without product decisions being invented during coding.

## Gate 7 — System & Operations Architecture

Design:
- provider abstraction;
- ingestion and normalisation;
- canonical database entities;
- prediction and evidence snapshots;
- refresh scheduler;
- cache strategy;
- API request budgeting;
- rate-limit behaviour;
- failure/retry behaviour;
- stale-data policy;
- weather integration;
- AI provider boundary;
- secrets/config;
- audit logging;
- observability;
- local/dev/prod environments;
- backup/export strategy for personal data and model history.

Exit criteria:
- technical implementation has a settled blueprint but still no feature code is required.

## Gate 8 — Implementation Blueprint

Only after Gates 0–7 are approved:
- final technology stack;
- database schema;
- repository structure;
- canonical documentation map;
- migration strategy;
- milestone sequence;
- acceptance criteria per milestone;
- unit/integration/e2e/model tests;
- Codex model allocation and prompt strategy;
- token/credit budget;
- release gates;
- rollback policy.

Exit criteria:
- an implementation agent can execute rather than architect.

## Gate 9 — Persistent Brain

Create the project's durable operating memory from all approved design work:
- AGENTS.md / agent operating rules;
- canonical product rules;
- data-source rules;
- prediction/model rules;
- UX rules;
- system architecture rules;
- implementation/release discipline;
- decision log and supersession policy.

The Persistent Brain must tell future agents which documents are canonical and what they must inspect before changes.

Exit criteria:
- a fresh agent can enter the repository and understand the approved product without relying on chat history.

## Gate 10 — Implementation Authorisation

Coding may begin only when:
- Gates 0–9 are complete enough and internally consistent;
- unresolved design questions are explicitly classified as non-blocking;
- the user explicitly authorises implementation.

Until then, the repository remains a design repository.
