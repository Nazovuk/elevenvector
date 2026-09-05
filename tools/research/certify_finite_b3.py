#!/usr/bin/env python3
"""Certify one finite-scope local B3 candidate; this command has no DB operation."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path
from uuid import UUID

from elevenvector_quantitative.finite_artifact import (
    certification_report_contract,
    create_certified_artifact,
    fit_until_objective_certificate,
    numerical_audit,
)
from elevenvector_quantitative.finite_support import finite_support_scope
from elevenvector_quantitative.research import (
    FittedGoalParameters,
    GoalHyperparameterCandidate,
    _fit_goal_parameters_from_samples,
    _hash,
    dataset_fingerprint,
)
from elevenvector_quantitative.research_snapshot import load_research_snapshot


def write(path, value):
    with path.open("x") as handle:
        json.dump(value, handle, sort_keys=True, indent=2, allow_nan=False)
        handle.write("\n")


def read_parameters(artifact):
    p = artifact["fitted_parameters"]
    return FittedGoalParameters(
        *(
            {UUID(k): v for k, v in p[name].items()}
            for name in (
                "competition_intercepts",
                "home_advantages",
                "attack",
                "defence",
            )
        ),
        p["rho"],
        artifact["hyperparameters"]["half_life_days"],
        artifact["hyperparameters"]["l2_penalty"],
        datetime.fromisoformat(artifact["training_cutoff"]),
        artifact["fitting_configuration"]["iterations"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--m6-report", type=Path, required=True)
    parser.add_argument("--selection-report", type=Path, required=True)
    parser.add_argument("--provisional-checkpoint", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    args = parser.parse_args()
    snapshot = load_research_snapshot(args.snapshot)
    canonical = json.loads(args.m6_report.read_text())
    selection = json.loads(args.selection_report.read_text())
    if selection["selection_result"] != "B3_SELECTION_PRESERVED":
        parser.error("STOP: governed B3 reselection is required")
    if (
        dataset_fingerprint(snapshot.samples) != selection["dataset_fingerprint"]
        or dataset_fingerprint(snapshot.samples) != canonical["dataset_fingerprint"]
    ):
        parser.error("snapshot/research authority mismatch")
    if selection["report_id"] != _hash(
        {k: v for k, v in selection.items() if k != "report_id"}
    ):
        parser.error("finite selection report content hash mismatch")
    canonical = certification_report_contract(snapshot, canonical)
    scope = finite_support_scope(
        snapshot.samples,
        available_by=max(s.target_observed_at for s in snapshot.samples),
    )
    args.output_directory.mkdir(parents=True, exist_ok=True)
    parameters, trace = fit_until_objective_certificate(scope.samples)
    write(args.output_directory / "objective-trace.json", trace)
    print(
        json.dumps(
            {
                "objective_iterations": parameters.iterations,
                "mean_gap": trace[-1]["mean_duality_gap"],
            }
        ),
        flush=True,
    )
    repeated_scope = finite_support_scope(
        tuple(reversed(snapshot.samples)), available_by=parameters.training_cutoff
    )
    repeated = _fit_goal_parameters_from_samples(
        repeated_scope.samples,
        GoalHyperparameterCandidate(30, 1),
        iterations=parameters.iterations,
        training_cutoff=parameters.training_cutoff,
    )
    comparator = read_parameters(
        json.loads(args.provisional_checkpoint.read_text())["artifact"]
    )
    audit = numerical_audit(scope.samples, parameters, comparator=comparator)
    write(args.output_directory / "numerical-audit.json", audit)
    root = Path(__file__).resolve().parents[2]
    source_files = [
        *sorted((root / "python/src/elevenvector_quantitative").glob("*.py")),
        Path(__file__).resolve(),
    ]
    source_hashes = {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in source_files
    }
    code_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()
    artifact, certificate = create_certified_artifact(
        snapshot.samples,
        parameters,
        repeated,
        canonical,
        selection,
        audit,
        code_commit=code_commit,
        implementation_fingerprint=_hash(source_hashes),
    )
    payload = {
        "id": str(artifact.id),
        "artifact_hash": artifact.artifact_hash,
        **artifact.identity_content(),
    }
    write(args.output_directory / "artifact.json", payload)
    write(
        args.output_directory / "certificate.json",
        {
            "local_status": "CERTIFIED_FOR_SHADOW_PERSISTENCE",
            "artifact_hash": artifact.artifact_hash,
            "certificate": certificate,
            "source_files": source_hashes,
            "source_base_commit": code_commit,
            "fit_data_fingerprint": dataset_fingerprint(scope.samples),
            "fit_rows": len(scope.samples),
            "excluded_rows": len(scope.excluded),
            "excluded_fixture_ids": [str(s.fixture_id) for s in scope.excluded],
            "scope_audit": scope.competitions,
            "deterministic_fit_repeat": parameters == repeated,
            "database_calls": 0,
            "provider_calls": 0,
            "production_writes": 0,
        },
    )
    write(
        args.output_directory / "m13_28-resume-manifest.json",
        {
            "local_status": "CERTIFIED_FOR_SHADOW_PERSISTENCE",
            "artifact_hash": artifact.artifact_hash,
            "artifact_rows": 1,
            "current_fixture_compact_export_still_required": True,
            "fixture_export_performed": False,
            "local_feature_rebuild_required": True,
            "shadow_prediction_materialization_required": True,
            "write_plan": {
                "artifact_rows_maximum": 1,
                "feature_rows_maximum": "ONE_PER_ADMITTED_FIXTURE_STAGE_IN_REVIEWED_COMPACT_EXPORT",
                "prediction_rows_maximum": "ONE_PER_ADMITTED_FIXTURE_STAGE_FOR_THIS_ARTIFACT",
                "numeric_fixture_stage_bound": None,
                "required_before_execution": "REVIEW_EXACT_CURRENT_FIXTURE_STAGE_IDS_AND_NUMERIC_CAP",
                "atomic_and_idempotent": True,
                "production_promotion_allowed": False,
            },
            "production_writes_performed": False,
        },
    )
    print(
        json.dumps(
            {
                "artifact_hash": artifact.artifact_hash,
                "certificate": certificate,
                "combinations": audit["ordered_combinations"],
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
