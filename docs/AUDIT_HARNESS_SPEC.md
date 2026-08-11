# ElevenVector Provider Audit Harness Specification

**Status:** Gate 1 design/research tooling only. This is not application implementation.

## Purpose

Manual one-off curl/Python commands are no longer sufficient for a defensible coverage audit. ElevenVector needs a reproducible, quota-aware audit harness that measures provider capability before any production data architecture is frozen.

The harness exists only to answer design questions. It must not become an accidental production ingestion layer.

## Governing rules

- Read-only against providers.
- Secrets are read only from local environment variables; never printed or persisted.
- Every request is counted by provider and audit run.
- Provider error, authentication error, rate limit, unsupported endpoint, successful-empty response, successful-partial response and successful-data response are distinct states.
- Raw responses are stored outside Git by default under a temporary/local audit directory.
- No automatic retry loops that can consume quota unexpectedly.
- Default runs use a small representative benchmark set; full-universe audits require an explicit flag.
- Current-season evidence is mandatory where the provider claims current-season support.
- Marketing/documentation claims are recorded separately from empirical evidence.
- A capability is not marked supported merely because a field exists; completeness and usefulness must be measured.

## Benchmark universe

Initial representative leagues:

1. England Premier League — major Western European, season-spanning calendar.
2. Norway Eliteserien — Scandinavian calendar-year league.
3. Bulgaria First League — smaller Eastern European league.
4. Serbia Super Liga — Balkan league.
5. Austria Bundesliga — Central European league.
6. Switzerland Super League — Central European league.
7. Türkiye Süper Lig — major target league.
8. Japan J1 League — Asian calendar-year league.
9. South Korea K League 1 — Asian calendar-year league.
10. China Super League — Asian calendar-year league.
11. Brazil Serie A — major South American calendar-year league.
12. Argentina Liga Profesional — major South American league.
13. Uruguay Primera División — smaller South American league.
14. Bolivia Primera División — smaller South American/high-altitude context case.

The benchmark may expand only when a data question requires it.

## Capabilities to measure

For each provider/league where applicable:

- current fixture discovery;
- completed fixture history;
- cross-competition team last five;
- head-to-head history;
- next three fixtures across all competitions;
- competition/round/date/status/score;
- venue and location;
- referee;
- team match statistics;
- player match statistics;
- player ratings;
- minutes played and starter/substitute state;
- confirmed starting XI availability and timing;
- squad/current roster;
- player season statistics;
- injury status;
- injury type/reason;
- injury start date;
- expected/actual return date where available;
- suspension status/reason;
- suspension expiry/return fixture where available;
- transfer history;
- player market value/current value/history where available;
- team/squad market value if directly supplied;
- odds if available, for future benchmark only;
- provider-native predictions if available, for benchmark only;
- match news/context if available;
- freshness/update timestamps where exposed.

## Evidence grades

Each capability receives separate dimensions rather than one boolean:

- **Availability:** YES / PARTIAL / NO / UNKNOWN.
- **Completeness:** 0–100 where measurable.
- **Freshness:** REALTIME / SAME_DAY / DAILY / STALE / UNKNOWN.
- **Empirical confidence:** HIGH / MEDIUM / LOW based on repeated samples.
- **Source role:** PRIMARY_CANDIDATE / VERIFIER / FALLBACK / BACKTEST_ONLY / UNSUITABLE.

League-level coverage grades A–D are derived later; they are not hard-coded by the harness.

## Output

Each run should produce machine-readable JSON plus a concise Markdown/terminal summary containing:

- provider;
- timestamp;
- plan/tier if discoverable;
- requests consumed by the run;
- league tested;
- fixture/team/player identifiers used;
- capability results;
- errors/limitations;
- notes requiring manual verification.

No secret or authentication material may appear in output.

## Highlightly first-pass findings

Empirically verified on 2026-08-11 using a current Liga Profesional Argentina fixture:

- current 2026 match discovery: YES;
- Basic tier response explicitly reported all returned data available with current plan;
- match detail: YES;
- venue/referee/forecast/events: YES;
- team match statistics: YES, 40 statistics per sampled team;
- player box score: YES, 23 sampled players for one team;
- player match rating: YES;
- minutes/position/substitute state: YES;
- last five: YES, exactly five returned in sample;
- provider prematch/live prediction fields: YES;
- confirmed pre-match XI: not yet verified;
- injuries/suspensions/transfers/market value/next-three: not yet verified.

## Gate rule

The harness may be created and used during Gate 1 because it is research infrastructure needed to complete the design. It must remain isolated from future application code. Production implementation remains prohibited until Gate 10.
