#!/usr/bin/env python3
"""Trace the unchanged fitter from one local snapshot; never connect to a database."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from elevenvector_quantitative.convergence import (
    certify_convergence,
    objective_diagnostics,
)
from elevenvector_quantitative.features import DataClass
from elevenvector_quantitative.goal_model import GoalModelVariant
from elevenvector_quantitative.registry import (
    ArtifactStatus,
    fitted_parameters_payload,
    model_artifact_from_m6,
)
from elevenvector_quantitative.research import (
    GoalHyperparameterCandidate,
    _fit_goal_parameters_from_samples,
    dataset_fingerprint,
    predict_goal_model,
    provisional_shadow_fit_samples,
)
from elevenvector_quantitative.research_snapshot import load_research_snapshot


def write_immutable(path: Path, value: object) -> None:
    encoded = json.dumps(value, sort_keys=True, indent=2) + "\n"
    if path.exists():
        if path.read_text() != encoded:
            raise ValueError(f"immutable trace differs: {path}")
    else:
        with path.open("x") as handle:
            handle.write(encoded)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument(
        "--checkpoints", type=int, nargs="+", default=[600, 1200, 2400, 4800]
    )
    args = parser.parse_args()
    checkpoints = tuple(args.checkpoints)
    if (
        not checkpoints
        or list(checkpoints) != sorted(set(checkpoints))
        or checkpoints[0] < 2
        or checkpoints[-1] > 4800
    ):
        parser.error("checkpoints must be distinct, increasing, and within [2, 4800]")
    snapshot = load_research_snapshot(args.snapshot)
    samples = provisional_shadow_fit_samples(snapshot.samples)
    authority = json.loads(args.report.read_text())
    if (
        dataset_fingerprint(snapshot.samples) != authority["dataset_fingerprint"]
        or len(snapshot.samples) != authority["dataset_sample_count"]
        or len(samples) != authority["eligible_sample_count"]
    ):
        parser.error("local snapshot does not match the supplied research authority")
    candidate = GoalHyperparameterCandidate(**authority["selected_candidate"])
    by_competition = defaultdict(list)
    for sample in samples:
        by_competition[sample.competition_id].append(sample)
    probes = sorted(
        {
            sample.fixture_id: sample
            for rows in by_competition.values()
            for sample in (rows[0], rows[len(rows) // 2], rows[-1])
        }.values(),
        key=lambda sample: (str(sample.competition_id), str(sample.fixture_id)),
    )
    rows: list[dict[str, Any]] = []
    previous: dict[str, dict[str, float]] | None = None
    last_objective = None
    last_parameters = None
    args.output_directory.mkdir(parents=True, exist_ok=True)

    def infer(parameters):
        output = {}
        for sample in probes:
            result = predict_goal_model(
                sample, parameters, GoalModelVariant.DIXON_COLES, strict_team_scope=True
            )
            if result is None:
                raise ValueError("strict probe inference is undefined")
            output[str(sample.fixture_id)] = {
                "lambda_home": result.lambda_home,
                "lambda_away": result.lambda_away,
                "home": result.one_x_two.home,
                "draw": result.one_x_two.draw,
                "away": result.one_x_two.away,
                "btts": result.btts.yes,
                "over_2_5": result.over_under_2_5.yes,
            }
        return output

    def callback(parameters):
        nonlocal previous, last_objective, last_parameters
        diagnostics = objective_diagnostics(samples, parameters)
        payload = fitted_parameters_payload(parameters)
        flat = [
            value
            for field in (
                "competition_intercepts",
                "home_advantages",
                "attack",
                "defence",
            )
            for _, value in sorted(payload[field].items())
        ]
        if parameters.iterations not in checkpoints:
            last_objective, last_parameters = diagnostics["objective"], flat
            return
        artifact = model_artifact_from_m6(
            authority,
            parameters,
            model_variant=GoalModelVariant.DIXON_COLES,
            data_class=DataClass.MODEL_BASIC,
            requested_status=ArtifactStatus.RESEARCH_ONLY,
        )
        predictions = infer(parameters)
        entry = {
            **diagnostics,
            "rho": parameters.rho,
            "attack_range": [
                min(parameters.attack.values()),
                max(parameters.attack.values()),
            ],
            "defence_range": [
                min(parameters.defence.values()),
                max(parameters.defence.values()),
            ],
            "competition_intercept_range": [
                min(parameters.competition_intercepts.values()),
                max(parameters.competition_intercepts.values()),
            ],
            "home_advantage_range": [
                min(parameters.home_advantages.values()),
                max(parameters.home_advantages.values()),
            ],
            "checkpoint_artifact_fingerprint": artifact.artifact_hash,
            "checkpoint_artifact_status": "RESEARCH_ONLY_UNCERTIFIED",
            "objective_delta_last_iteration": diagnostics["objective"] - last_objective,
            "max_parameter_delta_last_iteration": max(
                abs(a - b) for a, b in zip(flat, last_parameters, strict=True)
            ),
            "objective_delta_previous_checkpoint": diagnostics["objective"]
            - rows[-1]["objective"]
            if rows
            else None,
            "probe_count": len(probes),
            "prediction_deltas": {
                key: max(
                    abs(predictions[i][key] - previous[i][key]) for i in predictions
                )
                for key in next(iter(predictions.values()))
            }
            if previous
            else None,
            "deterministic_inference": predictions == infer(parameters),
            "probes": predictions,
        }
        rows.append(entry)
        previous = predictions
        # Checkpoint minus one is needed even when checkpoints are adjacent.
        last_objective, last_parameters = diagnostics["objective"], flat
        write_immutable(
            args.output_directory / f"checkpoint-{parameters.iterations}.json",
            {
                "artifact": {
                    "id": str(artifact.id),
                    "artifact_hash": artifact.artifact_hash,
                    **artifact.identity_content(),
                },
                "diagnostics": entry,
            },
        )
        print(
            json.dumps({key: value for key, value in entry.items() if key != "probes"}),
            flush=True,
        )

    parameters = _fit_goal_parameters_from_samples(
        samples,
        candidate,
        iterations=checkpoints[-1],
        training_cutoff=max(sample.target_observed_at for sample in samples),
        checkpoint_iterations=frozenset(checkpoints)
        | frozenset(i - 1 for i in checkpoints),
        checkpoint_callback=callback,
    )
    write_immutable(
        args.output_directory / "convergence-trace.json",
        {
            "snapshot_fingerprint": snapshot.fingerprint,
            "checkpoints": rows,
            "policy_assessment": certify_convergence(
                rows[-1], deterministic_repeat=False, numerical_audit_passed=False
            ),
            "fitted_teams": len(parameters.attack),
            "fitted_competitions": len(parameters.competition_intercepts),
            "fit_sample_count": len(samples),
            "final_artifact_created": False,
            "database_calls": 0,
            "provider_calls": 0,
        },
    )


if __name__ == "__main__":
    main()
