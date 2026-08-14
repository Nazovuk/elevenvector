# M13.17 Live Decision Board operational contract

`product-refresh-v1.4.0` makes synchronized current-match intelligence the normal
governed refresh behavior. It does not change B3 mathematics, FEQ, BAQ, M9,
calibration, model eligibility, ranking or Production promotion state.

## Coherent current chain

For an upcoming fixture, the selected football feature snapshot and intrinsic
challenger prediction share cutoff `T`. Intrinsic inference reads canonical
football evidence and the immutable model artifact only. It does not read market
tables. A William Hill snapshot is eligible for the current comparison only when
its optional provider update, observed, retrieved and persisted timestamps are all
at or before `T`.

The live order is:

1. bounded fixture refresh when due;
2. targeted persisted football-history enrichment;
3. governed free-only market routing and acquisition;
4. append-only, stage-compatible local feature/prediction synchronization;
5. temporal market selection, comparison, FEQ/BAQ and M9 materialization;
6. legitimate prospective capture when the existing stage policy says it is due.

A new prediction is required when newly persisted football evidence is targeted,
when the newest market evidence is later than the previous prediction cutoff, or
when no current forecast attempt exists. A fixture with no compatible route keeps
its latest legitimate state and exact unavailable reason. With no new evidence,
the synchronization phase is idempotent.

## Cost and operation

The read-only PLAN reports fixture, history and each market provider separately,
then prediction synchronization, comparison, decisions and prospective captures.
All local phases report zero provider calls. Live execution remains `FREE_ONLY`,
must preserve provider reserves and has expected monetary cost `£0.00`.

The daily free scheduler remains unchanged. Controlled intraday operation is:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.product_refresh plan --environment production
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.product_refresh live --environment production
```

Today and System are persistence-only read models. Page rendering never acquires
provider evidence. PASS states remain distinct, positive uncalibrated disagreement
remains observational, and only canonical ACTIONABLE state is decision-ready.
