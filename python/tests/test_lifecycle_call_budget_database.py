"""Per-run call exhaustion is a bounded continuation, never a provider retry."""

from types import SimpleNamespace

import psycopg
import pytest
from test_scheduler_runtime_admission_database import Clock, Transport, seed_continuation
from test_scheduler_runtime_admission_database import database as isolated_database

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.scheduler_budget import SchedulerCursor

pytestmark = pytest.mark.database
database = isolated_database
COMMIT = "a" * 40


def setup_phases(monkeypatch, calls):
    def discovery(_c, _env, _now, transport, *, far=False):
        if not far:
            for _ in range(calls):
                transport.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        return {"pages": calls if not far else 0}

    monkeypatch.setattr(scheduler, "discover", discovery)
    monkeypatch.setattr(scheduler, "materialize", lambda *a: [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *a: {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False},
    )


@pytest.mark.parametrize("prior_calls", [3, 4])
def test_lifecycle_call_cap_continues_with_durable_debt_and_recovers(
    database, monkeypatch, prior_calls
):
    setup_phases(monkeypatch, prior_calls)

    def lifecycle(_c, _env, *, transport, **_kwargs):
        for _ in range(2):
            transport.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        return {"status": "BOUNDED_RUN_COMPLETE", "new_results": 1}

    monkeypatch.setattr(scheduler, "refresh_results", lifecycle)
    with psycopg.connect(database, autocommit=True) as c:
        seed_continuation(c, ["near", "lifecycle"])
    transport = Transport()
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        first = scheduler.run_football_scheduler(
            c, {"ELEVENVECTOR_CODE_COMMIT": COMMIT}, clock=Clock(), transport=transport
        )
    print({"fixed_clock": 0, "network_deadline": 40, "result": first})
    assert first["state"] == "PARTIAL", first
    assert len(transport.urls) == len(first["provider_calls"]) == 4
    assert first["application_bytes"] <= 750_000
    assert first["deferred"]["lifecycle"] == "RUNTIME_BUDGET_CONTINUATION"
    assert first["resource_deferrals"]["lifecycle"] == {
        "resource": "PROVIDER_CALLS",
        "reason": "FOOTBALL_NETWORK_BUDGET_EXHAUSTED",
        "used": 4,
        "limit": 4,
    }
    debt = next(r for r in first["fairness"]["owed_after"] if r["phase"] == "lifecycle")
    assert debt["wait_cycles"] == 0
    if prior_calls == 4:
        assert first["fairness"]["service_satisfied"] == []
    # Discovery completed on the first run; reconsideration is now a no-op.
    setup_phases(monkeypatch, 0)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        second = scheduler.run_football_scheduler(
            c, {"ELEVENVECTOR_CODE_COMMIT": COMMIT}, clock=Clock(), transport=Transport()
        )
    assert second["fairness"]["starting_phase"] == "lifecycle"
    assert second["phases"]["lifecycle"]["new_results"] == 1
    assert not second["fairness"]["owed_after"]
    assert len(second["provider_calls"]) == 2


def test_lifecycle_invariant_failure_remains_fatal_after_call_cap(database, monkeypatch):
    setup_phases(monkeypatch, 4)

    def invariant(*_args, **_kwargs):
        raise RuntimeError("RESULT_LIFECYCLE_RESPONSE_BOUND_EXCEEDED")

    monkeypatch.setattr(scheduler, "refresh_results", invariant)
    with psycopg.connect(database, autocommit=True) as c:
        seed_continuation(c, ["near", "lifecycle"])
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        result = scheduler.run_football_scheduler(
            c, {"ELEVENVECTOR_CODE_COMMIT": COMMIT}, clock=Clock(), transport=Transport()
        )
    assert result["state"] == "FAILED" and result["error_type"] == "RuntimeError"
    assert "resource_deferrals" not in result
    assert len(result["provider_calls"]) == 4
