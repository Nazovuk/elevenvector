from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import pytest

from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_SCHEMA_VERSION,
    DataClass,
)
from elevenvector_quantitative.goal_model import GoalModelInput
from elevenvector_quantitative.research import (
    ActualOutcome,
    ResearchSample,
    ResearchStatus,
    main,
)
from elevenvector_quantitative.research_snapshot import (
    build_research_snapshot,
    load_research_snapshot,
    merge_research_snapshots,
    write_research_snapshot,
)

NAMESPACE = UUID("7f4b0f77-48d9-4c90-9c3a-77f9b3c3b9e6")


def make_sample(index: int) -> ResearchSample:
    kickoff = datetime(2025, 1, 1, tzinfo=UTC) + timedelta(days=index)
    home_goals = index % 3
    away_goals = (index + 1) % 2
    outcome = (
        ActualOutcome.HOME
        if home_goals > away_goals
        else ActualOutcome.AWAY
        if home_goals < away_goals
        else ActualOutcome.DRAW
    )
    return ResearchSample(
        fixture_id=uuid5(NAMESPACE, f"fixture-{index}"),
        competition_id=uuid5(NAMESPACE, "competition"),
        competition_season_id=uuid5(NAMESPACE, "season"),
        competition_name="Snapshot League",
        season_label="2025",
        home_team_id=uuid5(NAMESPACE, f"home-{index}"),
        away_team_id=uuid5(NAMESPACE, f"away-{index}"),
        kickoff=kickoff,
        prediction_cutoff=kickoff - timedelta(minutes=1),
        feature_snapshot_hash=f"feature-{index}",
        m5_input=GoalModelInput(
            competition_scoring_intercept=math.log(1.2),
            home_advantage_log=0.1,
            home_attack_log_strength=0.0,
            home_defence_log_strength=0.0,
            away_attack_log_strength=0.0,
            away_defence_log_strength=0.0,
            data_class=DataClass.MODEL_BASIC,
        ),
        home_elo=1500.0,
        away_elo=1500.0,
        actual_home_goals=home_goals,
        actual_away_goals=away_goals,
        actual_outcome=outcome,
        actual_btts=home_goals > 0 and away_goals > 0,
        actual_over_2_5=home_goals + away_goals >= 3,
        data_class=DataClass.MODEL_BASIC,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        data_contract_version=DATA_CONTRACT_VERSION,
        target_observed_at=kickoff + timedelta(hours=2),
        status=ResearchStatus.OK,
        reason="eligible",
    )


def test_snapshot_round_trip_is_immutable_and_fingerprint_verified(tmp_path) -> None:
    snapshot = build_research_snapshot((make_sample(1), make_sample(0)))
    path = write_research_snapshot(snapshot, tmp_path / "snapshots")
    loaded = load_research_snapshot(path)

    assert loaded == snapshot
    assert path.name == "snapshot.json"
    assert snapshot.fingerprint in str(path)
    assert write_research_snapshot(snapshot, tmp_path / "snapshots") == path

    path.write_text(
        path.read_text(encoding="utf-8").replace("eligible", "tampered"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        load_research_snapshot(path)


def test_snapshot_merge_rejects_changed_existing_fixture() -> None:
    base = build_research_snapshot((make_sample(0),))
    additions = (make_sample(1),)
    merged = merge_research_snapshots(base, additions)
    assert len(merged.samples) == 2
    assert merged.fingerprint != base.fingerprint

    changed = make_sample(0)
    changed = replace(changed, actual_home_goals=9)
    with pytest.raises(ValueError, match="immutable snapshot conflict"):
        merge_research_snapshots(base, (changed,))


def test_snapshot_cli_runs_without_database(tmp_path, capsys) -> None:
    snapshot = build_research_snapshot((make_sample(0),))
    path = write_research_snapshot(snapshot, tmp_path / "snapshots")

    assert main(["--snapshot", str(path), "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert snapshot.fingerprint in output
    assert '"provider_calls": 0' in output


def test_hosted_research_requires_explicit_bounded_export(capsys) -> None:
    with pytest.raises(SystemExit):
        main(["--database-url", "postgresql://neon.example/elevenvector"])

    assert "hosted database reads require" in capsys.readouterr().err
