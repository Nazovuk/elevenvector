from datetime import UTC, datetime
from uuid import UUID

import pytest
from test_acquisition import FakeTransport, success_response

from elevenvector_quantitative.acquisition import AcquisitionService
from elevenvector_quantitative.adapters import HighlightlyAdapter
from elevenvector_quantitative.shared_history import (
    HistoryPackage,
    HistoryReceipts,
    execute_package,
    ingest_shared_rows,
    package_plan,
    quota_preflight,
)


def package(league="arbitrary-governed-id"):
    return HistoryPackage(UUID(int=1), league, 2030, "Any governed competition")


def row(identifier=1, **kwargs):
    return {
        "id": identifier,
        "league": {
            "id": "arbitrary-governed-id",
            "season": 2030,
            "name": "Any governed competition",
        },
        "state": {"description": "Finished", "score": {"current": "2 - 1"}},
        **kwargs,
    }


def ingester(row, observed):
    return {"result_id": str(row["id"]), "new_result_versions": 1}


def test_shared_page_ingests_every_team_and_repeat_suppresses(tmp_path):
    p = package()
    transport = FakeTransport([success_response({"data": [row(1), row(2)]})])
    adapter = HighlightlyAdapter(AcquisitionService(transport, max_attempts=1), "test")
    receipts = HistoryReceipts(tmp_path)
    result = execute_package(
        p, adapter=adapter, receipts=receipts, plan="REQUEST_REQUIRED", ingest=ingester
    )
    assert result["new_canonical"] == 2
    assert len(transport.calls) == 1
    assert "homeTeamId" not in transport.calls[0].url
    state = package_plan(p, receipts, prior_request_exists=True, retained_payload_exists=False)
    assert state == "COMPLETE"
    assert (
        execute_package(p, adapter=adapter, receipts=receipts, plan=state, ingest=ingester)[
            "repeat_requests"
        ]
        == 0
    )
    assert len(transport.calls) == 1


def test_interrupted_ingestion_replays_without_http(tmp_path):
    p = package()
    transport = FakeTransport([success_response({"data": [row()]})])
    adapter = HighlightlyAdapter(AcquisitionService(transport, max_attempts=1), "test")
    receipts = HistoryReceipts(tmp_path)

    def fail(*args):
        raise ValueError("injected canonical rollback")

    with pytest.raises(ValueError, match="rollback"):
        execute_package(p, adapter=adapter, receipts=receipts, plan="REQUEST_REQUIRED", ingest=fail)
    state = package_plan(p, receipts, prior_request_exists=True, retained_payload_exists=True)
    assert state == "REPLAY_RETAINED"
    execute_package(p, adapter=adapter, receipts=receipts, plan=state, ingest=ingester)
    assert len(transport.calls) == 1


def test_fail_closed_scope_penalties_duplicate_and_missing_scores():
    payload = {
        "data": [
            row(),
            row(),
            row(3, league={"id": "unapproved"}),
            row(4, state={"description": "Finished after penalties"}),
            row(5, state={"description": "Finished"}),
        ]
    }
    result = ingest_shared_rows(package(), payload, datetime.now(UTC), ingester)
    assert result["completed_rows"] == 1
    assert result["excluded"] == 4


def test_unknown_attempt_never_retries(tmp_path):
    receipts = HistoryReceipts(tmp_path)
    receipts.write(package(), "attempt", {})
    assert package_plan(
        package(), receipts, prior_request_exists=False, retained_payload_exists=False
    ).startswith("BLOCKED")


def test_quota_and_page_bounds():
    assert quota_preflight(used=9, requests=3)["post_wave_remaining"] == 88
    with pytest.raises(ValueError):
        quota_preflight(used=78, requests=3)
    with pytest.raises(ValueError):
        HistoryPackage(UUID(int=1), "any", 2030, "Any", offset=100)


def test_governed_registry_required():
    record = {
        "competition_id": str(UUID(int=7)),
        "provider": "highlightly",
        "registry_status": "ACTIVE",
        "history_enabled": True,
        "available_seasons": [2030],
        "provider_competition_id": "novel",
        "provider_name": "Never named in core code",
    }
    assert HistoryPackage.from_registry(record, 2030).provider_competition_id == "novel"
    with pytest.raises(ValueError):
        HistoryPackage.from_registry(record, 2029)


def test_retry_cap_enforced_before_attempt(tmp_path):
    transport = FakeTransport()
    with pytest.raises(ValueError, match="one transport attempt"):
        execute_package(
            package(),
            adapter=HighlightlyAdapter(AcquisitionService(transport), "test"),
            receipts=HistoryReceipts(tmp_path),
            plan="REQUEST_REQUIRED",
            ingest=ingester,
        )
    assert not transport.calls


@pytest.mark.database
def test_canonical_replay_temporal_identity_and_transaction_rollback():
    import os
    from uuid import uuid4

    import psycopg

    from elevenvector_quantitative.bootstrap import _ensure_competition
    from elevenvector_quantitative.competition_universe import CompetitionTarget
    from elevenvector_quantitative.shared_history import CanonicalHistoryIngestor

    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    with psycopg.connect(url, autocommit=True) as c:
        token = str(uuid4())
        target = CompetitionTarget("Shared " + token, "GB", 1, token)
        cid, _ = _ensure_competition(c, target, "2026")
        p = HistoryPackage(cid, token, 2026, target.canonical_name)
        match = row(
            token,
            league={"id": token, "name": target.canonical_name, "season": 2026},
            date="2026-01-01T12:00:00Z",
            homeTeam={"id": token + "h", "name": "Home " + token},
            awayTeam={"id": token + "a", "name": "Away " + token},
        )
        ingestion = CanonicalHistoryIngestor(c, p, target)
        captured = datetime(2026, 8, 1, tzinfo=UTC)
        first = ingestion(match, captured)
        second = ingestion(match, captured)
        assert first["new_result_versions"] == 1 and second["new_result_versions"] == 0
        assert first["result_id"] == second["result_id"]
        assert c.execute(
            "SELECT observed_at FROM fixture_results WHERE id=%s LIMIT 1",
            (first["result_id"],),
        ).fetchone() == (captured,)
        availability = c.execute(
            "SELECT ingested_at,model_available_at,availability_basis "
            "FROM historical_evidence_availability WHERE source_record_id=%s LIMIT 1",
            (first["result_id"],),
        ).fetchone()
        assert availability[0] > captured
        assert availability[1] == datetime(2026, 1, 1, 20, tzinfo=UTC)
        with pytest.raises(ValueError, match="identity mismatch"):
            ingestion({**match, "homeTeam": match["awayTeam"]}, captured)
        with pytest.raises(RuntimeError, match="rollback"):
            with c.transaction():
                ingestion({**match, "id": token + "rolled-back"}, captured)
                raise RuntimeError("injected rollback")
        assert (
            c.execute(
                "SELECT id FROM fixture_results WHERE provider_fixture_id=%s LIMIT 1",
                (token + "rolled-back",),
            ).fetchone()
            is None
        )


def test_missing_credential_creates_no_attempt(tmp_path):
    transport = FakeTransport()
    receipts = HistoryReceipts(tmp_path)
    with pytest.raises(ValueError, match="credential"):
        execute_package(
            package(),
            adapter=HighlightlyAdapter(AcquisitionService(transport, max_attempts=1), None),
            receipts=receipts,
            plan="REQUEST_REQUIRED",
            ingest=ingester,
        )
    assert not transport.calls and receipts.read(package(), "attempt") is None


def test_successful_future_only_page_is_complete_without_result_writes(tmp_path):
    transport = FakeTransport(
        [success_response({"data": [row(state={"description": "Not started"})]})]
    )
    receipts = HistoryReceipts(tmp_path)
    adapter = HighlightlyAdapter(AcquisitionService(transport, max_attempts=1), "test")

    def reject_write(*args):
        pytest.fail("future fixture must not enter historical result ingestion")

    result = execute_package(
        package(), adapter=adapter, receipts=receipts, plan="REQUEST_REQUIRED", ingest=reject_write
    )
    assert result["new_canonical"] == 0 and result["excluded"] == 1
    assert (
        package_plan(package(), receipts, prior_request_exists=True, retained_payload_exists=True)
        == "COMPLETE"
    )


def test_provider_failure_is_terminal_without_transport_retry(tmp_path):
    from elevenvector_quantitative.acquisition import TransportResponse

    transport = FakeTransport([TransportResponse(503, {}, b"{}")])
    receipts = HistoryReceipts(tmp_path)
    adapter = HighlightlyAdapter(AcquisitionService(transport, max_attempts=1), "test")
    with pytest.raises(RuntimeError, match="stop remaining wave"):
        execute_package(
            package(), adapter=adapter, receipts=receipts, plan="REQUEST_REQUIRED", ingest=ingester
        )
    assert len(transport.calls) == 1
    assert package_plan(
        package(), receipts, prior_request_exists=True, retained_payload_exists=False
    ).startswith("BLOCKED")
