# Gate 1 Free-Tier Operating Decision

**Status:** FROZEN — empirical pass with guarded operating envelope

## Decision

ElevenVector V1 proceeds on a **free-tier-first, local-compute-first** architecture. No paid provider is required for the normal automatic daily workflow based on the empirical 2026-08-11 simulation.

## Empirical evidence

Observed William Hill universe returned 768 events; 751 were within the 30-day horizon. Conservative mapped primary prediction universe contained 340 events. 258 events remained `UNMAPPED_REVIEW` in the first mapping pass.

Peak-day scenarios:

| Scenario | Highlightly | Odds-API.io | The Odds API credits | Result |
|---|---:|---:|---:|---|
| LEAN_WARM | 36 | 12 | 8 | PASS 15/15 |
| BASE_WARM | 59 | 12 | 10 | PASS 15/15 |
| USER_STRESS_WARM | 68 | 12 | 16 | PASS 15/15 |
| STRESS_WARM | 91 | 12 | 16 | PASS 14/15 |
| COLD_START | 113 | 12 | 10 | PASS 13/15 |

30-day BASE_WARM projection from the first empirical run:
- Highlightly: 228 requests;
- Odds-API.io: 56 requests;
- The Odds API: 88 credits;
- The Odds API projected reserve: 82.4% of 500-credit monthly allowance.

USER_STRESS_WARM projected 178 The Odds API credits, leaving 64.4% monthly reserve.

## Interpretation

The normal production target is `BASE_WARM`, not `STRESS_WARM` or `COLD_START`.

The normal and user-stress operating envelopes passed every observed day. Peak stress can approach Highlightly's daily ceiling; cold-start can exceed it. This does not justify a paid plan. It justifies cache-first bootstrap, staged ingestion and quota guards.

## Unmapped review conclusion

The top unmapped events were predominantly outside the default prediction universe or supporting-context competitions rather than missing primary domestic top flights. Examples included:
- UEFA Conference/Europa/Champions League qualification — context-only;
- Scotland Challenge Cup — context-only/excluded from default prediction;
- Leagues Cup — supporting context when relevant;
- England National League — excluded lower tier;
- USA USL Championship — excluded lower tier;
- Argentina Primera B Nacional — excluded lower tier;
- Spain LaLiga 2 — excluded lower tier;
- Netherlands Eerste Divisie — excluded lower tier;
- France Ligue 3 — excluded lower tier;
- Japan J2 — excluded lower tier;
- CONMEBOL Libertadores/Sudamericana — context-only.

South Africa Premiership and Saudi Pro League appeared in the William Hill catalogue but are not part of the current approved product geography. Their presence does not create a coverage gap.

Therefore the 258 `UNMAPPED_REVIEW` count does not invalidate the request-budget result. Provider/competition mapping remains versioned and can be extended when an approved primary competition is found missing.

## Highlightly 429 observation

The quota probe returned HTTP 429 during the detailed audit session. The session had already made many manual Highlightly requests while empirically validating coverage.

This is treated as operational evidence for the quota-reserve architecture, not as evidence that `BASE_WARM` is unsustainable. Automatic production must never reproduce the manual audit request pattern.

When Highlightly quota is unavailable/exhausted:
1. local prediction engine continues;
2. cached evidence is used with freshness state;
3. low-value enrichment is disabled;
4. remaining capacity is reserved for user-selected/top candidates;
5. no paid upgrade is triggered automatically.

## Frozen V1 operating policy

1. `FREE_ONLY` is the default cost mode during V1 validation.
2. `BASE_WARM` is the default automatic operating envelope.
3. Immutable completed history is ingested/cached and never routinely refetched.
4. S1 screening is local.
5. Highlightly deep enrichment is shortlist-only.
6. The Odds API BTTS/O-U enrichment is shortlist/candidate-only.
7. Near-kickoff refresh is restricted to user-selected/WATCH/CANDIDATE/ACTIONABLE/top-ranked fixtures.
8. Cold-start/bootstrap work is staged across quota windows rather than forcing one-day completion.
9. Stress mode must throttle before Highlightly reaches its hard limit.
10. Paid provider upgrade requires a new empirical business case and cost preflight.

## Quota guard direction

Until live telemetry refines thresholds, V1 should preserve meaningful reserve rather than operate close to the provider ceiling. Normal automation should target materially below 80% of a known daily quota.

The empirical BASE_WARM peak of 59 Highlightly requests/day provides substantial headroom for manual analyses and near-kickoff exceptions.

## Gate 1 conclusion

**PASS.**

The free-tier-first architecture is sufficiently sustainable to proceed to implementation and prospective shadow evaluation. Paid data/API services are not part of the V1 baseline requirement.

Re-open this decision only if live shadow telemetry shows one of the following:
- shortlist recall is materially harmed by the cost funnel;
- required primary competitions are missing from free sources;
- essential decision-critical evidence repeatedly fails freshness requirements;
- normal production usage exceeds the guarded free-tier envelope;
- a paid source demonstrates measurable forecast/actionability gain worth its preflight cost.
