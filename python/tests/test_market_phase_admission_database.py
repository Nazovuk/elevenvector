"""Resumed market admission with real bounded PostgreSQL feature/decision work."""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb
from test_feature_zero_admission_database import dense_cohort
from test_football_scheduler_database import market_connection as database_connection
from test_football_scheduler_database import seed

from elevenvector_quantitative import football_scheduler as s
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.scheduler_budget import SchedulerCursor
from elevenvector_quantitative.universe_population import current_registry_version
from elevenvector_quantitative.weekly_bulletin import football_week

pytestmark = pytest.mark.database
market_connection = database_connection
COMMIT = "a" * 40


def closed_resume(c):
    begin, end = football_week(datetime.now(UTC))
    c.execute(
        "INSERT INTO weekly_fixture_bulletins(week_start,week_end,registry_version,"
        "provider_date,chunk,chunk_a_complete,chunk_b_complete,status,partitions_completed) "
        "VALUES (%s,%s,%s,%s,'B',true,true,'COMPLETE',8)",
        (begin.date(), end.date(), current_registry_version(c), begin.date()),
    )
    c.execute(
        "INSERT INTO football_scheduler_runs(id,trigger_source,code_commit,policy_version,"
        "state,phase,detail) VALUES (%s,'QSTASH_SCHEDULE_CLAIMED',%s,%s,"
        "'PARTIAL','features',%s)",
        (
            uuid4(),
            COMMIT,
            s.POLICY_VERSION,
            Jsonb({"continuation": {"phases": ["decision", "features"]}}),
        ),
    )


class LocalQuotes:
    def __init__(self, c, target, *, quotes=True):
        self.calls = []
        self.quotes = quotes
        self.home, self.away, self.kickoff = c.execute(
            "SELECT h.canonical_name,a.canonical_name,f.kickoff_at FROM fixtures f "
            "JOIN teams h ON h.id=f.home_team_id JOIN teams a ON a.id=f.away_team_id "
            "WHERE f.id=%s LIMIT 1",
            (target,),
        ).fetchone()

    def send(self, request):
        self.calls.append(request.url)
        if "/events" in request.url:
            data = [
                {
                    "id": "local-market-1",
                    "league": {"name": "England - Championship"},
                    "homeTeam": {"name": self.home},
                    "awayTeam": {"name": self.away},
                    "date": self.kickoff.isoformat(),
                }
            ]
        else:
            data = (
                [
                    {
                        "id": "local-market-1",
                        "bookmaker": {"key": "williamhill", "name": "William Hill"},
                        "market": "ML",
                        "updatedAt": datetime.now(UTC).isoformat(),
                        "outcomes": [
                            {"name": self.home, "price": 2.1},
                            {"name": "Draw", "price": 3.2},
                            {"name": self.away, "price": 3.7},
                        ],
                    }
                ]
                if self.quotes
                else []
            )
        return TransportResponse(200, {}, json.dumps({"data": data}).encode())


def run(c, transport):
    return s.run_football_scheduler(
        c,
        {"ELEVENVECTOR_CODE_COMMIT": COMMIT, "ODDS_API_IO_KEY": "disposable-test"},
        transport=transport,
    )


def receipt(c, run_id):
    return c.execute(
        "SELECT detail FROM football_scheduler_runs WHERE id=%s LIMIT 1", (run_id,)
    ).fetchone()[0]


def prepare(c, monkeypatch, *, dense=False, shadow=True):
    if dense:
        target, _ = dense_cohort(c, monkeypatch)
    else:
        target, _, _ = seed(c, monkeypatch, history_count=12)
    if shadow:
        original = s.due_fixtures
        with monkeypatch.context() as m:
            m.setattr(
                s,
                "due_fixtures",
                lambda conn, now: [row for row in original(conn, now) if row[0] == target],
            )
            assert s.materialize(c, datetime.now(UTC), COMMIT, time.monotonic() + 40)
    closed_resume(c)
    return target


def test_production_shaped_backlogs_get_bounded_market_opportunity(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch, dense=True)
    transport = LocalQuotes(c, target)
    results = []
    for _ in range(3):
        result = run(c, transport)
        assert result["state"] != "FAILED", result
        results.append(result)
        assert result["application_bytes"] <= 750000
        assert len(result["provider_calls"]) <= 4
        decision = result["phases"].get("decision")
        if decision:
            assert decision["fixtures_attempted"] == 16
            assert decision["snapshots_inserted"] == 48
        else:
            assert result["deferred"]["decision"] == "APPLICATION_BUDGET_CONTINUATION"
            assert any(d["phase"] == "decision" for d in result["fairness"]["owed_after"])
        if (
            sum("decision" in r["phases"] for r in results) >= 2
            and c.execute(
                "SELECT EXISTS(SELECT 1 FROM football_market_attempts WHERE fixture_id=%s) LIMIT 1",
                (target,),
            ).fetchone()[0]
        ):
            break
    print(
        {
            "sequence": [
                {
                    "phases": list(x["phases"]),
                    "first": x.get("feature_service", {}).get("first_feature_services"),
                    "fairness": x["fairness"],
                    "bytes": x["application_bytes"],
                }
                for x in results
            ]
        }
    )
    assert len(results) <= 3
    assert any("market" in r["phases"] for r in results[:2])
    assert sum(r["phases"].get("decision", {}).get("fixtures_attempted", 0) for r in results) >= 32
    assert all(x["feature_service"]["first_feature_services"] >= 4 for x in results)
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (1,)
    assert c.execute("SELECT status FROM weekly_fixture_bulletins LIMIT 1").fetchone() == (
        "COMPLETE",
    )
    assert all(
        not any(call["path"].startswith("/matches") for call in x["provider_calls"])
        for x in results
    )


@pytest.mark.parametrize("quotes", [False, True])
def test_no_quote_and_valid_wh_are_immutable_idempotent(market_connection, monkeypatch, quotes):
    c = market_connection
    target = prepare(c, monkeypatch)
    transport = LocalQuotes(c, target, quotes=quotes)
    first = run(c, transport)
    assert first["state"] != "FAILED", first
    assert first["phases"]["market"]["fixtures_attempted"] == 1
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (int(quotes),)
    if quotes:
        book, fair = c.execute(
            "SELECT bookmaker,fair_probabilities FROM market_snapshots WHERE fixture_id=%s LIMIT 1",
            (target,),
        ).fetchone()
        assert book == "WILLIAM_HILL" and len(fair) == 3
        assert abs(sum(fair.values()) - 1) < 1e-9
    calls = len(transport.calls)
    second = run(c, transport)
    assert second["state"] != "FAILED", second
    assert len(transport.calls) == calls
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (int(quotes),)


def test_no_serviceable_market_creates_no_phantom_debt(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch, shadow=False)
    monkeypatch.setattr(s, "materialize", lambda *a: [])
    transport = LocalQuotes(c, target)
    result = run(c, transport)
    assert result["phases"]["market"]["status"] == "NO_DUE_MARKET"
    assert not transport.calls
    assert all(d["phase"] != "market" for d in result["fairness"]["owed_after"])


@pytest.mark.parametrize(
    "reason", ["APPLICATION_BUDGET_CONTINUATION", "RUNTIME_BUDGET_CONTINUATION"]
)
def test_market_resource_debt_survives_connection_restart(market_connection, monkeypatch, reason):
    c = market_connection
    target = prepare(c, monkeypatch)
    transport = LocalQuotes(c, target)
    normal = s.preflight if reason.startswith("APPLICATION") else s.runtime_preflight

    def refuse(conn, estimate):
        if conn.football_budget["phase"] == "market":
            if reason.startswith("APPLICATION"):
                conn.football_budget["bytes"] = 650_000
            else:
                conn.football_budget["clock"] = lambda: conn.football_budget["deadline"] - 5
        return normal(conn, estimate)

    with monkeypatch.context() as m:
        m.setattr(
            s, "preflight" if reason.startswith("APPLICATION") else "runtime_preflight", refuse
        )
        first = run(c, transport)
    debt = next(x for x in first["fairness"]["owed_after"] if x["phase"] == "market")
    assert debt["reason"] == reason and not transport.calls
    with psycopg.connect(c.info.dsn, autocommit=True, cursor_factory=SchedulerCursor) as restarted:
        second = run(restarted, transport)
        assert second["fairness"]["starting_phase"] == "market"
        assert second["phases"]["market"]["fixtures_attempted"] == 1
        assert all(x["phase"] != "market" for x in second["fairness"]["owed_after"])


def test_crash_after_market_debt_persistence(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    transport = LocalQuotes(c, target)
    origin = c.execute(
        "SELECT id FROM football_scheduler_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()[0]
    s.record_service_debt(c, "market", "APPLICATION_BUDGET_CONTINUATION", origin)
    # A process exits after admission intent is persisted but before provider work.
    script = """
import os,sys,psycopg
from elevenvector_quantitative import football_scheduler as s
from elevenvector_quantitative.scheduler_budget import SchedulerCursor
s.B3_HASH=sys.argv[2]
s.acquire_scheduled_shadow_markets=lambda *a,**k: os._exit(19)
with psycopg.connect(sys.argv[1],autocommit=True,cursor_factory=SchedulerCursor) as c:
 s.run_football_scheduler(c,{'ELEVENVECTOR_CODE_COMMIT':'a'*40,'ODDS_API_IO_KEY':'disposable-test'})
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    crashed = subprocess.run(
        [sys.executable, "-c", script, c.info.dsn, s.B3_HASH], env=env, check=False
    )
    assert crashed.returncode == 19
    assert c.execute(
        "SELECT state,phase FROM football_scheduler_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone() == ("RUNNING", "market")
    assert any(x["phase"] == "market" for x in s.fairness_debts(c))
    with psycopg.connect(c.info.dsn, autocommit=True, cursor_factory=SchedulerCursor) as restarted:
        result = run(restarted, transport)
        assert result["fairness"]["starting_phase"] == "market"
        assert result["phases"]["market"]["fixtures_attempted"] == 1
        assert not result["fairness"]["owed_after"]


def test_exhausted_shared_quota_retains_reserve_and_never_sends(market_connection, monkeypatch):
    c = market_connection
    target = prepare(c, monkeypatch)
    c.execute(
        "INSERT INTO usage_ledger(provider,reason,cache_status,actual_units,approval_mode) "
        "VALUES ('highlightly','disposable quota exhaustion','NOT_APPLICABLE',80,'FREE_ONLY')"
    )
    transport = LocalQuotes(c, target)
    result = run(c, transport)
    assert result["state"] == "FAILED"  # Existing fail-closed quota semantics are unchanged.
    assert not transport.calls
    assert not result["provider_calls"]
    assert s.shared_daily_usage(c, datetime.now(UTC)) == 80
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (0,)
    assert result["phases"]["decision"]["fixtures_attempted"] >= 1
    print({"quota_exhausted_result": result})
