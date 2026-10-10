"""Bounded gzip acquisition under PostgreSQL, including durable safe failures."""

import gzip
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from test_market_discovery_outcomes_database import Responses, acquire, latest
from test_market_phase_admission_database import market_connection as isolated_connection
from test_market_phase_admission_database import prepare, run
from test_market_provider_contract_database import DocumentedResponses

from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.football_scheduler import GovernedTransport
from elevenvector_quantitative.scheduler_budget import start_budget

pytestmark = pytest.mark.database
market_connection = isolated_connection


class GzipFailures(Responses):
    def send(self, request):
        response = super().send(request)
        body = gzip.compress(response.body, mtime=0)
        return replace(response, body=body, headers={"Content-Encoding": "gzip"})


@pytest.mark.parametrize(
    "kind,category",
    [
        ("truncated", "TRUNCATED_GZIP"),
        ("corrupt", "INVALID_GZIP"),
        ("oversized", "DECOMPRESSION_LIMIT_EXCEEDED"),
        ("unsupported", "UNSUPPORTED_CONTENT_ENCODING"),
    ],
)
def test_content_failures_are_durable_retry_obligations(
    market_connection, monkeypatch, kind, category
):
    c = market_connection
    target = prepare(c, monkeypatch)

    class Failure:
        def send(self, request):
            body = {
                "truncated": gzip.compress(b"{}")[:-4],
                "corrupt": b"bad gzip",
                "oversized": gzip.compress(b"x" * 750001),
                "unsupported": b"{}",
            }[kind]
            return TransportResponse(
                200, {"Content-Encoding": "br" if kind == "unsupported" else "gzip"}, body
            )

    result = run(c, Failure())
    assert result["state"] != "FAILED"
    assert latest(c, target)[:2] == ("RETRYABLE_FAILURE", "RESPONSE_PARSE_FAILURE")
    diag = c.execute(
        "SELECT request_metadata->'response_diagnostics' FROM provider_requests "
        "WHERE provider='odds_api_io' LIMIT 1"
    ).fetchone()[0]
    assert diag["failure_category"] == category
    assert diag["content_decoding"] == "FAILED"
    assert c.execute(
        "SELECT count(*) FROM football_market_attempts WHERE fixture_id=%s", (target,)
    ).fetchone() == (0,)
    assert result["application_bytes"] <= 750000


def test_gzip_crash_after_atomic_commit_does_not_reacquire(market_connection, monkeypatch):
    import os
    import subprocess
    import sys
    from pathlib import Path

    from elevenvector_quantitative import football_scheduler

    c = market_connection
    target = prepare(c, monkeypatch)
    script = """
import os,sys,psycopg,time
from uuid import UUID
from datetime import UTC,datetime
from test_market_provider_contract_database import DocumentedResponses
from elevenvector_quantitative.product_refresh import acquire_scheduled_shadow_markets
from elevenvector_quantitative.scheduler_budget import SchedulerCursor,start_budget
with psycopg.connect(sys.argv[1],autocommit=True,cursor_factory=SchedulerCursor) as c:
 start_budget(c,time.monotonic()+40);c.football_budget['phase']='market'
 t=DocumentedResponses(c,UUID(sys.argv[2]),'valid');t.gzip=True
 result=acquire_scheduled_shadow_markets(c,{'ODDS_API_IO_KEY':'disposable-test'},as_of=datetime.now(UTC),artifact_hash=sys.argv[3],transport=t)
 assert result['outcomes'][0]['outcome']=='SUCCESS',result
 os._exit(19)
"""
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(root / "src"), str(root / "tests"))))
    child = subprocess.run(
        [sys.executable, "-c", script, c.info.dsn, str(target), football_scheduler.B3_HASH],
        env=env,
        check=False,
    )
    assert child.returncode == 19
    transport = DocumentedResponses(c, target, "valid")
    transport.gzip = True
    assert acquire(c, transport, datetime.now(UTC))["status"] == "NO_DUE_MARKET"
    assert not transport.calls
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (1,)
    assert c.execute(
        "SELECT count(*) FROM football_market_attempt_outcomes WHERE fixture_id=%s", (target,)
    ).fetchone() == (1,)


@pytest.mark.parametrize(
    "mode,reason",
    [
        ("malformed", "RESPONSE_PARSE_FAILURE"),
        ("schema", "RESPONSE_SCHEMA_MISMATCH"),
        ("application", "PROVIDER_APPLICATION_ERROR"),
    ],
)
def test_gzip_preserves_parse_schema_and_application_outcomes(
    market_connection, monkeypatch, mode, reason
):
    c = market_connection
    target = prepare(c, monkeypatch)
    result = run(c, GzipFailures(c, target, mode))
    assert result["state"] != "FAILED"
    assert latest(c, target)[1] == reason
    assert result["application_bytes"] <= 750000
    assert len(result["provider_calls"]) <= 4
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (0,)


def test_gzip_retry_can_complete_after_restart_once(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    now = datetime.now(UTC)
    run(c, GzipFailures(c, target, "malformed"))
    assert latest(c, target)[0] == "RETRYABLE_FAILURE"
    assert c.execute(
        "SELECT count(*) FROM football_market_attempts WHERE fixture_id=%s", (target,)
    ).fetchone() == (0,)
    with psycopg.connect(c.info.dsn, autocommit=True, cursor_factory=type(c.cursor())) as restarted:
        good = DocumentedResponses(restarted, target, "valid")
        good.gzip = True
        assert (
            acquire(restarted, good, now + timedelta(minutes=31))["outcomes"][0]["outcome"]
            == "SUCCESS"
        )
        assert acquire(restarted, good, now + timedelta(minutes=32))["status"] == "NO_DUE_MARKET"
        assert len(good.calls) == 2
        assert restarted.execute(
            "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone() == (1,)
        assert restarted.execute(
            "SELECT count(*) FROM football_market_attempt_outcomes WHERE fixture_id=%s", (target,)
        ).fetchone() == (2,)


def test_decoded_entity_spends_existing_budget_and_leaves_receipt_room(
    market_connection, monkeypatch
):
    c = market_connection
    monkeypatch.setattr(
        "elevenvector_quantitative.football_scheduler.shared_daily_usage", lambda *args: 0
    )
    from elevenvector_quantitative.acquisition import TransportRequest

    body = b"x" * 200000
    wire = gzip.compress(body)

    class Transport:
        def send(self, request):
            assert request.response_byte_limit < 750000
            return TransportResponse(200, {"Content-Encoding": "gzip"}, wire)

    start_budget(c, time.monotonic() + 45)
    c.football_budget["phase"] = "market"
    network = GovernedTransport(Transport(), c, time.monotonic() + 40)
    request = TransportRequest("GET", "https://api.odds-api.io/v3/events", {}, None)
    response = network.send(request)
    assert response.body == body
    assert c.football_budget["bytes"] == len(wire) + len(body)
    # A compressed entity may fit on the wire while its expansion cannot fit.
    c.football_budget["bytes"] = 500000
    response = network.send(request)
    assert response.decoding_failure == "DECOMPRESSION_LIMIT_EXCEEDED"
    assert response.body == b""
    assert c.football_budget["bytes"] <= 750000 - 32000 - 179999
