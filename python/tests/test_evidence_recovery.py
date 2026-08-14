from __future__ import annotations

import inspect

import elevenvector_quantitative.evidence_recovery as recovery
from elevenvector_quantitative.evidence_recovery import _provider_fixture_id


def test_cached_statistics_path_requires_exact_orientation_bearing_fixture_id() -> None:
    assert _provider_fixture_id({"path": "/statistics/12345"}) == "12345"
    assert _provider_fixture_id({"path": "/matches/12345"}) is None
    assert _provider_fixture_id({"path": "/statistics"}) is None
    assert _provider_fixture_id({"path": "/statistics/12345/players"}) is None


def test_evidence_recovery_has_no_provider_transport_or_acquisition_path() -> None:
    source = inspect.getsource(recovery)
    assert "HighlightlyAdapter" not in source
    assert "UrllibTransport" not in source
    assert "acquire(" not in source
    assert '"provider_requests": 0' in source
    assert '"network_calls": 0' in source


def test_shadow_and_web_retain_latest_legitimate_prediction_and_bind_temporal_market() -> None:
    shadow_source = inspect.getsource(recovery.ShadowService.materialize_product_evidence)
    web_source = (recovery.Path.cwd().parent / "apps" / "web" / "src" / "lib" / "db.ts").read_text(
        encoding="utf-8"
    )
    assert "max(feature.prediction_timestamp)" not in shadow_source
    assert "available_by=market_cutoff" in shadow_source
    assert "snapshot.created_at <= prediction.prediction_timestamp" in web_source
    assert "prediction_snapshot_id = prediction.id" in web_source
