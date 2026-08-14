# M13.19 Production Capacity Model

**As of:** 2026-08-14
**Decision:** ElevenVector's full target universe is operationally feasible, but a reliable finished product should not be designed around the 100-request/day Highlightly development plan or Vercel Hobby's daily cron. The minimum production posture is Highlightly Pro, Vercel Pro, a usage-based Neon Launch database before the projected 0.5 GB threshold, and governed market-provider capacity selected by bookmaker coverage rather than raw request volume.

## Executive result

The current retained schedule sample contains 246 fixtures over seven London dates for 38 active competitions. A conservative maximum-scope planning factor of `124 / 38 = 3.2632` produces an estimated 803-fixture seven-day horizon: 54 on a typical weekday, 268 on a typical weekend day, and 291 on the observed peak pattern. These are planning estimates, not claims that every pending competition will be activated or in season simultaneously.

Optimized steady state is materially smaller than the old 80-request full-horizon scan. It refreshes only TTL-due dates and adds one far-end date as the horizon rolls. The full four-pass production model estimates 29 Highlightly units on a typical weekday, 82 on a weekend day, 91 on a peak day, and about 1,320 units/month including targeted rich evidence. Bootstrap remains bounded at 80 requests/run and is deliberately a separate mode.

## Evidence and method

### Measured source facts

The production database was queried read-only. It contained 38 active provider competitions, 290 fixtures, 114 teams and 31,965,184 bytes. Retained Highlightly date feeds for 2026-08-14 through 2026-08-20 contained 246 exact active-registry fixtures. Weekend dates contained 75 and 89 target fixtures; the largest retained date contained 89. The global provider feeds exposed `totalCount` and required 11 weekday pages and 14 weekend pages at a 100-row page size.

Highlightly's official matches contract supports date, league, country, team, season, limit and offset filters and returns pagination `totalCount`; no documented updated-since filter exists. The implementation therefore uses a date-scoped global feed because the observed 1–8 pages/date are cheaper than a 38-competition fan-out, while durable date/offset checkpoints avoid rescanning fresh dates. See [Highlightly football API documentation](https://highlightly.net/football-api/documentation/).

### Planning boundary

The maximum competition count is the product-scope upper bound: 55 UEFA associations × two tiers, ten CONMEBOL Tier-1 leagues and four special Tier-1 targets = 124. Provider-pending evidence does not imply that all 124 will become ACTIVE. Scaling the observed 38-competition sample to 124 intentionally gives a conservative capacity envelope; it does not fabricate provider identities or fixtures.

| Volume | Observed basis | Full-scope estimate |
|---|---:|---:|
| Typical weekday | 82 fixtures / 5 weekdays | 54/day |
| Typical weekend | 164 fixtures / 2 days | 268/day |
| Peak day | 89 fixtures | 291/day |
| Seven-day horizon | 246 fixtures | 803 |

Seasonality is the main uncertainty. The retained week is a real August snapshot but is not a complete annual distribution. Capacity should be reviewed after four in-season weeks; it should not be reduced before that evidence exists.

## Provider demand

### Highlightly

| Product level | Typical | Weekend | Peak | Monthly |
|---|---:|---:|---:|---:|
| Fixtures visible, lean two-pass | 9 | 14 | 16 | approximately 350 |
| Analysed product | same steady-state provider units; completed results and basic form derive from persisted feeds | same | same | same |
| Rich decision product, four-pass + targeted statistics | 29 | 82 | 91 | approximately 1,320 |

Rich evidence assumes one statistics request for 20% of fixture activations, selected by decision value. It is not a request for every fixture. Result/status collection is included in date-feed refresh; prospective capture is local and costs zero provider units.

Highlightly publishes Basic at $0 with 100 requests/day, Pro at $9.49/month with 7,500/day, and Ultra at $20.99/month with 25,000/day. Pro is the minimum reliable production capacity because peak steady-state plus reserve approaches the Basic ceiling and bootstrap/recovery can use 80 requests before normal work. No purchase is authorized here. See [Highlightly Football API pricing](https://highlightly.net/football-api/).

### Odds-API.io

The model prioritizes 20% of fixtures and preserves the existing ten-event batch. Two useful refreshes estimate 6 units on a typical weekday, 14 on a weekend day, 28 on a peak four-refresh day, 58/week and about 252/month. The current 500/day free request capacity is numerically sufficient; bookmaker entitlement is the deciding constraint. The free plan exposes two recreational bookmakers, while Solo is £49/month for two bookmakers including sharp/exchange access and 5,000 requests/hour. William Hill must remain empirically verified for the selected plan. See [Odds-API.io pricing](https://odds-api.io/) and [multi-event batching](https://docs.odds-api.io/api-reference/odds/get-odds-for-multiple-events).

### The Odds API

This remains a scarce fallback, capped to five governed competition keys and high-FEQ/unsupported-route evidence. The model estimates 3 credits on a typical day, 5 on weekend/peak days, 109/month for lean fallback and 436/month at four refreshes/day. The implementation now treats its allowance as monthly, not daily.

The official free plan includes 500 credits/month. Paid plans currently start at $30/month for 20,000 credits. One `h2h` market in one region costs one credit; events/sports discovery is free. The 250-credit reserve makes lean fallback feasible on Free but not the full 436-credit envelope, so full production requires the 20K tier or a lower proven fallback cadence. See [The Odds API pricing](https://the-odds-api.com/) and [official quota-cost documentation](https://the-odds-api.com/liveapi/guides/v4/).

## Database capacity

Observed indexed relation sizes imply approximately 32 KB per fully activated fixture after accounting for the current fixture-to-feature, prediction, market, decision, prospective and refresh-item fan-out. The estimate includes current index/table overhead and is intentionally rounded.

| Horizon | Projected database size | Plan implication |
|---|---:|---|
| 30 days | 143,741,184 bytes (143.7 MB) | Neon Free storage remains sufficient |
| 6 months | 702,621,184 bytes (702.6 MB) | exceeds current 0.5 GB Free storage |
| 12 months | 1,373,277,184 bytes (1.37 GB) | Neon Launch required without retention/archival changes |

Neon currently documents Free at 0.5 GB and 100 CU-hours/project/month. Launch is usage-based at $0.106/CU-hour and $0.35/GB-month, with a typical 1 GB intermittent workload illustrated at about $15/month. Exact compute spend depends on measured active CU-hours and is not inferred from storage alone. See [Neon pricing](https://neon.com/pricing).

## Scheduler and runtime

Vercel Hobby's once-daily cron can maintain a development demonstration but cannot provide useful intraday market/status freshness. Lean production needs two scheduled runs/day; full production needs four (morning, midday, pre-evening and late status/outcome collection), with manual recovery available from durable checkpoints. Each run is page-bounded and resumable; provider calls remain server-side.

Vercel documents Hobby cron at once/day with timing precision up to ±59 minutes, while Pro supports once/minute schedules. Pro is therefore the minimum finished-product scheduler even though the predicted workload is far below its minute-level limit. Current Pro pricing is $20/month with $20 usage credit. See [Vercel cron limits](https://vercel.com/docs/cron-jobs/usage-and-pricing) and [Vercel pricing](https://vercel.com/pricing).

## Operating envelopes

| Envelope | Capacity | Current official cost indication | Capability |
|---|---|---:|---|
| DEVELOPMENT | Highlightly Basic 100/day; Odds-API.io Free 500/day; The Odds API Free 500/month; Neon Free; Vercel Hobby | $0/£0 | bounded tests, daily demo, reserve-preserving deferred work |
| LEAN PRODUCTION | Highlightly Pro 7,500/day; Odds-API.io Free if William Hill entitlement remains proven, otherwise Solo; The Odds API Free lean fallback; Neon Launch when storage crosses 0.5 GB; Vercel Pro | about $29.49/month plus Neon usage, or +£49/month if Odds-API.io Solo is required | full universe visibility, two daily refreshes, controlled market prioritization |
| FULL PRODUCTION | Highlightly Pro; Odds-API.io Solo or higher based on required bookmaker count; The Odds API 20K; Neon Launch; Vercel Pro | about $59.49/month + £49/month + Neon usage | four daily refreshes, robust fallback and targeted rich evidence |

Currency totals are deliberately not converted because no exchange-rate assumption was authorized. Taxes, commercial licensing and provider-specific retention rights remain procurement checks, not engineering assumptions.

## Capacity conclusion

The full intended universe is not constrained by the development quota in the architecture. The free plan limits only what can execute today. Durable catalogue/date checkpoints, explicit BOOTSTRAP and STEADY_STATE modes, selective TTL refresh, request batching and provider-specific reserves give a production path with no scope reduction. The remaining evidence limitation is catalogue completion after quota reset; pending targets remain pending until exact evidence resolves them.
