from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_CONFIGURATION_VERSION,
    DataClass,
    FeatureSnapshot,
    PredictionStage,
    validate_feature_allowlist,
)
from elevenvector_quantitative.goal_model import GoalModelInput
from elevenvector_quantitative.player import (
    M10_FEATURE_SCHEMA_VERSION,
    AblationState,
    AvailabilityEvidence,
    AvailabilityState,
    EvidenceState,
    ExpectedXiPlayer,
    HistoricalParticipation,
    PlayerModelError,
    QualityState,
    RoleGroup,
    SourceStage,
    XiConfirmationState,
    apply_xi_adjustment,
    assess_m10_ablation,
    build_expected_xi_snapshot,
    build_m10_feature_snapshot,
    estimate_player_impact,
    estimate_start_and_minutes,
    infer_with_xi_adjustment,
)
from elevenvector_quantitative.research import m10_ablation_readiness

NOW = datetime(2026, 8, 12, 12, tzinfo=UTC)


def xi_player(
    index: int,
    *,
    start: float | None = 0.8,
    baseline: float | None = 0.7,
    attack: float | None = 0.1,
    defence: float | None = 0.05,
    gk: float | None = None,
    source: SourceStage = SourceStage.PROJECTED,
) -> ExpectedXiPlayer:
    return ExpectedXiPlayer(
        UUID(int=index + 1),
        RoleGroup.GK if index == 0 else RoleGroup.CM,
        AvailabilityState.AVAILABLE,
        1.0,
        start,
        start,
        0.1 if start != 1 else 0.0,
        None if start is None else 75 * start,
        baseline,
        None if baseline is None else 70 * baseline,
        attack,
        defence,
        gk,
        8,
        QualityState.MODERATE,
        source,
    )


def xi(
    *,
    fixture_id: UUID | None = None,
    team_id: UUID | None = None,
    attack: float = 0.1,
    defence: float = 0.05,
    confirmed: bool = False,
):
    fixture_id = fixture_id or uuid4()
    team_id = team_id or uuid4()
    players = tuple(
        xi_player(
            index,
            start=1.0 if confirmed and index < 11 else (0.0 if confirmed else 0.8),
            source=SourceStage.CONFIRMED if confirmed else SourceStage.PROJECTED,
            attack=attack,
            defence=defence,
            gk=0.08 if index == 0 else None,
        )
        for index in range(14)
    )
    return build_expected_xi_snapshot(
        fixture_id=fixture_id,
        team_id=team_id,
        prediction_timestamp=NOW,
        prediction_stage=(PredictionStage.CONFIRMED_XI if confirmed else PredictionStage.PRE_XI),
        confirmation_state=(
            XiConfirmationState.CONFIRMED if confirmed else XiConfirmationState.PROJECTED
        ),
        players=players,
        evidence_observed_at=NOW - timedelta(minutes=2),
        provenance={"provider_calls": 0},
    )


def test_player_impact_is_strongly_shrunk_and_deterministic() -> None:
    arguments = dict(
        player_id=uuid4(),
        team_id=uuid4(),
        as_of=NOW,
        role_group=RoleGroup.ST,
        attack_signal=1.0,
        defence_signal=-0.2,
        goalkeeper_signal=None,
        sample_count=2,
        effective_minutes=180,
        effective_sample_size=1.8,
    )
    first = estimate_player_impact(**arguments)
    second = estimate_player_impact(**arguments)
    assert first.id == second.id
    assert first.content_hash == second.content_hash
    assert first.attack_impact == pytest.approx(180 / 1980)
    assert first.quality_state is QualityState.LOW


def test_missing_impact_and_unknown_availability_remain_missing() -> None:
    impact = estimate_player_impact(
        player_id=uuid4(),
        team_id=uuid4(),
        as_of=NOW,
        role_group=RoleGroup.UNKNOWN,
        attack_signal=None,
        defence_signal=None,
        goalkeeper_signal=None,
        sample_count=0,
        effective_minutes=0,
        effective_sample_size=0,
    )
    assert impact.attack_impact is None
    assert impact.quality_state is QualityState.UNAVAILABLE
    unknown = AvailabilityEvidence(
        AvailabilityState.UNKNOWN,
        None,
        EvidenceState.MISSING_NOT_YET_AVAILABLE,
        NOW,
    )
    result = estimate_start_and_minutes(
        (), cutoff=NOW, availability=unknown, team_role_start_prior=0.2
    )
    assert result.probability_start is None
    assert result.expected_minutes is None
    with pytest.raises(PlayerModelError, match="cannot invent"):
        AvailabilityEvidence(AvailabilityState.UNKNOWN, 0.5, EvidenceState.ESTIMATED, NOW)


def test_start_probability_is_cutoff_safe_and_availability_composed_once() -> None:
    availability = AvailabilityEvidence(
        AvailabilityState.QUESTIONABLE, 0.6, EvidenceState.OBSERVED, NOW - timedelta(hours=1)
    )
    history = (
        HistoricalParticipation(NOW - timedelta(days=2), True, 80, 1.0),
        HistoricalParticipation(NOW - timedelta(days=9), False, 20, 0.5),
    )
    result = estimate_start_and_minutes(
        history,
        cutoff=NOW,
        availability=availability,
        team_role_start_prior=0.5,
    )
    assert result.probability_start == pytest.approx(0.6 * ((1 + 4 * 0.5) / (1.5 + 4)))
    assert 0 <= result.expected_minutes <= 120
    with pytest.raises(PlayerModelError, match="leak"):
        estimate_start_and_minutes(
            history + (HistoricalParticipation(NOW + timedelta(minutes=1), True, 90),),
            cutoff=NOW,
            availability=availability,
            team_role_start_prior=0.5,
        )


def test_confirmed_xi_locks_starters_but_not_ninety_minutes() -> None:
    confirmed = AvailabilityEvidence(
        AvailabilityState.AVAILABLE,
        1.0,
        EvidenceState.OBSERVED,
        NOW,
        fixture_confirmed=True,
    )
    result = estimate_start_and_minutes(
        (HistoricalParticipation(NOW - timedelta(days=1), True, 63),),
        cutoff=NOW,
        availability=confirmed,
        team_role_start_prior=0.5,
        confirmed_starter=True,
    )
    assert result.probability_start == 1
    assert result.expected_minutes == 63


def test_expected_xi_is_separate_from_baseline_and_rejects_invalid_confirmed_xi() -> None:
    fixture_id = uuid4()
    snapshot = xi(fixture_id=fixture_id)
    assert snapshot.delta_xi_attack is not None
    assert snapshot.expected_starter_changes is not None
    assert 0 <= snapshot.lineup_entropy <= 1
    assert 600 <= sum(player.expected_minutes or 0 for player in snapshot.players) <= 1_200
    with pytest.raises(PlayerModelError, match="exactly eleven"):
        build_expected_xi_snapshot(
            fixture_id=fixture_id,
            team_id=uuid4(),
            prediction_timestamp=NOW,
            prediction_stage=PredictionStage.CONFIRMED_XI,
            confirmation_state=XiConfirmationState.CONFIRMED,
            players=tuple(xi_player(index, start=1.0) for index in range(10)),
            evidence_observed_at=NOW,
        )
    duplicate = (xi_player(0), xi_player(0))
    with pytest.raises(PlayerModelError, match="duplicate"):
        build_expected_xi_snapshot(
            fixture_id=fixture_id,
            team_id=uuid4(),
            prediction_timestamp=NOW,
            prediction_stage=PredictionStage.PRE_XI,
            confirmation_state=XiConfirmationState.PROJECTED,
            players=duplicate,
            evidence_observed_at=NOW,
        )


def test_delta_xi_prevents_regular_absent_returning_double_count() -> None:
    fixture_id = uuid4()
    team_id = uuid4()

    def one(current: float, baseline: float):
        return build_expected_xi_snapshot(
            fixture_id=fixture_id,
            team_id=team_id,
            prediction_timestamp=NOW,
            prediction_stage=PredictionStage.PRE_XI,
            confirmation_state=XiConfirmationState.PROJECTED,
            players=(
                replace(
                    xi_player(0, attack=0.8),
                    expected_minutes=current,
                    baseline_minutes=baseline,
                ),
            ),
            evidence_observed_at=NOW,
        )

    assert one(90, 90).delta_xi_attack == pytest.approx(0)
    assert one(0, 90).delta_xi_attack < 0
    assert one(0, 0).delta_xi_attack == pytest.approx(0)
    assert one(90, 0).delta_xi_attack > 0


def test_delta_xi_adjusts_lambdas_analytically_and_zero_delta_is_exact() -> None:
    fixture_id = uuid4()
    home = xi(fixture_id=fixture_id, attack=0.25)
    away = xi(fixture_id=fixture_id, attack=0.05)
    baseline = GoalModelInput(0.2, 0.1, 0.1, 0.0, -0.1, 0.1, DataClass.MODEL_BASIC)
    adjusted = apply_xi_adjustment(baseline, home_xi=home, away_xi=away)
    inference = infer_with_xi_adjustment(adjusted)
    baseline_inference = infer_with_xi_adjustment(
        replace(
            adjusted,
            adjusted_input=baseline,
            home_log_intensity_adjustment=0,
            away_log_intensity_adjustment=0,
        )
    )
    assert inference.result is not None and baseline_inference.result is not None
    assert adjusted.home_xi_snapshot_id == home.id
    assert adjusted.delta_xi["away"]["attack"] == away.delta_xi_attack
    assert inference.result.lambda_home != baseline_inference.result.lambda_home
    stronger_away = replace(away, delta_xi_defence=2.0)
    defended = infer_with_xi_adjustment(
        apply_xi_adjustment(baseline, home_xi=home, away_xi=stronger_away)
    )
    assert defended.result is not None
    assert defended.result.lambda_home < inference.result.lambda_home
    zero_home = replace(home, delta_xi_attack=0, delta_xi_defence=0, delta_xi_gk=0)
    zero_away = replace(away, delta_xi_attack=0, delta_xi_defence=0, delta_xi_gk=0)
    zero = apply_xi_adjustment(baseline, home_xi=zero_home, away_xi=zero_away)
    assert zero.adjusted_input == baseline
    assert zero.home_log_intensity_adjustment == 0
    assert apply_xi_adjustment(baseline, home_xi=home, away_xi=away) == adjusted


def test_m10_feature_snapshot_is_allowlisted_and_baseline_is_immutable() -> None:
    fixture_id = uuid4()
    baseline = FeatureSnapshot(
        fixture_id,
        NOW,
        PredictionStage.PRE_XI,
        "features-v1.0.0",
        DATA_CONTRACT_VERSION,
        FEATURE_CONFIGURATION_VERSION,
        DataClass.MODEL_BASIC,
        {},
        {},
        {"provider_calls": 0},
        {},
        "baseline-hash",
    )
    result = build_m10_feature_snapshot(
        baseline,
        home_xi=xi(fixture_id=fixture_id),
        away_xi=xi(fixture_id=fixture_id),
    )
    validate_feature_allowlist(result.features)
    assert result.feature_schema_version == M10_FEATURE_SCHEMA_VERSION
    assert baseline.features == {}
    assert baseline.content_hash == "baseline-hash"


def test_ablation_refuses_insufficient_or_timestamp_unsafe_history() -> None:
    assert assess_m10_ablation(total_samples=10, timestamp_safe_confirmed_samples=0).state is (
        AblationState.TIMESTAMP_INELIGIBLE
    )
    assert assess_m10_ablation(total_samples=50, timestamp_safe_confirmed_samples=40).state is (
        AblationState.INSUFFICIENT_EVIDENCE
    )
    assert assess_m10_ablation(total_samples=250, timestamp_safe_confirmed_samples=220).state is (
        AblationState.ELIGIBLE
    )
    report = m10_ablation_readiness(total_samples=10, timestamp_safe_confirmed_xi_samples=0)
    assert report["status"] == "INSUFFICIENT_EVIDENCE_FOR_M10_ABLATION"
    assert report["metrics"] is None
    assert report["uplift_claimed"] is False
