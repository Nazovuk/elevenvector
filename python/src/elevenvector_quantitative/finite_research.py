"""Local matched evaluation with fold-local finite competition support."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

from .finite_support import FINITE_SUPPORT_POLICY_VERSION, finite_support_scope
from .research import (
    BenchmarkModel,
    GoalHyperparameterCandidate,
    _hash,
    benchmark_predictions,
    build_walk_forward_plan,
    canonical_shadow_candidate_grid,
    dataset_fingerprint,
    fit_goal_parameters,
)
from .research_snapshot import load_research_snapshot
from .strict_research import MODELS, _metrics, _rank, _summary, matched_ids, scope_exclusions

FINITE_RESEARCH_POLICY_VERSION = "strict-matched-research-v2.0.0"


def _run_candidate(arguments):
    candidate, folds = arguments
    results = []
    for fold in folds:
        scope = finite_support_scope(
            fold.training_samples,
            available_by=max(s.target_observed_at for s in fold.training_samples),
            half_life_days=candidate.half_life_days,
            l2_penalty=candidate.l2_penalty,
        )
        if not scope.samples:
            raise ValueError("development fold has no finite-supported training scope")
        parameters = fit_goal_parameters(scope.samples, candidate)
        # B0/B1 keep their historical training evidence. Only goal-model fitting
        # changes; the common evaluation mask still intersects every family/grid.
        predictions = benchmark_predictions(
            fold.training_samples,
            fold.validation_samples,
            candidate,
            strict_team_scope=True,
            fitted_parameters=parameters,
        )
        results.append({"fold_id": fold.fold_id, "strict": predictions})
    return candidate, results


def build_finite_report(samples, *, workers=1):
    if not 1 <= workers <= 3:
        raise ValueError("workers must be within [1, 3]")
    plan = build_walk_forward_plan(samples)
    if not plan.development.folds or not plan.final_holdout.samples:
        raise ValueError("finite research requires development folds and isolated holdout")
    tasks = [(c, plan.development.folds) for c in canonical_shadow_candidate_grid()]
    if workers == 1:
        runs = list(map(_run_candidate, tasks))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            runs = list(pool.map(_run_candidate, tasks))
    shared = [
        matched_ids([folds[i]["strict"] for _, folds in runs])
        for i in range(len(plan.development.folds))
    ]
    if any(not ids for ids in shared):
        raise ValueError("empty matched fold cannot be silently dropped")
    candidates = [
        {"candidate": asdict(c), "finite_matched": _summary(folds, "strict", shared)}
        for c, folds in runs
    ]
    ranking = _rank(candidates, "finite_matched")
    b3 = [r for r in ranking if r["model"] == BenchmarkModel.B3_DIXON_COLES.value]
    selected = b3[0]["candidate"]
    frozen = {"half_life_days": 30.0, "l2_penalty": 1.0}
    preserved = selected == frozen
    fold_audits = []
    for fold in plan.development.folds:
        scope = finite_support_scope(
            fold.training_samples,
            available_by=max(s.target_observed_at for s in fold.training_samples),
        )
        fold_audits.append(
            {
                "fold_id": fold.fold_id,
                "competition_support": scope.competitions,
                "excluded_training_fixture_ids": [str(s.fixture_id) for s in scope.excluded],
                "evaluation_scope_exclusions": scope_exclusions(
                    scope.samples, fold.validation_samples
                ),
            }
        )
    # Holdout is never an input to the selection or to support of training scope.
    cutoff = max(s.target_observed_at for s in plan.development.samples)
    holdout_scope = finite_support_scope(plan.development.samples, available_by=cutoff)
    candidate = GoalHyperparameterCandidate(**frozen)
    parameters = fit_goal_parameters(holdout_scope.samples, candidate)
    predictions = benchmark_predictions(
        plan.development.samples,
        plan.final_holdout.samples,
        candidate,
        strict_team_scope=True,
        fitted_parameters=parameters,
    )
    ids = matched_ids([predictions])
    payload = {
        "evaluation_schema_version": FINITE_RESEARCH_POLICY_VERSION,
        "scope_policy_version": FINITE_SUPPORT_POLICY_VERSION,
        "dataset_fingerprint": dataset_fingerprint(samples),
        "dataset_sample_count": len(samples),
        "eligible_sample_count": sum(s.eligible for s in samples),
        "folds": [f.serializable() for f in plan.development.folds],
        "fold_support_audits": fold_audits,
        "strict_fold_fixture_ids": [sorted(map(str, ids)) for ids in shared],
        "development_denominator": sum(map(len, shared)),
        "candidates": candidates,
        "ranking": ranking,
        "b3_ranking": b3,
        "selected_candidate": selected,
        "selection_result": "B3_SELECTION_PRESERVED" if preserved else "B3_SELECTION_CHANGED",
        "holdout": {
            "candidate": frozen,
            "original_denominator": len(plan.final_holdout.samples),
            "finite_support_denominator": len(ids),
            "fixture_ids": sorted(map(str, ids)),
            "scope_exclusions": scope_exclusions(holdout_scope.samples, plan.final_holdout.samples),
            "training_support_audit": holdout_scope.competitions,
            "metrics": {
                m.value: _metrics([p for p in predictions if p.model is m and p.fixture_id in ids])
                for m in MODELS
            },
        },
        "holdout_used_for_selection": False,
        "database_calls": 0,
        "provider_calls": 0,
        "market_calls": 0,
        "production_writes": 0,
        "external_cost_gbp": 0,
    }
    return {"report_id": _hash(payload), **payload}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    snapshot = load_research_snapshot(args.snapshot)
    report = build_finite_report(snapshot.samples, workers=args.workers)
    args.output_directory.mkdir(parents=True, exist_ok=True)
    path = args.output_directory / f"{report['report_id']}.json"
    with path.open("x") as handle:
        json.dump(report, handle, sort_keys=True, indent=2, allow_nan=False)
        handle.write("\n")
    print(
        json.dumps({"report_path": str(path), "selection": report["selection_result"]}), flush=True
    )


if __name__ == "__main__":
    main()
