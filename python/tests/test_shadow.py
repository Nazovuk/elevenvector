from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import pytest

from elevenvector_quantitative.features import PredictionStage
from elevenvector_quantitative.shadow import (
    ProspectiveOutcome,
    ProspectivePrediction,
    ProspectiveValidity,
    ShadowService,
    ShadowStatus,
    calibration_summary,
    cost_preflight,
    matched_shadow_comparison,
    plan_fixture,
    score_prospective_prediction,
    stage_delta,
    validate_prospective_prediction,
)

NOW = datetime(2026, 8, 13, 12, tzinfo=UTC)
FIXTURE = uuid5(UUID("c4ed6d99-f717-4f79-b9ec-f8e1ef0f7cb0"), "fixture")
ARTIFACT_A = uuid5(UUID("c4ed6d99-f717-4f79-b9ec-f8e1ef0f7cb0"), "artifact-a")
ARTIFACT_B = uuid5(UUID("c4ed6d99-f717-4f79-b9ec-f8e1ef0f7cb0"), "artifact-b")


def prediction(
    artifact: UUID = ARTIFACT_A, *, stage: PredictionStage = PredictionStage.EARLY
) -> ProspectivePrediction:
    return ProspectivePrediction(
        fixture_id=FIXTURE,
        stage=stage,
        model_artifact_id=artifact,
        registry_role="CHALLENGER",
        data_class="MODEL_BASIC",
        created_at=NOW,
        prediction_timestamp=NOW,
        kickoff=NOW + timedelta(hours=2),
        one_x_two=(0.5, 0.25, 0.25),
        btts_yes=0.5,
        over_2_5_yes=0.5,
    )


def test_stage_policy_is_deterministic_and_strictly_pre_kickoff() -> None:
    kickoff = NOW + timedelta(hours=47)
    due = plan_fixture(FIXTURE, kickoff, NOW)
    assert [item.stage for item in due] == list(PredictionStage)
    assert due[0].status is ShadowStatus.DUE
    assert due[1].status is ShadowStatus.NOT_DUE
    after = plan_fixture(FIXTURE, kickoff, kickoff)
    assert all(item.status is ShadowStatus.SKIPPED for item in after)
    assert all(item.safety_cutoff < kickoff for item in due)


def test_confirmed_xi_requires_real_evidence() -> None:
    kickoff = NOW + timedelta(hours=1)
    absent = dict((item.stage, item) for item in plan_fixture(FIXTURE, kickoff, NOW))
    assert absent[PredictionStage.CONFIRMED_XI].reason == "CONFIRMED_XI_EVIDENCE_ABSENT"
    present = dict(
        (item.stage, item)
        for item in plan_fixture(FIXTURE, kickoff, NOW, confirmed_xi_evidence=True)
    )
    assert present[PredictionStage.CONFIRMED_XI].status is ShadowStatus.DUE


def test_non_due_capture_exposes_structured_scheduler_reason_without_database_use() -> None:
    plan = next(
        item
        for item in plan_fixture(FIXTURE, NOW + timedelta(days=5), NOW)
        if item.stage is PredictionStage.EARLY
    )
    outcome = ShadowService(object()).capture_plan_with_diagnostics(plan, now=NOW)
    assert outcome.status is ShadowStatus.SKIPPED
    assert outcome.reason == "STAGE_WINDOW_NOT_OPEN"
    assert outcome.funnel_step == "SCHEDULER_WINDOW"
    assert outcome.snapshot_ids == ()


def test_post_kickoff_and_future_evidence_are_retained_as_invalid_reasons() -> None:
    valid, reason = validate_prospective_prediction(
        prediction_timestamp=NOW, kickoff=NOW + timedelta(minutes=1), evidence_observed_at=[NOW]
    )
    assert valid is ProspectiveValidity.VALID and reason is None
    invalid, reason = validate_prospective_prediction(
        prediction_timestamp=NOW, kickoff=NOW, evidence_observed_at=[]
    )
    assert invalid is ProspectiveValidity.INVALID and reason == "PREDICTION_AT_OR_AFTER_KICKOFF"
    invalid, reason = validate_prospective_prediction(
        prediction_timestamp=NOW,
        kickoff=NOW + timedelta(hours=1),
        evidence_observed_at=[NOW + timedelta(seconds=1)],
    )
    assert (
        invalid is ProspectiveValidity.INVALID
        and reason == "POST_PREDICTION_EVIDENCE_CONTAMINATION"
    )


def test_cost_preflight_blocks_paid_and_reserve_breach_without_fallback() -> None:
    assert (
        cost_preflight(
            provider="x",
            operation="cached",
            request_count=0,
            quota_units=0,
            known_remaining=None,
            reserve=5,
        ).status
        == "ALLOWED"
    )
    paid = cost_preflight(
        provider="x",
        operation="paid",
        request_count=1,
        quota_units=1,
        known_remaining=10,
        reserve=2,
        expected_cost_gbp=0.01,
    )
    assert paid.status == "BLOCKED" and paid.reason == "POSITIVE_MONETARY_COST"
    reserve = cost_preflight(
        provider="x",
        operation="scarce",
        request_count=1,
        quota_units=9,
        known_remaining=10,
        reserve=2,
    )
    assert reserve.status == "BLOCKED" and reserve.reason == "QUOTA_RESERVE_WOULD_BE_BREACHED"


def test_scoring_reuses_m6_metric_definitions_and_calibration_is_honest() -> None:
    result = score_prospective_prediction(prediction(), ProspectiveOutcome(1, 0))
    assert result["sample_count"] == 1
    assert result["ONE_X_TWO"]["log_loss"] > 0
    summary = calibration_summary([prediction()], [ProspectiveOutcome(1, 0)])
    assert summary["state"] == "INSUFFICIENT_EVIDENCE"
    assert summary["sample_count"] == 1


def test_matched_shadow_comparison_excludes_unmatched_fixtures() -> None:
    other_fixture = uuid5(UUID("c4ed6d99-f717-4f79-b9ec-f8e1ef0f7cb0"), "other")
    first = prediction(ARTIFACT_A)
    second = prediction(ARTIFACT_B)
    unmatched = ProspectivePrediction(
        **{**prediction(ARTIFACT_B).__dict__, "fixture_id": other_fixture}
    )
    result = matched_shadow_comparison(
        [first, second, unmatched],
        {FIXTURE: ProspectiveOutcome(1, 0), other_fixture: ProspectiveOutcome(0, 0)},
    )
    assert result["matched_fixture_count"] == 1
    assert result["state"] == "INSUFFICIENT_MATCHED_EVIDENCE"
    assert result["artifacts"][str(ARTIFACT_A)]["BTTS_log_loss"] > 0
    assert result["artifacts"][str(ARTIFACT_B)]["OVER_2_5_brier"] >= 0


def test_matched_shadow_comparison_requires_exact_prediction_cutoff() -> None:
    first = prediction(ARTIFACT_A)
    different_cutoff = replace(
        prediction(ARTIFACT_B),
        prediction_timestamp=NOW + timedelta(seconds=1),
        created_at=NOW + timedelta(seconds=1),
    )
    unmatched = matched_shadow_comparison(
        [first, different_cutoff], {FIXTURE: ProspectiveOutcome(1, 0)}
    )
    assert unmatched["matched_fixture_count"] == 0
    exact = matched_shadow_comparison(
        [first, prediction(ARTIFACT_B)], {FIXTURE: ProspectiveOutcome(1, 0)}
    )
    assert exact["matched_fixture_count"] == 1
    assert exact["cutoff_match"] is True


def test_stage_delta_requires_same_artifact_and_data_class() -> None:
    delta = stage_delta(prediction(), prediction(stage=PredictionStage.PRE_XI))
    assert delta["comparable"]
    incompatible = stage_delta(prediction(), prediction(ARTIFACT_B, stage=PredictionStage.PRE_XI))
    assert incompatible["comparable"] is False


def test_invalid_cost_values_are_rejected() -> None:
    with pytest.raises(ValueError):
        cost_preflight(
            provider="x",
            operation="bad",
            request_count=-1,
            quota_units=0,
            known_remaining=None,
            reserve=0,
        )


def test_product_feq_uses_only_structured_basic_route_dimensions() -> None:
    inputs = {
        side: {
            "history": {"value": 12.5},
            "team_process": {"value": 0.0},
            "schedule": {"value": 50.0},
            "advanced": {"value": 100.0},
        }
        for side in ("home", "away")
    }
    assert ShadowService._product_feq(inputs) == pytest.approx(15.131579, abs=1e-6)
    assert ShadowService._product_feq({}) is None
