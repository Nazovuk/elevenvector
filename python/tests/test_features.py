from __future__ import annotations

import math
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from elevenvector_quantitative.features import (
    FEATURE_ALLOWLIST,
    FeatureConfiguration,
    FeatureEngine,
    FeatureObservation,
    FeatureState,
    effective_sample_size,
    recency_weight,
    validate_feature_allowlist,
)


def test_recency_weight_and_effective_sample_size_are_deterministic() -> None:
    assert recency_weight(0, 60) == 1
    assert recency_weight(60, 60) == pytest.approx(0.5)
    weights = [1.0, 0.5]
    assert effective_sample_size(weights) == pytest.approx(1.8)
    assert math.isclose(recency_weight(30, 60), math.sqrt(0.5))


def test_feature_allowlist_rejects_market_and_undeclared_features() -> None:
    valid = {
        "home": {"team.elo_state": FeatureObservation(1500, FeatureState.DERIVED, "points", "test")}
    }
    validate_feature_allowlist(valid)
    assert "market.wh_odds_1x2" not in FEATURE_ALLOWLIST
    with pytest.raises(ValueError, match="undeclared V1 feature"):
        validate_feature_allowlist(
            {
                "home": {
                    "market.wh_odds_1x2": FeatureObservation(
                        2.0, FeatureState.OBSERVED, "odds", "market"
                    )
                }
            }
        )
    with pytest.raises(ValueError, match="undeclared V1 feature"):
        validate_feature_allowlist(
            {"home": {"h2h.win_rate": FeatureObservation(1.0, FeatureState.DERIVED, "rate", "h2h")}}
        )


def test_process_features_consume_reconciled_pass_and_successful_tackle_evidence() -> None:
    engine = FeatureEngine(
        None,
        FeatureConfiguration(minimum_effective_sample_size=1.0),  # type: ignore[arg-type]
    )
    cutoff = datetime(2026, 8, 14, tzinfo=UTC)
    records = [
        {
            "fixture": SimpleNamespace(kickoff_at=datetime(2026, 8, day, tzinfo=UTC)),
            "pass_completion": (0.8, "highlightly-normalizer-v1.1.0"),
            "tackles_successful": (10.0 + day, "highlightly-normalizer-v1.1.0"),
        }
        for day in (1, 4, 7)
    ]

    features = engine._process_features(records, cutoff)

    assert features["process.pass_completion"].value == pytest.approx(0.8)
    assert features["process.pass_completion"].unit == "proportion"
    assert features["process.tackles_successful"].value is not None
    assert features["process.tackles_successful"].sample_count == 3
