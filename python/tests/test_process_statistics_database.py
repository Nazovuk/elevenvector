"""M14.2 forward, durable, cutoff-safe statistics on disposable PostgreSQL 17."""

import json
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_football_scheduler_database import bind, match
from test_football_scheduler_database import market_connection as database_connection

from elevenvector_quantitative import football_scheduler as s
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.features import PredictionStage
from elevenvector_quantitative.ingestion import HistoricalIngestionService
from elevenvector_quantitative.operational_features import operational_engine
from elevenvector_quantitative.process_statistics import (
    acquire_process_statistics,
    validate_statistics,
)
from elevenvector_quantitative.scheduler_budget import SchedulerYield, start_budget

pytestmark = pytest.mark.database
market_connection = database_connection


def completed(c, *, index=0, teams=None, historical=False):
    prefix = "statistics-" + uuid4().hex
    now = datetime.now(UTC)
    m = match(
        prefix,
        now - timedelta(days=3),
        home=teams[0] if teams else None,
        away=teams[1] if teams else None,
    )
    m["id"] = str(900000000 + index)
    fid = persist_highlightly_fixture(c, m)
    bind(c, fid)
    if not historical:
        # Model an existing unfinished fixture at activation, then its REAL
        # completion transition. This timestamp is disposable qualification only.
        c.execute(
            "UPDATE fixtures SET created_at=(SELECT activated_at FROM "
            "process_statistics_activation WHERE policy_version='process-statistics-v1') "
            "-interval '1 minute' WHERE id=%s",
            (fid,),
        )
    c.execute(
        "UPDATE provider_entity_mappings SET mapping_state='VERIFIED' "
        "WHERE fixture_id=%s OR team_id IN (SELECT home_team_id FROM fixtures WHERE id=%s "
        "UNION SELECT away_team_id FROM fixtures WHERE id=%s)",
        (fid, fid, fid),
    )
    m["state"]["description"] = "Finished"
    HistoricalIngestionService(c).ingest_completed_result(
        fixture_id=fid, provider="highlightly", match=m, observed_at=now
    )
    return fid, m


def payload(m, *, partial=False):
    return [
        {
            "team": {"id": m[key]["id"]},
            "statistics": [
                {"name": "Shots on target", "value": 5},
                {"name": "Possession", "value": "52%"},
                *([] if partial else [{"name": "Key passes", "value": 9}]),
            ],
        }
        for key in ("homeTeam", "awayTeam")
    ]


class LocalTransport:
    def __init__(self, body, *, status=200, failure=False):
        self.body, self.status, self.failure = body, status, failure
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        if self.failure:
            raise TimeoutError("disposable timeout")
        return TransportResponse(
            self.status,
            {"content-type": "application/json"},
            self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode(),
        )


def service(c, wire, *, clock=time.monotonic):
    start_budget(c, clock() + 45, clock=clock)
    network = s.GovernedTransport(wire, c, clock() + 40)
    result = acquire_process_statistics(c, {"HIGHLIGHTLY_API_KEY": "disposable"}, transport=network)
    return result, network


@pytest.mark.parametrize("identity", ["unverified", "missing", "invalid", "zero"])
def test_forward_boundary_no_backfill_and_missing_identity(market_connection, identity):
    c = market_connection
    assert service(c, LocalTransport([]))[0]["state"] == "NO_WORK"
    old, _ = completed(c, historical=True)
    assert (
        c.execute(
            "SELECT fixture_id FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (old,)
        ).fetchone()
        is None
    )
    fid, _ = completed(c, index=1)
    if identity == "unverified":
        c.execute(
            "UPDATE provider_entity_mappings SET mapping_state='AUTO_PROVISIONAL' "
            "WHERE fixture_id=%s",
            (fid,),
        )
    elif identity == "missing":
        c.execute(
            "UPDATE provider_entity_mappings SET valid_to=clock_timestamp() WHERE fixture_id=%s",
            (fid,),
        )
    else:
        c.execute(
            "UPDATE provider_entity_mappings SET provider_entity_id=%s WHERE fixture_id=%s",
            ("0" if identity == "zero" else "invalid-provider-id", fid),
        )
    wire = LocalTransport([])
    result, _ = service(c, wire)
    assert result["outcomes"][0]["state"] == "IDENTITY_NOT_VERIFIED"
    assert not wire.requests
    assert c.execute(
        "SELECT attempts,state FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone() == (0, "RETRY")


@pytest.mark.parametrize(
    ("body", "status", "failure", "expected", "work_state"),
    [
        ([], 200, False, "EMPTY", "RETRY"),
        (b"", 200, False, "EMPTY", "RETRY"),
        ([], 404, False, "NOT_FOUND", "RETRY"),
        (b"{bad", 200, False, "INVALID_SCHEMA", "TERMINAL"),
        ({"unexpected": 1}, 200, False, "INVALID_SCHEMA", "TERMINAL"),
        ([], 200, True, "TRANSPORT_FAILURE", "RETRY"),
        ([], 401, False, "TERMINAL_PROVIDER_FAILURE", "TERMINAL"),
    ],
)
def test_governed_negative_outcomes(market_connection, body, status, failure, expected, work_state):
    c = market_connection
    fid, _ = completed(c)
    result, _ = service(c, LocalTransport(body, status=status, failure=failure))
    assert result["outcomes"][0]["state"] == expected
    assert c.execute(
        "SELECT state,attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone() == (work_state, 1)
    assert (
        c.execute(
            "SELECT count(*) FROM team_match_statistics WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == 0
    )


def test_complete_cutoff_feq_and_immutable_evidence(market_connection):
    c = market_connection
    teams = ("home-" + uuid4().hex, "away-" + uuid4().hex)
    records = [completed(c, index=i, teams=teams) for i in range(3)]
    future = match(
        "future-" + uuid4().hex,
        datetime.now(UTC) + timedelta(hours=24),
        home=teams[0],
        away=teams[1],
    )
    future["id"] = "900000100"
    target = persist_highlightly_fixture(c, future)
    cutoff = datetime.now(UTC)
    engine = operational_engine(c)
    old = engine.build_snapshot(
        fixture_id=target, prediction_timestamp=cutoff, prediction_stage=PredictionStage.EARLY
    )
    engine.persist(old)
    old_hash = old.content_hash
    for _ in range(1):
        result, _ = service(c, LocalTransport(payload(records[0][1])))
        assert any(row["state"] == "COMPLETE" for row in result["outcomes"])
    availability = c.execute(
        "SELECT min(a.model_available_at),min(t.observed_at),count(*) "
        "FROM team_match_statistics t JOIN historical_evidence_availability a "
        "ON a.source_record_id=t.id "
        "WHERE a.availability_basis='DURABLE_STATISTICS_ACQUISITION' LIMIT 1"
    ).fetchone()
    assert availability[0] >= availability[1] and availability[0] > cutoff
    assert (
        operational_engine(c)
        .build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
        .content_hash
        == old_hash
    )
    new = operational_engine(c).build_snapshot(
        fixture_id=target, prediction_timestamp=datetime.now(UTC)
    )
    assert new.feq_inputs != old.feq_inputs
    assert new.features["home"]["process.shots_on_target_for"].value is not None
    assert new.features["home"]["process.possession_share"].value == pytest.approx(0.52)
    operational_engine(c).persist(new)
    assert (
        c.execute(
            "SELECT content_hash FROM feature_snapshots WHERE fixture_id=%s "
            "ORDER BY prediction_timestamp LIMIT 1",
            (target,),
        ).fetchone()[0]
        == old_hash
    )
    before = c.execute("SELECT count(*) FROM team_match_statistics LIMIT 1").fetchone()[0]
    wire = LocalTransport(payload(records[0][1]))
    assert service(c, wire)[0]["state"] == "NO_WORK"
    assert not wire.requests
    assert c.execute("SELECT count(*) FROM team_match_statistics LIMIT 1").fetchone()[0] == before


def test_partial_retry_cooldown_limit_and_restart(market_connection):
    c = market_connection
    fid, m = completed(c)
    wire = LocalTransport(payload(m, partial=True))
    first, _ = service(c, wire)
    assert first["outcomes"][0]["state"] == "PARTIAL"
    assert service(c, wire)[0]["state"] == "NO_WORK"
    for _ in range(2):
        c.execute(
            "UPDATE process_statistics_work SET retry_after=clock_timestamp() WHERE fixture_id=%s",
            (fid,),
        )
        service(c, wire)
    assert len(wire.requests) == 1  # retained identical response reused, no refetch
    assert c.execute(
        "SELECT state,attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone() == ("TERMINAL", 3)
    assert (
        c.execute(
            "SELECT count(*) FROM team_match_statistics WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == 4
    )
    second, _ = completed(c, index=1)
    c.execute(
        "UPDATE process_statistics_work SET state='IN_FLIGHT',attempts=1 WHERE fixture_id=%s",
        (second,),
    )
    c.execute(
        "INSERT INTO process_statistics_attempts(fixture_id,attempt_number,"
        "provider_match_id,request_identity) "
        "VALUES(%s,1,'900000001','interrupted')",
        (second,),
    )
    assert service(c, wire)[0]["state"] == "NO_WORK"
    assert c.execute(
        "SELECT state,reason FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (second,)
    ).fetchone() == ("RETRY", "INTERRUPTED")


@pytest.mark.parametrize("resource", ["bytes", "runtime", "calls", "quota"])
def test_pre_send_resource_refusal(market_connection, resource):
    c = market_connection
    fid, _ = completed(c)
    start_budget(c, 45, clock=lambda: 0)
    wire = LocalTransport([])
    network = s.GovernedTransport(wire, c, 40)
    if resource == "bytes":
        c.football_budget["bytes"] = 600000
    elif resource == "runtime":
        c.football_budget["clock"] = lambda: 40
    elif resource == "calls":
        network.calls = [{}] * 4
    else:
        c.execute(
            "INSERT INTO usage_ledger(provider,reason,cache_status,actual_units,approval_mode) "
            "VALUES ('highlightly','quota','MISS',80,'FREE_ONLY')"
        )
    if resource == "quota":
        assert (
            acquire_process_statistics(c, {"HIGHLIGHTLY_API_KEY": "disposable"}, transport=network)[
                "state"
            ]
            == "QUOTA_DEFERRED"
        )
    else:
        with pytest.raises(SchedulerYield):
            acquire_process_statistics(c, {"HIGHLIGHTLY_API_KEY": "disposable"}, transport=network)
    assert not wire.requests
    assert (
        c.execute(
            "SELECT attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == 0
    )


def test_validation_rejects_other_teams_and_preserves_missing():
    m = {"homeTeam": {"id": "h"}, "awayTeam": {"id": "a"}}
    assert validate_statistics(payload(m), {"h": 1, "a": 2})[0] == "COMPLETE"
    assert validate_statistics(payload(m, partial=True), {"h": 1, "a": 2})[0] == "PARTIAL"
    assert validate_statistics(payload(m), {"x": 1, "a": 2})[0] == "INVALID_SCHEMA"
    assert validate_statistics(payload(m), {"h": 1, "h-alias": 1, "a": 2})[0] == "COMPLETE"
    assert validate_statistics(payload(m), {"h": 1, "a": 1})[0] == "INVALID_SCHEMA"
    invalid = payload(m)
    invalid[0]["statistics"][0]["value"] = False
    assert validate_statistics(invalid, {"h": 1, "a": 2})[0] == "INVALID_SCHEMA"


def test_production_shaped_104_completions_preserve_other_phases(market_connection, monkeypatch):
    from test_market_phase_admission_database import LocalQuotes, prepare

    c = market_connection
    target = prepare(c, monkeypatch, dense=True)
    lifecycle = match("lifecycle-" + uuid4().hex, datetime.now(UTC) - timedelta(hours=6))
    lifecycle["id"] = "899999999"
    lifecycle_id = persist_highlightly_fixture(c, lifecycle)
    c.execute(
        "UPDATE fixtures SET created_at=(SELECT activated_at FROM "
        "process_statistics_activation WHERE policy_version='process-statistics-v1') "
        "-interval '1 minute' WHERE id=%s",
        (lifecycle_id,),
    )
    c.execute(
        "UPDATE provider_entity_mappings SET mapping_state='VERIFIED' WHERE fixture_id=%s",
        (lifecycle_id,),
    )
    lifecycle["state"]["description"] = "Finished"
    pool = uuid4().hex
    for i in range(104):
        completed(c, index=i, teams=(f"{pool}-{i % 10}", f"{pool}-{10 + i % 10}"))
    quotes = LocalQuotes(c, target)

    class Combined:
        def send(self, request):
            if "soccer.highlightly.net/matches" in request.url:
                return TransportResponse(
                    200,
                    {},
                    json.dumps(
                        {
                            "data": [lifecycle],
                            "pagination": {"totalCount": 1, "offset": 0, "limit": 100},
                        }
                    ).encode(),
                )
            if "/statistics/" not in request.url:
                return quotes.send(request)
            provider_id = request.url.rsplit("/", 1)[-1]
            rows = c.execute(
                "SELECT t.provider_entity_id FROM provider_entity_mappings f "
                "JOIN fixtures x ON x.id=f.fixture_id JOIN provider_entity_mappings t "
                "ON t.team_id IN (x.home_team_id,x.away_team_id) "
                "WHERE f.provider='highlightly' AND f.entity_type='FIXTURE' "
                "AND f.provider_entity_id=%s AND t.entity_type='TEAM' "
                "AND t.provider='highlightly' AND t.valid_to IS NULL LIMIT 2",
                (provider_id,),
            ).fetchall()
            body = payload({"homeTeam": {"id": rows[0][0]}, "awayTeam": {"id": rows[1][0]}})
            return TransportResponse(200, {}, json.dumps(body).encode())

    results = []
    durations = []
    reserves = []
    first_statistics = None
    for cycle in range(1, 9):
        started = time.monotonic()
        result = s.run_football_scheduler(
            c,
            {
                "ELEVENVECTOR_CODE_COMMIT": "a" * 40,
                "HIGHLIGHTLY_API_KEY": "disposable",
                "ODDS_API_IO_KEY": "disposable",
            },
            trigger_source="QSTASH_SCHEDULE_CLAIMED",
            transport=Combined(),
        )
        durations.append(time.monotonic() - started)
        reserves.append(100 - s.shared_daily_usage(c, datetime.now(UTC)))
        assert durations[-1] <= 45 and reserves[-1] >= 20
        assert result["state"] != "FAILED", result
        results.append(result)
        assert result["application_bytes"] <= 750000
        assert len(result["provider_calls"]) <= 4
        assert result["phases"].get("near", {}).get("pages", 0) == 0
        assert result["phases"].get("far", {}).get("pages", 0) == 0
        completed_count = c.execute(
            "SELECT count(*) FROM process_statistics_work WHERE state='COMPLETE' LIMIT 1"
        ).fetchone()[0]
        if completed_count and first_statistics is None:
            first_statistics = cycle
    assert any(x["phases"].get("lifecycle", {}).get("new_results", 0) > 0 for x in results)
    assert (
        c.execute(
            "SELECT result_finality FROM fixture_current_results WHERE fixture_id=%s LIMIT 1",
            (lifecycle_id,),
        ).fetchone()[0]
        == "FINAL"
    )
    assert first_statistics is not None and first_statistics <= 8
    assert completed_count >= 4
    assert any(x.get("feature_service", {}).get("first_feature_services", 0) >= 4 for x in results)
    assert any(
        x.get("feature_service", {}).get("first_feature_services", 0) > 0 for x in results[-4:]
    )
    assert any(x["phases"].get("decision", {}).get("fixtures_attempted", 0) == 16 for x in results)
    assert (
        c.execute(
            "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s LIMIT 1", (target,)
        ).fetchone()[0]
        == 1
    )
    assert (
        c.execute("SELECT status FROM weekly_fixture_bulletins LIMIT 1").fetchone()[0] == "COMPLETE"
    )
    print(
        "CAPACITY",
        json.dumps(
            {
                "cycles": len(results),
                "first_statistics": first_statistics,
                "complete": completed_count,
                "maximum_bytes": max(x["application_bytes"] for x in results),
                "maximum_calls": max(len(x["provider_calls"]) for x in results),
                "maximum_runtime": max(durations),
                "minimum_runtime_headroom": 45 - max(durations),
                "minimum_reserve": min(reserves),
                "statistics_attempts_per_run": [
                    x.get("statistics_service", {}).get("provider_attempts", 0) for x in results
                ],
                "sequence": [
                    {
                        "phases": list(x["phases"]),
                        "statistics": x["phases"].get("statistics"),
                        "features": x.get("feature_service", {}).get("first_feature_services"),
                        "decisions": x["phases"].get("decision", {}).get("fixtures_attempted"),
                        "bytes": x["application_bytes"],
                        "fairness": x["fairness"],
                    }
                    for x in results
                ],
            },
            default=str,
        ),
    )


def test_migration_boundary_checksum_and_legacy_preservation(monkeypatch):
    import psycopg
    from test_scheduler_decision_materialization_database import (
        disposable_database,
        migration_module,
    )

    from elevenvector_quantitative.competition_universe import sync_registry
    from elevenvector_quantitative.scheduler_budget import SchedulerCursor

    module = migration_module()
    paths = module.migration_files()
    with disposable_database("statistics_boundary_") as url:
        with monkeypatch.context() as patch:
            patch.setattr(module, "migration_files", lambda: paths[:-1])
            module.apply_migrations(url)
        with psycopg.connect(url, autocommit=True, cursor_factory=SchedulerCursor) as c:
            sync_registry(c)
            old, m = completed(c, historical=True)
            HistoricalIngestionService(c).ingest_completed_statistics(
                fixture_id=old,
                provider="highlightly",
                provider_fixture_id=m["id"],
                statistics_payload=payload(m),
                observed_at=datetime.now(UTC),
            )
            before = c.execute(
                "SELECT id,model_available_at,availability_basis FROM "
                "historical_evidence_availability ORDER BY id LIMIT 10"
            ).fetchall()
            module.apply_migrations(url)
            module.apply_migrations(url)
            c.execute("UPDATE fixtures SET fixture_status='SCHEDULED' WHERE id=%s", (old,))
            c.execute("UPDATE fixtures SET fixture_status='COMPLETED' WHERE id=%s", (old,))
            assert (
                c.execute("SELECT fixture_id FROM process_statistics_work LIMIT 1").fetchone()
                is None
            )
            assert (
                before
                == c.execute(
                    "SELECT id,model_available_at,availability_basis FROM "
                    "historical_evidence_availability ORDER BY id LIMIT 10"
                ).fetchall()
            )
            expected = module.checksum(paths[-1])
            assert (
                c.execute(
                    "SELECT checksum FROM schema_migrations WHERE version=%s LIMIT 1",
                    (paths[-1].name,),
                ).fetchone()[0]
                == expected
            )


@pytest.mark.parametrize("pointer", ["expired", "missing", "repeat_missing"])
def test_crash_after_retention_resumes_without_refetch(market_connection, monkeypatch, pointer):
    c = market_connection
    fid, m = completed(c)
    original = HistoricalIngestionService.ingest_completed_statistics

    def crash(*args, **kwargs):
        raise RuntimeError("disposable crash after durable retention")

    wire = LocalTransport(payload(m))
    monkeypatch.setattr(HistoricalIngestionService, "ingest_completed_statistics", crash)
    with pytest.raises(RuntimeError, match="disposable crash"):
        service(c, wire)
    monkeypatch.setattr(HistoricalIngestionService, "ingest_completed_statistics", original)
    assert (
        c.execute(
            "SELECT state FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == "IN_FLIGHT"
    )
    assert service(c, wire)[0]["state"] == "NO_WORK"
    c.execute(
        "UPDATE process_statistics_work SET retry_after=clock_timestamp() WHERE fixture_id=%s",
        (fid,),
    )
    if pointer == "expired":
        c.execute("UPDATE provider_response_cache SET expires_at=observed_at")
    else:
        c.execute("DELETE FROM provider_response_cache")
    if pointer == "repeat_missing":
        monkeypatch.setattr(HistoricalIngestionService, "ingest_completed_statistics", crash)
        with pytest.raises(RuntimeError, match="disposable crash"):
            service(c, wire)
        monkeypatch.setattr(HistoricalIngestionService, "ingest_completed_statistics", original)
        service(c, wire)
        c.execute(
            "UPDATE process_statistics_work SET retry_after=clock_timestamp() WHERE fixture_id=%s",
            (fid,),
        )
    resumed, _ = service(c, wire)
    assert resumed["outcomes"][0]["state"] == "COMPLETE"
    assert len(wire.requests) == 1
    assert resumed["outcomes"][0]["quota_charge"] == 0
    assert (
        c.execute(
            "SELECT count(*) FROM team_match_statistics WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == 6
    )


@pytest.mark.parametrize("encoding", ["identity", "gzip", "oversized", "unsupported"])
def test_statistics_bounded_entity_diagnostics(market_connection, encoding):
    import gzip

    c = market_connection
    _, m = completed(c)

    class Entity:
        def send(self, request):
            assert request.response_byte_limit == 16384
            body = json.dumps(payload(m)).encode()
            if encoding == "oversized":
                body = gzip.compress(b" " * 200000)
            elif encoding == "gzip":
                body = gzip.compress(body)
            return TransportResponse(
                200, {"Content-Encoding": "gzip" if encoding == "oversized" else encoding}, body
            )

    result, network = service(c, Entity())
    outcome = result["outcomes"][0]
    assert len(network.calls) == 1
    assert c.football_budget["bytes"] <= 750000
    assert outcome["state"] == (
        "COMPLETE" if encoding in {"identity", "gzip"} else "INVALID_SCHEMA"
    )
    diagnostic = outcome["diagnostics"]
    assert diagnostic["response_bytes"] > 0
    if encoding in {"identity", "gzip"}:
        assert diagnostic["parser_status"] == "JSON_PARSED"
        assert diagnostic["decoded_response_bytes"] > 0
    else:
        assert diagnostic["parser_status"] == "PARSE_ERROR"


def test_unpublished_durable_rows_are_cutoff_ineligible(market_connection, monkeypatch):
    c = market_connection
    fid, m = completed(c)
    original = HistoricalIngestionService.publish_completed_statistics

    def crash(*args, **kwargs):
        raise RuntimeError("disposable crash before availability publication")

    monkeypatch.setattr(HistoricalIngestionService, "publish_completed_statistics", crash)
    wire = LocalTransport(payload(m))
    with pytest.raises(RuntimeError, match="before availability"):
        service(c, wire)
    assert (
        c.execute(
            "SELECT count(*) FROM team_match_statistics WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == 6
    )
    cutoff = datetime.now(UTC)
    assert operational_engine(c).evidence.statistic_values((fid,), cutoff) == {}
    from elevenvector_quantitative.features import CutoffSafeEvidenceStore

    assert CutoffSafeEvidenceStore(c).statistic_values((fid,), cutoff) == {}
    monkeypatch.setattr(HistoricalIngestionService, "publish_completed_statistics", original)
    service(c, wire)
    c.execute(
        "UPDATE process_statistics_work SET retry_after=clock_timestamp() WHERE fixture_id=%s",
        (fid,),
    )
    service(c, wire)
    assert len(wire.requests) == 1
    assert operational_engine(c).evidence.statistic_values((fid,), cutoff) == {}
    assert len(operational_engine(c).evidence.statistic_values((fid,), datetime.now(UTC))) == 6


def test_daily_statistics_cap_preserves_other_provider_capacity(market_connection):
    c = market_connection
    fid, _ = completed(c)
    c.execute(
        "INSERT INTO provider_requests(provider,endpoint,operation,"
        "request_fingerprint,result_state) "
        "SELECT 'highlightly','/statistics/1','statistics','quota-'||i,'SUCCEEDED' "
        "FROM generate_series(1,60) i"
    )
    wire = LocalTransport([])
    result, _ = service(c, wire)
    assert result["state"] == "QUOTA_DEFERRED"
    assert not wire.requests
    assert s.shared_daily_usage(c, datetime.now(UTC)) == 60
    assert (
        c.execute(
            "SELECT attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == 0
    )


def test_feature_local_resource_refusal_keeps_fairness_debt(market_connection, monkeypatch):
    from test_market_phase_admission_database import closed_resume

    c = market_connection
    closed_resume(c)

    def refused(connection, *args):
        connection.football_feature_receipt = {
            "executed": 0,
            "defer_reasons": {"APPLICATION_BUDGET_CONTINUATION": 8},
        }
        connection.football_next_fixture = "pending-first-feature"
        return []

    monkeypatch.setattr(s, "materialize", refused)
    first = s.run_football_scheduler(c, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
    assert first["state"] != "FAILED"
    assert any(row["phase"] == "features" for row in first["fairness"]["owed_after"])

    def serviced(connection, *args):
        connection.football_feature_receipt = {"executed": 1, "defer_reasons": {}}
        connection.football_next_fixture = None
        return [{"state": "FEATURE_READY"}]

    monkeypatch.setattr(s, "materialize", serviced)
    second = s.run_football_scheduler(c, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
    assert second["state"] != "FAILED"
    assert second["fairness"]["starting_phase"] == "features"
    assert all(row["phase"] != "features" for row in second["fairness"]["owed_after"])


@pytest.mark.parametrize(
    ("date", "expected"),
    [
        ((2026, 3, 29), "2026-03-29T06:30:00+00:00"),
        ((2026, 10, 25), "2026-10-25T05:30:00+00:00"),
    ],
)
def test_retry_cooldown_is_elapsed_utc_time_across_london_dst(date, expected):
    from zoneinfo import ZoneInfo

    from elevenvector_quantitative.process_statistics import retry_at

    before = datetime(*date, 0, 30, tzinfo=ZoneInfo("Europe/London"))
    after = retry_at(before)
    assert after.isoformat() == expected
    assert after - before.astimezone(UTC) == timedelta(hours=6)


def test_statistics_terminal_provider_error_preserves_stop_loss(market_connection):
    c = market_connection
    completed(c, index=0)
    completed(c, index=1)
    wire = LocalTransport([], status=401)
    result, network = service(c, wire)
    assert len(wire.requests) == 1 and network.stopped
    assert result["outcomes"][0]["state"] == "TERMINAL_PROVIDER_FAILURE"
    assert (
        c.execute(
            "SELECT count(*) FROM process_statistics_work WHERE state='PENDING' LIMIT 1"
        ).fetchone()[0]
        == 1
    )


def test_uncertain_sent_intent_preserves_quota_reserve_after_restart(market_connection):
    c = market_connection
    interrupted, _ = completed(c, index=0)
    candidate, _ = completed(c, index=1)
    c.execute(
        "UPDATE process_statistics_work SET state='IN_FLIGHT',attempts=1 WHERE fixture_id=%s",
        (interrupted,),
    )
    c.execute(
        "INSERT INTO process_statistics_attempts(fixture_id,attempt_number,"
        "provider_match_id,request_identity) "
        "VALUES(%s,1,'900000000','uncertain-sent-request')",
        (interrupted,),
    )
    c.execute(
        "INSERT INTO usage_ledger(provider,reason,cache_status,actual_units,approval_mode) "
        "VALUES('highlightly','quota','MISS',79,'FREE_ONLY')"
    )
    assert s.shared_daily_usage(c, datetime.now(UTC)) == 80
    wire = LocalTransport([])
    result, _ = service(c, wire)
    assert result["state"] == "QUOTA_DEFERRED" and not wire.requests
    assert (
        c.execute(
            "SELECT attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (candidate,)
        ).fetchone()[0]
        == 0
    )


def test_current_intent_reservation_allows_only_last_safe_unit(market_connection):
    c = market_connection
    _, m = completed(c)
    c.execute(
        "INSERT INTO usage_ledger(provider,reason,cache_status,actual_units,approval_mode) "
        "VALUES('highlightly','quota','MISS',79,'FREE_ONLY')"
    )
    wire = LocalTransport(payload(m))
    result, _ = service(c, wire)
    assert result["outcomes"][0]["state"] == "COMPLETE" and len(wire.requests) == 1
    assert s.shared_daily_usage(c, datetime.now(UTC)) == 80


def test_uncertain_intent_spanning_utc_midnight_remains_debited(market_connection):
    c = market_connection
    fid, _ = completed(c)
    c.execute(
        "INSERT INTO process_statistics_attempts(fixture_id,attempt_number,provider_match_id,"
        "request_identity,started_at) VALUES(%s,1,'900000000','midnight-intent',"
        "date_trunc('day',clock_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' "
        "-interval '1 second')",
        (fid,),
    )
    assert s.shared_daily_usage(c, datetime.now(UTC)) == 1
