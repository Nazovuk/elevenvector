"""Durable scheduled market outcomes under real PostgreSQL transactions."""

import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from test_market_phase_admission_database import LocalQuotes, prepare, run
from test_market_phase_admission_database import market_connection as isolated_connection

from elevenvector_quantitative import football_scheduler as s
from elevenvector_quantitative.acquisition import TransportResponse

pytestmark = pytest.mark.database
market_connection = isolated_connection


class Responses(LocalQuotes):
    def __init__(self, c, target, mode):
        super().__init__(c, target)
        self.mode = mode

    def send(self, request):
        if self.mode == "transport":
            self.calls.append(request.url)
            raise TimeoutError("local test timeout")
        if "/events" in request.url and self.mode != "valid":
            self.calls.append(request.url)
            bodies = {
                "malformed": b"{",
                "schema": b'{"unexpected": []}',
                "empty": b"[]",
                "application": b'{"error":"local failure"}',
                "matching": json.dumps(
                    [
                        {
                            "id": "wrong",
                            "league": {"name": "Other"},
                            "home": "Other",
                            "away": "Else",
                            "date": self.kickoff.isoformat(),
                        }
                    ]
                ).encode(),
            }
            return TransportResponse(200, {"Content-Type": "application/json"}, bodies[self.mode])
        return super().send(request)


def test_failed_discovery_is_not_daily_completion(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    result = run(c, Responses(c, target, "malformed"))
    assert c.execute(
        "SELECT count(*) FROM football_market_attempts WHERE fixture_id=%s", (target,)
    ).fetchone() == (0,), result


def latest(c, target):
    return c.execute(
        "SELECT outcome,reason_code,retry_after,detail FROM football_market_attempt_outcomes "
        "WHERE fixture_id=%s ORDER BY attempt_date DESC,attempt_number DESC LIMIT 1",
        (target,),
    ).fetchone()


def acquire(c, transport, now):
    import time

    from elevenvector_quantitative.product_refresh import acquire_scheduled_shadow_markets
    from elevenvector_quantitative.scheduler_budget import start_budget

    start_budget(c, time.monotonic() + 40)
    c.football_budget["phase"] = "market"
    return acquire_scheduled_shadow_markets(
        c,
        {"ODDS_API_IO_KEY": "disposable-test"},
        as_of=now,
        artifact_hash=s.B3_HASH,
        transport=transport,
    )


@pytest.mark.parametrize(
    "mode,outcome,reason",
    [
        ("valid", "SUCCESS", "WILLIAM_HILL_SNAPSHOT_PERSISTED"),
        ("empty", "NO_QUOTE", "PROVIDER_EVENT_CATALOGUE_EMPTY"),
        ("malformed", "RETRYABLE_FAILURE", "RESPONSE_PARSE_FAILURE"),
        ("schema", "TERMINAL_PROVIDER_FAILURE", "RESPONSE_SCHEMA_MISMATCH"),
        ("application", "TERMINAL_PROVIDER_FAILURE", "PROVIDER_APPLICATION_ERROR"),
        ("matching", "MATCHING_FAILED", "PROVIDER_LEAGUE_MISMATCH"),
        ("transport", "RETRYABLE_FAILURE", "TRANSIENT_ERROR"),
    ],
)
def test_governed_outcomes_and_completion(market_connection, monkeypatch, mode, outcome, reason):
    c = market_connection
    target = prepare(c, monkeypatch)
    transport = Responses(c, target, mode)
    first = run(c, transport)
    assert first["state"] != "FAILED", first
    row = latest(c, target)
    assert row[:2] == (outcome, reason)
    assert len(transport.calls) == (2 if mode == "valid" else 1)
    assert c.execute(
        "SELECT count(*) FROM football_market_attempts WHERE fixture_id=%s", (target,)
    ).fetchone() == (int(outcome != "RETRYABLE_FAILURE"),)
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (int(mode == "valid"),)
    if mode == "valid":
        assert c.execute("SELECT count(*) FROM provider_response_versions LIMIT 1").fetchone() == (
            2,
        )
        probs = c.execute(
            "SELECT fair_probabilities FROM market_snapshots WHERE fixture_id=%s LIMIT 1", (target,)
        ).fetchone()[0]
        assert len(probs) == 3 and abs(sum(probs.values()) - 1) < 1e-9
    if mode == "malformed":
        diag = c.execute(
            "SELECT request_metadata->'response_diagnostics' FROM provider_requests "
            "WHERE provider='odds_api_io' LIMIT 1"
        ).fetchone()[0]
        assert diag["response_bytes"] == 1 and diag["content_type"] == "application/json"
        assert diag["parser_status"] == "PARSE_ERROR"
        assert diag["provider_status"] == "PARSE_ERROR"
        assert first["phases"]["market"]["durable_retry_obligation"]
    calls = len(transport.calls)
    again = run(c, transport)
    assert again["state"] != "FAILED", again
    assert len(transport.calls) == calls  # No hot retry, including terminal failures.


def test_retry_survives_restart_and_stops_after_daily_bound(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    now = datetime.now(UTC)
    transport = Responses(c, target, "malformed")
    origin = c.execute(
        "SELECT id FROM football_scheduler_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()[0]
    s.record_service_debt(c, "market", "APPLICATION_BUDGET_CONTINUATION", origin)
    first = run(c, transport)
    assert any(
        x["result"] == "DURABLE_RETRY_TRANSFER" for x in first["fairness"]["service_satisfied"]
    )
    assert latest(c, target)[0] == "RETRYABLE_FAILURE"
    with psycopg.connect(c.info.dsn, autocommit=True, cursor_factory=type(c.cursor())) as restarted:
        # Persisted obligation, rather than in-memory fairness, controls restart admission.
        second = acquire(
            restarted, Responses(restarted, target, "malformed"), now + timedelta(minutes=31)
        )
        assert second["outcomes"][0]["outcome"] == "TERMINAL_PROVIDER_FAILURE"
        assert latest(restarted, target)[1] == "MARKET_RETRY_LIMIT_REACHED"
        none = Responses(restarted, target, "valid")
        assert acquire(restarted, none, now + timedelta(days=1))["status"] == "NO_DUE_MARKET"
        assert not none.calls
    assert c.execute(
        "SELECT count(*) FROM football_market_attempt_outcomes WHERE fixture_id=%s", (target,)
    ).fetchone() == (2,)


def test_retry_can_complete_once_after_restart(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    now = datetime.now(UTC)
    acquire(c, Responses(c, target, "transport"), now)
    from elevenvector_quantitative.scheduler_budget import SchedulerCursor

    with psycopg.connect(c.info.dsn, autocommit=True, cursor_factory=SchedulerCursor) as restarted:
        good = Responses(restarted, target, "valid")
        result = acquire(restarted, good, now + timedelta(minutes=31))
        assert result["outcomes"][0]["outcome"] == "SUCCESS"
        call_count = len(good.calls)
        assert acquire(restarted, good, now + timedelta(minutes=32))["status"] == "NO_DUE_MARKET"
        assert len(good.calls) == call_count
        assert restarted.execute(
            "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone() == (1,)


def test_retention_failure_rolls_back_false_completion_and_recovers(market_connection, monkeypatch):
    from elevenvector_quantitative.persistence import PostgresAcquisitionStore

    c = market_connection
    target = prepare(c, monkeypatch)
    original = PostgresAcquisitionStore.put_cache

    def fail(self, entry):
        original(self, entry)  # Failure after both retained-version/cache writes.
        raise psycopg.errors.DiskFull("disposable retention failure")

    with monkeypatch.context() as m:
        m.setattr(PostgresAcquisitionStore, "put_cache", fail)
        with pytest.raises(psycopg.errors.DiskFull):
            acquire(c, Responses(c, target, "valid"), datetime.now(UTC))
    for table in (
        "football_market_attempts",
        "football_market_attempt_outcomes",
        "provider_response_versions",
        "provider_requests",
        "market_snapshots",
    ):
        assert c.execute(f"SELECT count(*) FROM {table} LIMIT 1").fetchone() == (0,)
    assert (
        acquire(c, Responses(c, target, "valid"), datetime.now(UTC))["outcomes"][0]["outcome"]
        == "SUCCESS"
    )


def test_outcome_persistence_failure_rolls_back_retained_quotes(market_connection, monkeypatch):
    from elevenvector_quantitative import product_refresh as p

    c = market_connection
    target = prepare(c, monkeypatch)

    def fail(*args):
        raise psycopg.errors.DiskFull("disposable outcome write failure")

    with monkeypatch.context() as m:
        m.setattr(p, "persist_market_outcome", fail)
        with pytest.raises(psycopg.errors.DiskFull):
            acquire(c, Responses(c, target, "valid"), datetime.now(UTC))
    for table in (
        "football_market_attempts",
        "football_market_attempt_outcomes",
        "provider_response_versions",
        "provider_requests",
        "market_quote_observations",
        "market_snapshots",
        "william_hill_evidence_observations",
    ):
        assert c.execute(f"SELECT count(*) FROM {table} LIMIT 1").fetchone() == (0,)


def test_matched_no_quote_keeps_daily_policy(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    transport = LocalQuotes(c, target, quotes=False)
    result = acquire(c, transport, datetime.now(UTC))
    assert result["outcomes"][0]["outcome"] == "NO_QUOTE"
    assert latest(c, target)[1] == "PROVIDER_EVENT_ABSENT"
    calls = len(transport.calls)
    assert (
        acquire(c, transport, datetime.now(UTC) + timedelta(minutes=31))["status"]
        == "NO_DUE_MARKET"
    )
    assert len(transport.calls) == calls


def test_schema_failure_does_not_erase_fairness_without_terminal_evidence(
    market_connection, monkeypatch
):
    c = market_connection
    target = prepare(c, monkeypatch)
    origin = c.execute(
        "SELECT id FROM football_scheduler_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()[0]
    s.record_service_debt(c, "market", "APPLICATION_BUDGET_CONTINUATION", origin)
    result = run(c, Responses(c, target, "schema"))
    assert latest(c, target)[0] == "TERMINAL_PROVIDER_FAILURE"
    assert not result["fairness"]["owed_after"]
    assert result["phases"]["market"]["outcomes"][0]["reason_code"] == "RESPONSE_SCHEMA_MISMATCH"


def test_crash_after_atomic_commit_is_not_reacquired(market_connection, monkeypatch):
    """A process exits before the scheduler receipt; committed outcomes recover it."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    c = market_connection
    target = prepare(c, monkeypatch)
    script = """
import os,sys,time,psycopg
from datetime import UTC,datetime
from test_market_phase_admission_database import LocalQuotes
from elevenvector_quantitative.product_refresh import acquire_scheduled_shadow_markets
from elevenvector_quantitative.scheduler_budget import SchedulerCursor,start_budget
from uuid import UUID
with psycopg.connect(sys.argv[1],autocommit=True,cursor_factory=SchedulerCursor) as c:
 start_budget(c,time.monotonic()+40);c.football_budget['phase']='market'
 fid=UUID(sys.argv[2]);t=LocalQuotes(c,fid)
 acquire_scheduled_shadow_markets(c,{'ODDS_API_IO_KEY':'disposable-test'},
   as_of=datetime.now(UTC),artifact_hash=sys.argv[3],transport=t)
 os._exit(19)
"""
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(root / "src"), str(root / "tests"))))
    child = subprocess.run(
        [sys.executable, "-c", script, c.info.dsn, str(target), s.B3_HASH], env=env, check=False
    )
    assert child.returncode == 19
    recovered = Responses(c, target, "valid")
    assert acquire(c, recovered, datetime.now(UTC))["status"] == "NO_DUE_MARKET"
    assert not recovered.calls
    assert latest(c, target)[0] == "SUCCESS"
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (1,)
    assert c.execute(
        "SELECT count(*) FROM football_market_attempt_outcomes WHERE fixture_id=%s", (target,)
    ).fetchone() == (1,)


def test_legacy_daily_markers_are_preserved(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    now = datetime.now(UTC)
    c.execute(
        "INSERT INTO football_market_attempts(fixture_id,attempt_date) VALUES (%s,%s)",
        (target, now.date()),
    )
    t = Responses(c, target, "valid")
    assert acquire(c, t, now)["status"] == "NO_DUE_MARKET"
    assert not t.calls
    assert latest(c, target) is None  # Migration never fabricates old outcomes.


def test_missing_provider_configuration_retains_market_debt(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    origin = c.execute(
        "SELECT id FROM football_scheduler_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()[0]
    s.record_service_debt(c, "market", "APPLICATION_BUDGET_CONTINUATION", origin)
    result = s.run_football_scheduler(
        c, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}, transport=Responses(c, target, "valid")
    )
    assert result["phases"]["market"]["status"] == "BLOCKED_MARKET_PROVIDER_NOT_CONFIGURED"
    assert any(item["phase"] == "market" for item in result["fairness"]["owed_after"])
    assert latest(c, target) is None
