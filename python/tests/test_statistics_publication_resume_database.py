"""Real retained evidence, fixture-atomic publication, and forward restart safety."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_process_statistics_database import LocalTransport, service
from test_process_statistics_database import market_connection as database_connection
from test_statistics_cardinality_database import counts, local_fixture

from elevenvector_quantitative.acquisition import response_hash
from elevenvector_quantitative.ingestion import HistoricalIngestionService
from elevenvector_quantitative.scheduler_budget import SchedulerCursor, SchedulerYield

pytestmark = pytest.mark.database
market_connection = database_connection


def genuine(c):
    path = os.environ.get("ELEVENVECTOR_RECOVERY_REPLAY_PATH")
    if not path:
        pytest.skip("authorized genuine retained response capture required")
    rows = json.loads(Path(path).read_text())
    r = next(x for x in rows if x["provider_match_id"] == "1321764623")
    body = json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]
    assert response_hash(body) == r["retained_hash"]
    assert sum(len(x["statistics"]) for x in body) == 76
    fid, _ = local_fixture(c, r, body)
    return fid, body


@pytest.mark.parametrize("boundary", ["before", "during", "after", "retry", "previous_batch"])
def test_genuine_publication_restart(market_connection, monkeypatch, boundary):
    c = market_connection
    fid, body = genuine(c)
    wire = LocalTransport(body)
    original = HistoricalIngestionService.publish_completed_statistics
    execute = SchedulerCursor.execute

    def interrupted(self, fixture_id):
        if boundary in {"after", "previous_batch"}:
            original(self, fixture_id)
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")

    def inside_batch(self, query, params=None, **kwargs):
        result = execute(self, query, params, **kwargs)
        if str(query).startswith("INSERT INTO historical_evidence_availability"):
            raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")
        return result

    with monkeypatch.context() as patch:
        if boundary == "during":
            patch.setattr(SchedulerCursor, "execute", inside_batch)
        else:
            patch.setattr(HistoricalIngestionService, "publish_completed_statistics", interrupted)
        with pytest.raises(SchedulerYield):
            service(c, wire)
    del c.football_budget
    assert counts(c, fid) == (76, 76 if boundary in {"after", "previous_batch"} else 0)
    observed = c.execute(
        "SELECT id,observed_at,content_hash FROM team_match_statistics "
        "WHERE fixture_id=%s ORDER BY id LIMIT 128",
        (fid,),
    ).fetchall()
    cutoff = datetime.now(UTC)
    if boundary == "retry":
        c.execute(
            "UPDATE process_statistics_work SET state='RETRY',reason='INTERRUPTED',"
            "retry_after=clock_timestamp()+interval '6 hours' WHERE fixture_id=%s",
            (fid,),
        )
        assert service(c, wire)[0]["state"] == "NO_WORK"
        c.execute(
            "UPDATE process_statistics_work SET retry_after=clock_timestamp() WHERE fixture_id=%s",
            (fid,),
        )
    if boundary == "retry":
        with monkeypatch.context() as patch:
            patch.setattr(HistoricalIngestionService, "publish_completed_statistics", interrupted)
            with pytest.raises(SchedulerYield):
                service(c, wire)
        assert counts(c, fid) == (76, 0)
        assert len(wire.requests) == 1
    result, _ = service(c, wire)
    assert result["outcomes"][0]["publication_resumed"]
    assert result["outcomes"][0]["state"] == "COMPLETE"
    assert counts(c, fid) == (76, 76)
    assert len(wire.requests) == 1
    assert c.execute(
        "SELECT state,attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone() == ("COMPLETE", 1)
    assert (
        observed
        == c.execute(
            "SELECT id,observed_at,content_hash FROM team_match_statistics "
            "WHERE fixture_id=%s ORDER BY id LIMIT 128",
            (fid,),
        ).fetchall()
    )
    if boundary not in {"after", "previous_batch"}:
        assert (
            c.execute(
                "SELECT min(model_available_at) FROM historical_evidence_availability "
                "WHERE fixture_id=%s AND source_domain='TEAM_STATS' LIMIT 1",
                (fid,),
            ).fetchone()[0]
            >= cutoff
        )
    assert service(c, wire)[0]["state"] == "NO_WORK"
    assert len(wire.requests) == 1
    assert c.football_budget["bytes"] <= 750000


def test_resume_flows_to_feature_shadow_and_decision(market_connection, monkeypatch):
    import time
    from datetime import timedelta
    from uuid import uuid4

    from test_football_scheduler_database import bind, match
    from test_registry_database import model_artifact

    from elevenvector_quantitative import football_scheduler as scheduler
    from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
    from elevenvector_quantitative.operational_features import operational_engine
    from elevenvector_quantitative.registry import ArtifactStatus, RegistryService

    c = market_connection
    fid, body = genuine(c)
    original = HistoricalIngestionService.publish_completed_statistics
    with monkeypatch.context() as patch:

        def stop(self, fixture_id):
            raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")

        patch.setattr(HistoricalIngestionService, "publish_completed_statistics", stop)
        with pytest.raises(SchedulerYield):
            service(c, LocalTransport(body))
    assert service(c, LocalTransport(None))[0]["outcomes"][0]["publication_resumed"]
    assert counts(c, fid) == (76, 76)
    future = match("future-" + uuid4().hex, datetime.now(UTC) + timedelta(hours=24))
    future["homeTeam"], future["awayTeam"] = body[0]["team"], body[1]["team"]
    target = persist_highlightly_fixture(c, future)
    bind(c, target)
    comp, home, away = c.execute(
        "SELECT s.competition_id,f.home_team_id,f.away_team_id FROM fixtures f "
        "JOIN competition_seasons s ON s.id=f.competition_season_id WHERE f.id=%s LIMIT 1",
        (target,),
    ).fetchone()
    artifact = model_artifact(
        comp,
        home,
        away,
        status=ArtifactStatus.SHADOW_ELIGIBLE,
        report_id=uuid4().hex,
        fingerprint=uuid4().hex,
    )
    RegistryService(c).register_model_artifact(artifact)
    monkeypatch.setattr(scheduler, "B3_HASH", artifact.artifact_hash)
    # Isolated compatible artifact only; Production B3 certification is unchanged.
    del c.football_budget
    available = operational_engine(c).evidence.statistic_values((fid,), datetime.now(UTC))
    assert available
    result = scheduler.materialize(c, datetime.now(UTC), "a" * 40, time.monotonic() + 30)
    assert any(
        x["fixture_id"] == str(target) and x["state"] == "B3_SHADOW_CAPTURED" for x in result
    )
    decisions = scheduler.materialize_decisions(c, datetime.now(UTC))
    assert decisions["snapshots_inserted"] == 3
    assert c.execute("SELECT count(*) FROM champion_assignments LIMIT 1").fetchone()[0] == 0
    assert (
        c.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s "
            "AND state='PASS_DATA' LIMIT 1",
            (target,),
        ).fetchone()[0]
        == 3
    )
    assert original is HistoricalIngestionService.publish_completed_statistics


def test_concurrent_scheduler_cannot_enter_publication(market_connection):
    import psycopg

    from elevenvector_quantitative import football_scheduler as scheduler

    c = market_connection
    fid, _ = genuine(c)
    c.execute("SELECT pg_advisory_lock(hashtext(%s)) LIMIT 1", (scheduler.LOCK,))
    try:
        with psycopg.connect(c.info.dsn, autocommit=True) as other:
            result = scheduler.run_football_scheduler(other, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
            assert result["state"] == "SKIPPED_RUN_IN_PROGRESS"
            assert result["provider_calls"] == 0
        assert counts(c, fid) == (0, 0)
    finally:
        c.execute("SELECT pg_advisory_unlock(hashtext(%s)) LIMIT 1", (scheduler.LOCK,))


def test_partial_fixture_batch_commits_and_resumes(market_connection, monkeypatch):
    c = market_connection
    fid, body = genuine(c)
    original = HistoricalIngestionService.publish_completed_statistics
    with monkeypatch.context() as patch:

        def after(self, fixture_id):
            original(self, fixture_id)
            raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")

        patch.setattr(HistoricalIngestionService, "publish_completed_statistics", after)
        with pytest.raises(SchedulerYield):
            service(c, LocalTransport(body))
    old_availability = c.execute(
        "SELECT source_record_id,model_available_at FROM historical_evidence_availability "
        "WHERE fixture_id=%s AND source_domain='TEAM_STATS' "
        "ORDER BY source_record_id LIMIT 128",
        (fid,),
    ).fetchall()
    rows = json.loads(Path(os.environ["ELEVENVECTOR_RECOVERY_REPLAY_PATH"]).read_text())
    row = next(x for x in rows if x["provider_match_id"] == "1362918983")
    second_body = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
    assert response_hash(second_body) == row["retained_hash"]
    second, _ = local_fixture(c, row, second_body)
    wire = LocalTransport(second_body)
    with monkeypatch.context() as patch:

        def before_second(self, fixture_id):
            if fixture_id == second:
                raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")
            return original(self, fixture_id)

        patch.setattr(HistoricalIngestionService, "publish_completed_statistics", before_second)
        with pytest.raises(SchedulerYield):
            service(c, wire)
    assert counts(c, fid) == (76, 76)
    assert counts(c, second) == (76, 0)
    service(c, wire)
    assert counts(c, second) == (76, 76)
    assert len(wire.requests) == 1
    assert (
        old_availability
        == c.execute(
            "SELECT source_record_id,model_available_at FROM historical_evidence_availability "
            "WHERE fixture_id=%s AND source_domain='TEAM_STATS' "
            "ORDER BY source_record_id LIMIT 128",
            (fid,),
        ).fetchall()
    )


@pytest.mark.parametrize("budget", ["bytes", "runtime"])
def test_resume_refuses_without_mutating_attempt(market_connection, monkeypatch, budget):
    from elevenvector_quantitative import football_scheduler as scheduler
    from elevenvector_quantitative.process_statistics import acquire_process_statistics
    from elevenvector_quantitative.scheduler_budget import start_budget

    c = market_connection
    fid, body = genuine(c)
    with monkeypatch.context() as patch:

        def stop(self, fixture_id):
            raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")

        patch.setattr(HistoricalIngestionService, "publish_completed_statistics", stop)
        with pytest.raises(SchedulerYield):
            service(c, LocalTransport(body))
    start_budget(c, 45, clock=lambda: 0)
    if budget == "bytes":
        c.football_budget["bytes"] = 650000
    else:
        c.football_budget["clock"] = lambda: 42
    wire = LocalTransport(None)
    network = scheduler.GovernedTransport(wire, c, 45)
    with pytest.raises(SchedulerYield):
        acquire_process_statistics(c, {}, transport=network)
    del c.football_budget
    assert counts(c, fid) == (76, 0)
    assert not wire.requests
    assert c.execute(
        "SELECT state,attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone() == ("IN_FLIGHT", 1)


def test_genuine_response_under_network_round_trip_budget(market_connection, monkeypatch):
    import time

    c = market_connection
    fid, body = genuine(c)
    clock = [time.monotonic()]
    started = clock[0]
    execute = SchedulerCursor.execute
    publication_inserts = []

    def network_latency(self, query, params=None, **kwargs):
        # Deterministic hosted-DB round-trip simulation, not a latency SLA.
        clock[0] += 0.12
        if str(query).startswith("INSERT INTO historical_evidence_availability"):
            publication_inserts.append(str(query))
        return execute(self, query, params, **kwargs)

    monkeypatch.setattr(SchedulerCursor, "execute", network_latency)
    result, network = service(c, LocalTransport(body), clock=lambda: clock[0])
    assert result["outcomes"][0]["state"] == "COMPLETE"
    assert counts(c, fid) == (76, 76)
    assert len(publication_inserts) == 1
    assert clock[0] - started <= 45
    assert len(network.calls) == 1
    assert c.football_budget["bytes"] <= 750000
    print("BOUNDED_PUBLICATION", clock[0] - started, c.football_budget["bytes"])
