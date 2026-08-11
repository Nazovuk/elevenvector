# ElevenVector Product Definition

**Status:** v0.1 — design draft

## Product thesis

ElevenVector is a private football match-intelligence and decision-support system that turns broad match data, player and squad information, schedule context, and probabilistic modelling into concise, inspectable match cards and ranked daily selections.

Its core question is not simply **“Who will win?”** but:

> **What is the most defensible interpretation of this match right now, how uncertain is it, what critical information could change the view, and is there a sufficiently strong selection to act on?**

## Primary user

One primary user. Personal use only in the initial product.

The product should optimise for speed of decision-making, analytical depth on demand, and trust in the underlying evidence rather than onboarding, growth, monetisation, or social features.

## Core jobs to be done

### A. Analyse a user-selected match

The user can browse or search the covered fixtures, select a match, and request a prediction. The system should return:

- home-win probability;
- draw probability;
- away-win probability;
- Both Teams To Score (BTTS / KG) probability;
- confidence/uncertainty assessment;
- critical alerts such as injuries, suspensions, likely rotation, fixture congestion, unusual weather, or high-stakes match context;
- concise expectation/analysis explaining the football and statistical reasons behind the probabilities;
- inspectable evidence and deeper detail on demand.

### B. Understand both teams before selecting a match

For each team, ElevenVector should make available:

- squad value or an approved alternative squad-strength measure;
- key players;
- recent incoming transfers;
- recent outgoing transfers;
- injuries and expected absence duration/return where reliable;
- suspensions and return eligibility where reliable;
- last five official matches across competitions;
- relevant previous head-to-head matches against the current opponent;
- next three official fixtures across all competitions;
- home/away performance context;
- recent team form and player-performance context.

### C. Find the strongest opportunities without manually screening every match

ElevenVector scans the day's eligible matches and produces ranked reports such as:

- **Top 5 Overall Selections**;
- **Top Winners**;
- **Top BTTS/KG Selections**;
- **Today's Traps / Avoid / Wait for XI**.

Ranking must not be based only on raw outcome probability. It should account for model confidence, data quality, prediction stability, context uncertainty, and eventually market/value information if that module is approved.

## Geographic coverage target

Initial target universe:

- the top domestic league of each European country in the approved coverage set;
- Japan — J1 League;
- South Korea — K League 1;
- China — Chinese Super League;
- the top domestic league of each South American country in the approved coverage set.

International/continental club competitions must also be ingested when required to understand fixture congestion, rotation, match importance, or recent form, even if they are not all exposed as primary browsing competitions. This includes at minimum relevant UEFA and CONMEBOL club competitions.

**Important:** exact country/competition inclusion is not yet frozen. Coverage must be validated against real free data availability during the Data Design phase before implementation scope is approved.

## Match card — default information hierarchy

The default match card should remain compact and decision-oriented. Candidate information:

1. Teams, competition, kickoff, venue/home-away status.
2. 1/X/2 probabilities.
3. BTTS/KG probability.
4. Confidence indicator.
5. One primary selection/status such as BET / LEAN / PASS / WAIT FOR XI, if the final product design approves this vocabulary.
6. Critical alerts only.
7. Short match expectation.

Detailed statistics, formulas, sources, model-component contributions, historical matches, squad tables, and other dense information should be available through progressive disclosure rather than shown by default.

## Prediction outputs

Mandatory initial outputs:

- P(Home Win)
- P(Draw)
- P(Away Win)
- P(BTTS Yes)

Candidate later outputs, subject to design approval:

- Over/Under 2.5
- expected goals by team
- likely score distribution
- double chance
- value versus market odds

These later outputs must not distract from the core V1 before their modelling quality is validated.

## Context dimensions to be designed

The final model specification should assess whether and how to use:

- long-term team strength;
- league strength;
- opponent-adjusted recent form;
- home/away attack and defence;
- goals and expected-goal data where reliable;
- shots/chance quality where available;
- individual player current performance;
- expected XI strength;
- injuries;
- suspensions;
- transfer-window changes;
- replacement quality and squad depth;
- days of rest;
- minutes/workload over recent windows;
- fixture congestion;
- next-match importance;
- rotation probability;
- current competition incentives/title/relegation/cup context;
- travel burden;
- weather, with emphasis on material/extreme conditions;
- manager change and tactical regime change where measurable;
- relevant head-to-head context at low default model weight;
- confirmed starting lineups.

No factor is guaranteed a fixed weight merely because it appears on this list. The Prediction Design phase must determine the mathematical treatment and evidence standard for every factor.

## Key product distinction

ElevenVector should clearly separate:

### Statistical baseline
A reproducible probability derived from the core team/goal model.

### Context-adjusted prediction
A probability incorporating approved, evidence-backed contemporary context such as missing players, schedule pressure, expected XI, and match importance.

Where useful, the UI should show the movement, for example:

> Baseline Away Win: 68%  
> Context-adjusted: 59% ↓  
> Main drivers: rotation risk, two high-impact absences.

This makes the system inspectable rather than magical.

## Confidence is not probability

A high outcome probability may still have low analytical confidence if:

- lineups are uncertain;
- injury evidence conflicts;
- league data quality is poor;
- the model components disagree materially;
- a major transfer or managerial regime change creates little usable history;
- free data coverage is incomplete.

The design must therefore create a separate confidence methodology.

## Time-sensitive prediction lifecycle

A match can have multiple immutable prediction snapshots:

- early/pre-match;
- refreshed pre-XI;
- confirmed-XI;
- optional later snapshots if critical verified information changes.

A newer prediction does not erase the old prediction. This is required for auditability and model evaluation.

## Explanation layer

AI, if enabled, may help:

- extract relevant structured facts from reliable text sources;
- reconcile or flag conflicting information;
- turn structured model evidence into concise football analysis;
- explain why a probability moved.

AI must not independently invent the core probabilities or silently override mathematical model outputs.

The product should continue to function without paid AI.

## Free-tier constraint

The initial personal version should be architected to operate at or near zero recurring infrastructure/data cost.

This is a design constraint, not permission to lower truth standards. If a required field is unavailable or unreliable in the free data universe, ElevenVector should explicitly represent that limitation and the design phase should decide whether to derive, omit, manually supplement, or later pay for the field.

## Explicitly out of scope for initial product

- public accounts;
- multi-user permissions;
- subscriptions;
- payment processing;
- public tips feed;
- affiliate betting links;
- social sharing/community;
- bookmaker account integration;
- automated bet placement;
- commercial sports-data redistribution;
- mobile native apps unless later justified; responsive web is the default assumption.

## Product success criteria — design hypothesis

ElevenVector succeeds if it can:

1. let the user inspect a chosen match faster and more systematically than manual research;
2. surface material facts that simplistic prediction systems miss, especially absences, rotation, fixture pressure, and lineup changes;
3. produce calibrated probabilities rather than confident-looking guesses;
4. clearly distinguish strong evidence from incomplete/uncertain evidence;
5. rank a day's matches without encouraging forced selections;
6. improve measurably through stored predictions, outcomes, calibration, and model evaluation;
7. remain low-noise and fast enough for daily personal use.

## Open design questions

The following remain intentionally unresolved and will be handled in later design documents:

- exact league/country universe after data validation;
- exact source/provider stack;
- whether squad market value is reliable enough to remain a first-class field;
- exact player-impact methodology;
- exact statistical/ensemble architecture;
- exact context-adjustment methodology;
- confidence formula;
- daily ranking/Selection Score formula;
- whether and when bookmaker odds/value enter the product;
- exact UX and visual design;
- refresh schedule and API request budget;
- persistent-memory document structure;
- final implementation stack and database schema.

## Design gate

This document is not implementation authorisation. It defines the initial product problem and boundaries only. Data, prediction, UX, validation, and system architecture must be completed and approved before coding begins.
