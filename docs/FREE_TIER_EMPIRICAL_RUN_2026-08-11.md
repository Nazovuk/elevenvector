# ElevenVector Free-Tier Empirical Run — 2026-08-11

**Status:** First real provider/quota simulation run

## Observed output

- William Hill events returned: 768
- William Hill events within 30-day horizon: 751
- mapped eligible ElevenVector events within 30 days: 340
- unmapped-review events: 258

### 30-day projected scenario usage

| Scenario | Highlightly | Odds-API.io | The Odds API credits | The Odds API reserve |
|---|---:|---:|---:|---:|
| LEAN_WARM | 151 | 56 | 70 | 86.0% |
| BASE_WARM | 228 | 56 | 88 | 82.4% |
| USER_STRESS_WARM | 363 | 56 | 178 | 64.4% |
| STRESS_WARM | 334 | 56 | 136 | 72.8% |
| COLD_START | 412 | 56 | 88 | 82.4% |

Live quota probes:
- The Odds API remaining after audit: 497
- Highlightly remaining header: unavailable from probe response; this is an observability gap, not evidence of quota failure.

## Preliminary conclusion

The current cost funnel appears strongly viable on free tiers in warm steady-state. The scarce The Odds API resource remains well inside the 500-credit monthly design limit in LEAN, BASE and STRESS scenarios, with substantial reserve. Even the USER_STRESS scenario projects 178 credits over the sampled 30-day fixture horizon, retaining 64.4% of the monthly allowance.

Odds-API.io discovery/batching cost is negligible relative to its free envelope in this run.

Highlightly projected totals are also modest, but its allowance is daily rather than monthly; therefore 30-day totals alone are insufficient for final acceptance. Peak single-day usage must be inspected before freeze.

## Remaining blockers before free-tier freeze

1. Inspect peak-day request counts by provider for all scenarios, especially Highlightly.
2. Inspect the 258 `UNMAPPED_REVIEW` events and reconcile whether any are valid primary-universe competitions currently missing from the slug allowlist.
3. Re-run after reconciliation so eligible fixture count is not understated.
4. Repeat on representative future busy/peak match periods as prospective evidence accumulates.

## Interpretation discipline

This run validates architecture economics, not model prediction quality. It does not yet prove shortlist recall or actionability recall because production model outputs do not exist. Those metrics become measurable during backtest/shadow operation.

No paid API or AI dependency is justified by this result. The default design remains `FREE_ONLY` capable.
