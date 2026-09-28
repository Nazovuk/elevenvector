from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from test_registry_database import model_artifact

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.discovery_pages import DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS
from elevenvector_quantitative.features import FeatureEngine
from elevenvector_quantitative.ingestion import HistoricalIngestionService
from elevenvector_quantitative.operational_features import EvidenceBoundExceeded, operational_engine
from elevenvector_quantitative.registry import ArtifactStatus, RegistryService
from elevenvector_quantitative.scheduler_budget import SchedulerCursor

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    assert "127.0.0.1" in url or "localhost" in url
    with psycopg.connect(url, autocommit=True, cursor_factory=SchedulerCursor) as c:
        with c.transaction(force_rollback=True):
            sync_registry(c)
            yield c


def match(prefix, kickoff, *, number=0, state="Not started", home=None, away=None):
    return {
        "id": f"{prefix}-{number}",
        "date": kickoff.isoformat(),
        "league": {"id": "34824", "name": "Championship", "season": 2026},
        "homeTeam": {"id": home or prefix + "h", "name": home or prefix + "h"},
        "awayTeam": {"id": away or prefix + "a", "name": away or prefix + "a"},
        "state": {"description": state, "score": {"current": "2 - 1"}},
    }


def bind(c, fid):
    c.execute(
        "UPDATE canonical_competition_registry SET competition_id=(SELECT s.competition_id "
        "FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id WHERE f.id=%s) "
        "WHERE provider_competition_id='34824'",
        (fid,),
    )


def seed(c, monkeypatch, *, history_count=4):
    prefix = "scheduler-" + uuid4().hex
    now = datetime.now(UTC)
    for i in range(history_count):
        m = match(prefix, now - timedelta(days=history_count + 1 - i), number=i, state="Finished")
        fid = persist_highlightly_fixture(c, m)
        HistoricalIngestionService(c).ingest_completed_result(
            fixture_id=fid, provider="highlightly", match=m, observed_at=now - timedelta(minutes=1)
        )
        if history_count >= 12:
            HistoricalIngestionService(c).ingest_completed_statistics(
                fixture_id=fid,
                provider="highlightly",
                provider_fixture_id=m["id"],
                statistics_payload=[
                    {
                        "team": {"id": team},
                        "statistics": [
                            {"name": "Shots on target", "value": 5},
                            {"name": "Possession", "value": "52%"},
                            {"name": "Key passes", "value": 9},
                        ],
                    }
                    for team in (m["homeTeam"]["id"], m["awayTeam"]["id"])
                ],
                observed_at=now - timedelta(minutes=1),
            )
    future = match(prefix, now + timedelta(hours=12), number=20)
    target = persist_highlightly_fixture(c, future)
    bind(c, target)
    comp, home, away = c.execute(
        "SELECT s.competition_id,f.home_team_id,f.away_team_id FROM fixtures f "
        "JOIN competition_seasons s ON s.id=f.competition_season_id WHERE f.id=%s",
        (target,),
    ).fetchone()
    artifact = model_artifact(
        comp,
        home,
        away,
        status=ArtifactStatus.SHADOW_ELIGIBLE,
        report_id=prefix,
        fingerprint=prefix,
    )
    RegistryService(c).register_model_artifact(artifact)
    monkeypatch.setattr(scheduler, "B3_HASH", artifact.artifact_hash)
    return target, future, artifact


def test_bounded_feature_math_matches_canonical_and_cutoffs(connection, monkeypatch):
    target, _, _ = seed(connection, monkeypatch)
    cutoff = datetime.now(UTC)
    full = FeatureEngine(connection).build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
    bounded = operational_engine(connection).build_snapshot(
        fixture_id=target, prediction_timestamp=cutoff
    )
    assert bounded.features == full.features
    assert bounded.data_class == full.data_class
    assert bounded.feq_inputs == full.feq_inputs
    assert bounded.missingness_metadata == full.missingness_metadata
    # Bounds fail closed; there is no truncated model input.
    import elevenvector_quantitative.operational_features as bounded_module

    monkeypatch.setattr(bounded_module, "MAX_MATCHES", 1)
    with pytest.raises(EvidenceBoundExceeded):
        operational_engine(connection).build_snapshot(
            fixture_id=target, prediction_timestamp=cutoff
        )


def test_due_b3_prediction_prospective_atomicity_and_idempotent_repeat(connection, monkeypatch):
    target, _, _ = seed(connection, monkeypatch)
    first = scheduler.materialize(connection, datetime.now(UTC), "a" * 40, time.monotonic() + 30)
    own = next(r for r in first if r["fixture_id"] == str(target))
    assert own["state"] == "B3_SHADOW_CAPTURED"
    assert (
        connection.execute(
            "SELECT count(*) FROM feature_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone()[0]
        == 1
    )
    assert (
        connection.execute(
            "SELECT count(*) FROM prospective_observations "
            "WHERE fixture_id=%s AND prospective_valid",
            (target,),
        ).fetchone()[0]
        == 1
    )
    second = scheduler.materialize(connection, datetime.now(UTC), "a" * 40, time.monotonic() + 30)
    assert not any(r["fixture_id"] == str(target) for r in second)
    assert (
        connection.execute(
            "SELECT count(*) FROM prediction_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone()[0]
        == 1
    )


@pytest.fixture()
def market_connection():
    from test_scheduler_decision_materialization_database import (
        disposable_database,
        migration_module,
    )

    with disposable_database("shadow_market_") as target:
        migration_module().apply_migrations(target)
        with psycopg.connect(target, autocommit=True, cursor_factory=SchedulerCursor) as connection:
            sync_registry(connection)
            yield connection


def test_governed_market_phase_reuses_existing_wh_engine(market_connection, monkeypatch):
    from elevenvector_quantitative.product_refresh import acquire_scheduled_shadow_markets
    from elevenvector_quantitative.scheduler_budget import start_budget

    connection = market_connection
    target, _, artifact = seed(connection, monkeypatch, history_count=12)
    now = datetime.now(UTC).replace(microsecond=0)
    assert scheduler.materialize(connection, now, "a" * 40, time.monotonic() + 30)
    before_market = scheduler.materialize_decisions(connection, now)
    assert before_market["snapshots_inserted"] == 3
    assert (
        connection.execute(
            "SELECT feq_snapshot FROM prediction_snapshots WHERE fixture_id=%s LIMIT 1", (target,)
        ).fetchone()[0]
        is not None
    )
    initial_states = connection.execute(
        "SELECT DISTINCT state,feq,reason_codes FROM decision_snapshots "
        "WHERE fixture_id=%s LIMIT 3",
        (target,),
    ).fetchall()
    assert all(row[0] == "PASS_MARKET" for row in initial_states), initial_states
    assert connection.execute(
        "SELECT count(*) FROM market_intelligence_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (0,)
    home, away, kickoff = connection.execute(
        "SELECT h.canonical_name,a.canonical_name,f.kickoff_at FROM fixtures f "
        "JOIN teams h ON h.id=f.home_team_id JOIN teams a ON a.id=f.away_team_id "
        "WHERE f.id=%s LIMIT 1",
        (target,),
    ).fetchone()

    class MarketTransport:
        def __init__(self):
            self.calls = []

        def send(self, request):
            self.calls.append(request.url)
            if "/events" in request.url:
                payload = {
                    "data": [
                        {
                            "id": "governed-event-1",
                            "league": {"name": "England - Championship"},
                            "homeTeam": {"name": home},
                            "awayTeam": {"name": away},
                            "date": kickoff.isoformat(),
                        }
                    ]
                }
            else:
                payload = {
                    "data": [
                        {
                            "id": "governed-event-1",
                            "bookmaker": {"key": "williamhill", "name": "William Hill"},
                            "market": "ML",
                            "updatedAt": now.isoformat(),
                            "outcomes": [
                                {"name": home, "price": 2.1},
                                {"name": "Draw", "price": 3.2},
                                {"name": away, "price": 3.7},
                            ],
                        }
                    ]
                }
            return TransportResponse(200, {}, json.dumps(payload).encode())

    transport = MarketTransport()
    start_budget(connection, time.monotonic() + 40)
    governed = scheduler.GovernedTransport(transport, connection, time.monotonic() + 35)
    first = acquire_scheduled_shadow_markets(
        connection,
        {"ODDS_API_IO_KEY": "disposable-test"},
        as_of=now,
        artifact_hash=artifact.artifact_hash,
        transport=governed,
    )
    assert first["snapshots_persisted"] == 1, first
    assert first["provider_calls"] == 2
    assert len(governed.calls) == 2
    assert all(item["query"] == "REDACTED" for item in governed.calls)
    assert connection.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (1,)
    snapshot = connection.execute(
        "SELECT bookmaker,evidence_quality_state,fair_probabilities FROM market_snapshots "
        "WHERE fixture_id=%s LIMIT 1",
        (target,),
    ).fetchone()
    assert snapshot[0] == "WILLIAM_HILL"
    assert snapshot[2] is not None
    assert len(snapshot[2]) == 3
    second = acquire_scheduled_shadow_markets(
        connection,
        {"ODDS_API_IO_KEY": "disposable-test"},
        as_of=now,
        artifact_hash=artifact.artifact_hash,
        transport=governed,
    )
    assert second["status"] == "NO_DUE_MARKET"
    assert len(transport.calls) == 2
    connection.football_budget["phase"] = "decision"
    decision = scheduler.materialize_decisions(connection, datetime.now(UTC) + timedelta(seconds=1))
    assert decision["snapshots_inserted"] == 3
    assert connection.execute(
        "SELECT count(*) FROM market_intelligence_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (3,)
    assert connection.execute(
        "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (6,)
    final_rows = connection.execute(
        "SELECT state,feq,baq,baq_components,model_probability,market_fair_probability,"
        "offered_odds,reason_codes FROM decision_snapshots WHERE fixture_id=%s "
        "AND market_intelligence_snapshot_id IS NOT NULL ORDER BY outcome LIMIT 3",
        (target,),
    ).fetchall()
    assert len(final_rows) == 3
    assert all(row[0] != "PASS_MARKET" for row in final_rows), final_rows
    assert all(row[1] >= 70 and row[2] >= 0 for row in final_rows)
    assert all(row[3] and len(row[3]) == 6 for row in final_rows)
    assert all(all(value is not None for value in row[4:7]) for row in final_rows)


def test_unavailable_fixture_evidence_is_persisted_and_visible(connection, monkeypatch):
    _, _, _ = seed(connection, monkeypatch)
    m = match("unavailable-" + uuid4().hex, datetime.now(UTC) + timedelta(hours=13))
    target = persist_highlightly_fixture(connection, m)
    result = scheduler.materialize(connection, datetime.now(UTC), "a" * 40, time.monotonic() + 30)
    own = next(r for r in result if r["fixture_id"] == str(target))
    assert own["state"] == "ARTIFACT_OR_FEATURE_INCOMPATIBLE"
    assert (
        connection.execute(
            "SELECT data_class FROM feature_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone()[0]
        == "MODEL_DEGRADED"
    )
    assert (
        connection.execute("SELECT count(*) FROM fixtures WHERE id=%s", (target,)).fetchone()[0]
        == 1
    )


class Transport:
    def __init__(self, payload):
        self.payload = payload
        self.urls = []

    def send(self, request):
        self.urls.append(request.url)
        assert "/matches" in request.url
        return TransportResponse(200, {}, json.dumps(self.payload).encode())


def test_discovery_resume_and_new_horizon_checkpoint(connection):
    now = datetime.now(UTC)
    today = now.date()
    version = connection.execute(
        "SELECT registry_version FROM canonical_country_registry ORDER BY created_at DESC LIMIT 1"
    ).fetchone()[0]
    connection.execute(
        "INSERT INTO fixture_discovery_checkpoints(provider,registry_version,discovery_date,"
        "operation_mode,next_offset,total_count,state) "
        "VALUES ('highlightly',%s,%s,'BOOTSTRAP',200,678,'PARTIAL_RESUMABLE') "
        "ON CONFLICT(provider,registry_version,discovery_date) "
        "DO UPDATE SET next_offset=200,state='PARTIAL_RESUMABLE'",
        (version, today),
    )
    # Synthetic page stays partial; next invocation must request offset 300.
    transport = Transport(
        {"data": [{"league": {"id": "not-governed"}}] * 100, "pagination": {"totalCount": 678}}
    )
    result = scheduler.discover(connection, {"HIGHLIGHTLY_API_KEY": "test"}, now, transport)
    assert result["offset"] == 200
    again = scheduler.discover(connection, {"HIGHLIGHTLY_API_KEY": "test"}, now, transport)
    assert again["offset"] == 300
    future = scheduler.discover(
        connection, {"HIGHLIGHTLY_API_KEY": "test"}, now, transport, far=True
    )
    assert future["date"] == str(today + timedelta(days=1))
    assert len(transport.urls) == 3


def test_run_phases_do_not_starve_and_overlap_lock(connection, monkeypatch):
    phases = []
    monkeypatch.setattr(
        scheduler,
        "discover",
        lambda *a, **kw: phases.append("far" if kw.get("far") else "near") or {},
    )
    monkeypatch.setattr(scheduler, "materialize", lambda *a: phases.append("features") or [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *a: (
            phases.append("decision")
            or {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False}
        ),
    )
    monkeypatch.setattr(
        scheduler, "refresh_results", lambda *a, **kw: phases.append("lifecycle") or {}
    )
    result = scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
    assert result["state"] == "COMPLETE"
    assert phases == ["near", "features", "decision", "lifecycle", "far"]
    assert list(result["phases"])[0] == "debt"
    with psycopg.connect(os.environ["ELEVENVECTOR_DATABASE_URL"], autocommit=True) as other:
        other.execute("SELECT pg_advisory_lock(hashtext(%s))", (scheduler.LOCK,))
        try:
            assert (
                scheduler.run_football_scheduler(
                    connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
                )["state"]
                == "SKIPPED_RUN_IN_PROGRESS"
            )
        finally:
            other.execute("SELECT pg_advisory_unlock(hashtext(%s))", (scheduler.LOCK,))


def test_failure_records_phase_and_next_run_prioritizes_lifecycle(connection, monkeypatch):
    monkeypatch.setattr(
        scheduler,
        "discover",
        lambda *a, **kw: (_ for _ in ()).throw(ValueError("secret-must-not-be-saved")),
    )
    result = scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
    assert result["state"] == "FAILED" and result["error_type"] == "ValueError"
    assert "secret-must-not-be-saved" not in json.dumps(result)
    phases = []
    monkeypatch.setattr(scheduler, "discover", lambda *a, **kw: phases.append("discovery") or {})
    monkeypatch.setattr(scheduler, "materialize", lambda *a: phases.append("features") or [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *a: (
            phases.append("decision")
            or {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False}
        ),
    )
    monkeypatch.setattr(
        scheduler, "refresh_results", lambda *a, **kw: phases.append("lifecycle") or {}
    )
    assert (
        scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})[
            "state"
        ]
        == "COMPLETE"
    )
    assert phases[0] == "lifecycle"


def test_two_canonical_runs_progress_discovery_features_and_lifecycle(connection, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    monkeypatch.setattr(
        scheduler,
        "acquire_scheduled_shadow_markets",
        lambda *_args, **_kwargs: {
            "status": "NO_DUE_MARKET",
            "continuation_required": False,
            "snapshots_persisted": 0,
        },
    )

    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *_: {
            "status": "NO_ELIGIBLE_FIXTURES",
            "snapshots_inserted": 0,
            "continuation_required": False,
            "provider_calls": 0,
        },
    )
    target, future, _ = seed(connection, monkeypatch)
    now = datetime.now(UTC)
    today = now.date()
    stale = match("stale-" + uuid4().hex, now - timedelta(days=1), number=99)
    stale_id = persist_highlightly_fixture(connection, stale)
    stale["state"] = {"description": "Finished", "score": {"current": "1 - 0"}}
    version = connection.execute(
        "SELECT registry_version FROM canonical_country_registry ORDER BY created_at DESC LIMIT 1"
    ).fetchone()[0]
    connection.execute(
        "INSERT INTO fixture_discovery_checkpoints(provider,registry_version,discovery_date,"
        "operation_mode,next_offset,total_count,state) "
        "VALUES ('highlightly',%s,%s,'BOOTSTRAP',200,678,'PARTIAL_RESUMABLE') "
        "ON CONFLICT(provider,registry_version,discovery_date) "
        "DO UPDATE SET next_offset=200,state='PARTIAL_RESUMABLE'",
        (version, today),
    )

    class PipelineTransport:
        def __init__(self):
            self.calls = []

        def send(self, request):
            q = parse_qs(urlsplit(request.url).query)
            day = q["date"][0]
            offset = int(q["offset"][0])
            self.calls.append((day, offset))
            if day == str(today):
                # Keep provider date identity valid even when +12h crosses UTC midnight.
                data = [future] if future["date"][:10] == day else []
                data += [{"league": {"id": "outside"}}] * (100 - len(data))
                payload = {"data": data, "pagination": {"totalCount": 678}}
            elif day == stale["date"][:10]:
                payload = {"data": [stale], "pagination": {"totalCount": 1}}
            else:
                payload = {"data": [], "pagination": {"totalCount": 0}}
            return TransportResponse(200, {}, json.dumps(payload).encode())

    transport = PipelineTransport()
    env = {"ELEVENVECTOR_CODE_COMMIT": "a" * 40, "HIGHLIGHTLY_API_KEY": "test"}
    first = scheduler.run_football_scheduler(connection, env, transport=transport)
    assert first["state"] == "COMPLETE", first
    assert first["phases"]["near"]["offset"] == 200
    assert first["phases"]["near"]["canonicalization"]["rows_processed"] == 100
    tomorrow = today + timedelta(days=1)
    expected_hole = (
        tomorrow + timedelta(days=1) if future["date"][:10] == str(tomorrow) else tomorrow
    )
    assert first["phases"]["far"]["date"] == str(expected_hole)
    assert any(
        r["fixture_id"] == str(target) and r["prediction_id"] for r in first["phases"]["features"]
    )
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_current_results WHERE fixture_id=%s", (stale_id,)
        ).fetchone()[0]
        == 1
    )
    second = scheduler.run_football_scheduler(connection, env, transport=transport)
    assert second["state"] == "COMPLETE", second
    assert second["phases"]["debt"]["rows_processed"] == 0
    assert first["phases"]["near"]["canonicalization"]["chunks_committed"] > 1
    assert all(
        chunk["provider_rows_scanned"] <= DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS
        for chunk in first["phases"]["near"]["canonicalization"]["chunks"]
    )
    assert second["phases"]["near"]["status"] == "PAGE_COMMITTED"
    assert second["phases"]["near"]["offset"] == 300
    subsequent = [scheduler.run_football_scheduler(connection, env, transport=transport)]
    assert subsequent[0]["phases"]["debt"]["rows_processed"] <= 100
    assert (
        connection.execute(
            "SELECT count(*) FROM prediction_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone()[0]
        == 1
    )
    assert transport.calls.count((str(today), 200)) == 1
    assert all(len(r["provider_calls"]) <= 4 for r in (first, second, *subsequent))


def test_materialization_rollback_after_inference_failure(connection, monkeypatch):
    target, _, _ = seed(connection, monkeypatch)

    def fail(*args):
        raise RuntimeError("injected-persistence-failure")

    monkeypatch.setattr(RegistryService, "persist_prediction_snapshot", fail)
    with pytest.raises(RuntimeError, match="injected"):
        scheduler.materialize(connection, datetime.now(UTC), "a" * 40, time.monotonic() + 30)
    assert (
        connection.execute(
            "SELECT count(*) FROM feature_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone()[0]
        == 0
    )
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_feature_readiness WHERE fixture_id=%s", (target,)
        ).fetchone()[0]
        == 0
    )


def test_quota_stops_network_but_due_features_still_materialize(connection, monkeypatch):
    target, _, _ = seed(connection, monkeypatch)
    connection.execute(
        "INSERT INTO usage_ledger(provider,reason,cache_status,"
        "actual_units,actual_cost,approval_mode) "
        "VALUES ('highlightly','test','MISS',80,0,'FREE_ONLY')"
    )
    transport = Transport({})
    result = scheduler.run_football_scheduler(
        connection,
        {"ELEVENVECTOR_CODE_COMMIT": "a" * 40, "HIGHLIGHTLY_API_KEY": "test"},
        transport=transport,
    )
    assert result["state"] == "PARTIAL", result
    assert not transport.urls
    assert (
        connection.execute(
            "SELECT count(*) FROM prediction_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone()[0]
        == 1
    )


def test_budget_exhaustion_keeps_durable_run_and_releases_lock(connection, monkeypatch):
    from elevenvector_quantitative.scheduler_budget import SchedulerBudgetExceeded

    def exhausted(*args, **kwargs):
        raise SchedulerBudgetExceeded("SCHEDULER_APPLICATION_BUDGET_EXCEEDED")

    monkeypatch.setattr(scheduler, "discover", exhausted)
    result = scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
    assert result["state"] == "FAILED" and result["error_type"] == "SchedulerBudgetExceeded"
    state, phase = connection.execute(
        "SELECT state,phase FROM football_scheduler_runs WHERE id=%s", (result["run_id"],)
    ).fetchone()
    assert (state, phase) == ("FAILED", "near")
    with psycopg.connect(os.environ["ELEVENVECTOR_DATABASE_URL"], autocommit=True) as other:
        assert other.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s))", (scheduler.LOCK,)
        ).fetchone()[0]
        other.execute("SELECT pg_advisory_unlock(hashtext(%s))", (scheduler.LOCK,))
