"""Local-only, matched-scope correction of immutable legacy M6 benchmarks.

Legacy outputs are diagnostic comparators only. Selection consumes the
intersection of genuinely defined B0--B3 forecasts across the approved grid.
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .research import (
    BenchmarkModel,
    BenchmarkPrediction,
    GoalHyperparameterCandidate,
    ResearchSample,
    WalkForwardFold,
    _hash,
    benchmark_predictions,
    build_walk_forward_plan,
    canonical_shadow_candidate_grid,
    dataset_fingerprint,
    evaluate_predictions,
    fit_goal_parameters,
)
from .research_snapshot import load_research_snapshot

STRICT_RESEARCH_POLICY_VERSION = "strict-matched-research-v1.0.0"
MODELS = tuple(model for model in BenchmarkModel if "CALIBRATED" not in model.value)


def scope_exclusions(
    training: Sequence[ResearchSample], evaluation: Sequence[ResearchSample]
) -> list[dict[str, Any]]:
    eligible = tuple(sample for sample in training if sample.eligible)
    teams = {team for sample in eligible for team in (sample.home_team_id, sample.away_team_id)}
    competitions = {sample.competition_id for sample in eligible}
    result = []
    for sample in evaluation:
        home = sample.home_team_id not in teams
        away = sample.away_team_id not in teams
        if sample.competition_id not in competitions or home or away:
            result.append(
                {
                    "fixture_id": str(sample.fixture_id),
                    "competition_id": str(sample.competition_id),
                    "competition": sample.competition_name,
                    "home_team_id": str(sample.home_team_id),
                    "away_team_id": str(sample.away_team_id),
                    "unseen": "BOTH"
                    if home and away
                    else "HOME"
                    if home
                    else "AWAY"
                    if away
                    else None,
                    "competition_unseen": sample.competition_id not in competitions,
                    "legacy_zero_fallback": sample.competition_id in competitions
                    and (home or away),
                    "affected_models": ["B2_INDEPENDENT_POISSON", "B3_DIXON_COLES"],
                }
            )
    return result


def matched_ids(
    prediction_sets: Sequence[Sequence[BenchmarkPrediction]],
) -> frozenset[object]:
    """One set per fold, shared by every candidate AND every model family."""
    sets = [
        {prediction.fixture_id for prediction in predictions if prediction.model is model}
        for predictions in prediction_sets
        for model in MODELS
    ]
    return frozenset(set.intersection(*sets)) if sets else frozenset()


def _candidate_run(
    arguments: tuple[GoalHyperparameterCandidate, tuple[WalkForwardFold, ...]],
) -> tuple[GoalHyperparameterCandidate, list[dict[str, Any]]]:
    candidate, folds = arguments
    result = []
    for fold in folds:
        parameters = fit_goal_parameters(fold.training_samples, candidate)
        # Explicit legacy replay is solely a historical comparator, never a
        # certificate or an input to corrected selection.
        legacy = benchmark_predictions(
            fold.training_samples,
            fold.validation_samples,
            candidate,
            strict_team_scope=False,
            fitted_parameters=parameters,
        )
        strict = benchmark_predictions(
            fold.training_samples,
            fold.validation_samples,
            candidate,
            strict_team_scope=True,
            fitted_parameters=parameters,
        )
        result.append({"fold_id": fold.fold_id, "legacy": legacy, "strict": strict})
    return candidate, result


def _metrics(predictions: Sequence[BenchmarkPrediction]) -> dict[str, Any]:
    return asdict(evaluate_predictions(predictions, minimum_samples=1))


def _summary(
    folds: Sequence[dict[str, Any]],
    mode: str,
    shared: Sequence[frozenset[object]] | None,
) -> dict[str, Any]:
    output = {}
    for model in MODELS:
        pooled = []
        fold_losses = []
        denominators = []
        for index, fold in enumerate(folds):
            rows = tuple(
                value
                for value in fold[mode]
                if value.model is model and (shared is None or value.fixture_id in shared[index])
            )
            pooled.extend(rows)
            denominators.append(len(rows))
            fold_losses.append(_metrics(rows)["one_x_two_log_loss"] if rows else None)
        output[model.value] = {
            "pooled": _metrics(pooled),
            "fold_denominators": denominators,
            "fold_log_losses": fold_losses,
            "mean_fold_log_loss": (
                math.fsum(fold_losses) / len(fold_losses)
                if fold_losses and all(value is not None for value in fold_losses)
                else None
            ),
        }
    return output


def _rank(candidates: Sequence[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    rows = []
    for candidate in candidates:
        for model in MODELS:
            metrics = candidate[mode][model.value]
            if metrics["mean_fold_log_loss"] is None:
                continue
            rows.append(
                {
                    "model": model.value,
                    "candidate": candidate["candidate"],
                    "mean_fold_log_loss": metrics["mean_fold_log_loss"],
                    "sample_count": metrics["pooled"]["sample_count"],
                }
            )
    return sorted(
        rows,
        key=lambda row: (
            round(row["mean_fold_log_loss"], 12),
            tuple(MODELS).index(BenchmarkModel(row["model"])),
            row["candidate"]["half_life_days"],
            row["candidate"]["l2_penalty"],
        ),
    )


def finalize_selection_report(payload: dict[str, Any]) -> dict[str, Any]:
    """Separate the historical within-B3 choice from cross-family ranking.

    This pure finalizer can also normalize independently computed diagnostics
    without repeating any model fitting or touching immutable source reports.
    """
    result = {key: value for key, value in payload.items() if key != "report_id"}
    frozen = {"half_life_days": 30.0, "l2_penalty": 1.0}
    unchanged = result["strict_b3_ranking"][0]["candidate"] == frozen
    result["b3_hyperparameter_selection_unchanged"] = unchanged
    result["selection_verdict"] = (
        "LEGACY_SELECTION_STILL_VALID" if unchanged else "LEGACY_SELECTION_INVALIDATED"
    )
    result["selection_verdict_scope"] = "LEGACY_WITHIN_B3_HYPERPARAMETER_SELECTION"
    result["b3_wins_strict_family_comparison"] = result["selected_model"] == "B3_DIXON_COLES"
    result["family_selected_candidate"] = (
        None
        if result["selected_model"] in {"B0_COMPETITION_PRIOR", "B1_ELO"}
        else result["strict_ranking"][0]["candidate"]
    )
    result["selected_candidate"] = result["strict_b3_ranking"][0]["candidate"]
    result["selected_candidate_scope"] = "B3_DIXON_COLES"
    holdout_candidates = (frozen, result["selected_candidate"])
    result["holdout"] = {
        key: value
        for key, value in result["holdout"].items()
        if value["candidate"] in holdout_candidates
    }
    return {"report_id": _hash(result), **result}


def build_strict_report(
    samples: tuple[ResearchSample, ...],
    *,
    workers: int = 1,
) -> dict[str, Any]:
    if not 1 <= workers <= 3:
        raise ValueError("local research workers must be between one and three")
    plan = build_walk_forward_plan(samples)
    if not plan.development.folds or not plan.final_holdout.samples:
        raise ValueError("strict research requires development folds and an isolated holdout")
    tasks = [(candidate, plan.development.folds) for candidate in canonical_shadow_candidate_grid()]
    if workers == 1:
        runs = list(map(_candidate_run, tasks))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            runs = list(pool.map(_candidate_run, tasks))
    shared = [
        matched_ids([folds[index]["strict"] for _, folds in runs])
        for index in range(len(plan.development.folds))
    ]
    if any(not ids for ids in shared):
        raise ValueError("an empty strict matched fold cannot be silently dropped")
    candidates = [
        {
            "candidate": asdict(candidate),
            "legacy": _summary(folds, "legacy", None),
            "strict_matched": _summary(folds, "strict", shared),
        }
        for candidate, folds in runs
    ]
    original_ranking = _rank(candidates, "legacy")
    strict_ranking = _rank(candidates, "strict_matched")
    b3_ranking = [row for row in strict_ranking if row["model"] == "B3_DIXON_COLES"]
    selected = strict_ranking[0]
    frozen = {"half_life_days": 30.0, "l2_penalty": 1.0}
    exclusions = [
        {"fold_id": fold.fold_id, **row}
        for fold in plan.development.folds
        for row in scope_exclusions(fold.training_samples, fold.validation_samples)
    ]
    # The holdout cannot influence the selection above. Evaluate only the
    # frozen historical comparator and the selected corrected configuration.
    holdout = {}
    for specification in {tuple(frozen.values()), tuple(b3_ranking[0]["candidate"].values())}:
        candidate = GoalHyperparameterCandidate(*specification)
        parameters = fit_goal_parameters(plan.development.samples, candidate)
        legacy = benchmark_predictions(
            plan.development.samples,
            plan.final_holdout.samples,
            candidate,
            fitted_parameters=parameters,
            strict_team_scope=False,
        )
        strict = benchmark_predictions(
            plan.development.samples,
            plan.final_holdout.samples,
            candidate,
            fitted_parameters=parameters,
            strict_team_scope=True,
        )
        ids = matched_ids([strict])
        holdout[f"{candidate.half_life_days:g}/{candidate.l2_penalty:g}"] = {
            "candidate": asdict(candidate),
            "original_denominator": len(plan.final_holdout.samples),
            "strict_denominator": len(ids),
            "legacy": {
                model.value: _metrics([x for x in legacy if x.model is model]) for model in MODELS
            },
            "strict_matched": {
                model.value: _metrics(
                    [x for x in strict if x.model is model and x.fixture_id in ids]
                )
                for model in MODELS
            },
        }
    payload = {
        "evaluation_schema_version": STRICT_RESEARCH_POLICY_VERSION,
        "dataset_fingerprint": dataset_fingerprint(samples),
        "dataset_sample_count": len(samples),
        "eligible_sample_count": sum(s.eligible for s in samples),
        "folds": [fold.serializable() for fold in plan.development.folds],
        "strict_fold_fixture_ids": [sorted(map(str, ids)) for ids in shared],
        "strict_development_denominator": sum(map(len, shared)),
        "development_scope_exclusions": exclusions,
        "holdout_scope_exclusions": scope_exclusions(
            plan.development.samples, plan.final_holdout.samples
        ),
        "candidates": candidates,
        "original_ranking": original_ranking,
        "strict_ranking": strict_ranking,
        "strict_b3_ranking": b3_ranking,
        "selected_model": selected["model"],
        "selected_candidate": selected["candidate"],
        "holdout": holdout,
        "holdout_used_for_selection": False,
        "provider_calls": 0,
        "database_calls": 0,
        "production_writes": 0,
        "monetary_cost_gbp": 0,
    }
    return finalize_selection_report(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--output-directory", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    snapshot = load_research_snapshot(args.snapshot)
    report = build_strict_report(snapshot.samples, workers=args.workers)
    args.output_directory.mkdir(parents=True, exist_ok=True)
    path = args.output_directory / f"{report['report_id']}.json"
    encoded = json.dumps(report, sort_keys=True, indent=2) + "\n"
    if path.exists():
        if path.read_text() != encoded:
            raise ValueError("immutable strict report content conflict")
    else:
        with path.open("x") as handle:
            handle.write(encoded)
    print(
        json.dumps(
            {
                "report_path": str(path),
                "report_id": report["report_id"],
                "selection_verdict": report["selection_verdict"],
                "selected_model": report["selected_model"],
                "selected_candidate": report["selected_candidate"],
                "strict_development_denominator": report["strict_development_denominator"],
            }
        )
    )


if __name__ == "__main__":
    main()
