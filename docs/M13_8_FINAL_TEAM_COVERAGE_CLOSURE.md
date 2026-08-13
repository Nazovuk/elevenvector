# M13.8 Final Team Coverage Closure

## Decision

M13.8 may acquire only the minimum free, result-only history needed to close
the six known current-team gaps. It then refits the already selected B3
Dixon–Coles specification (30-day half-life, L2 1.0) on the expanded
leakage-safe rows. It does not reopen selection, tune thresholds, calibrate,
promote, or introduce an unseen-team fallback.

The replacement is a new immutable
`SHADOW_ELIGIBLE / CHALLENGER / INSUFFICIENT_EVIDENCE_FOR_PRODUCTION`
artifact. The M13.7 artifact, its predictions, and the pooled baseline remain
append-only. Production remains `NO_CHAMPION`.

## Governed acquisition

`coverage_closure` first resolves exact Highlightly league identities and then
uses bounded result-only match queries. Calls pass through the existing M2
adapter, cache, request ledger, usage ledger, quota reserve, and M3 result
ingestion. The selector works backwards from each target's first admissible
appearance and persists only rows that can materially advance legitimate team
scope. Context competitions remain non-active product scope.

No result observation timestamp is backdated. M13.3 availability and the M4
`model_available_at <= prediction_cutoff` rule remain unchanged. A target that
cannot meet the existing effective-history requirement remains unsupported.

Dry-run cost gate:

```sh
PYTHONPATH=python/src .venv/bin/python -m \
  elevenvector_quantitative.coverage_closure --environment production
```

Governed live closure:

```sh
PYTHONPATH=python/src .venv/bin/python -m \
  elevenvector_quantitative.coverage_closure --environment production --live
```

## Frozen research bridge

The expanded activation independently reproduces the canonical 120-row M6
report using immutable feature snapshots that existed before the M13.7
artifact. This preserves the original development/holdout split and selected
30-day/L2 1.0 configuration after newer append-only snapshots exist. The
frozen candidate is then fit, without search, on every currently eligible
completed row.

Dry run:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.registry \
  --database-url "$ELEVENVECTOR_DATABASE_URL" --expand-team-shadow --dry-run
```

Live immutable activation:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.registry \
  --database-url "$ELEVENVECTOR_DATABASE_URL" --expand-team-shadow
```

## Prospective and downstream policy

At a genuinely due pre-kickoff stage, already-covered fixtures receive a
same-cutoff pooled/previous-B3/expanded-B3 cohort. Newly covered fixtures
receive a same-cutoff pooled/expanded-B3 cohort because the old B3 is strictly
incompatible. No prior observation is rewritten or relabelled.

M8 comparisons reuse persisted William Hill evidence only. M9 remains in
Shadow mode with unchanged thresholds. Outcome joining evaluates only real
final results observed by execution time. Provider, network, AI, calibration,
Production decisions, champion assignment, and automatic betting are absent
from model activation and page rendering.
