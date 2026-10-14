from datetime import date
from types import SimpleNamespace

import pytest

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.acquisition import TransportRequest, TransportResponse


def work(day, offset=0, missing=False):
    return {
        "date": str(day),
        "next_offset": offset,
        "reason": "DATE_MISSING_FROM_CANONICAL_HORIZON" if missing else "RESUME_DURABLE_CHECKPOINT",
    }


def test_incomplete_near_day_resumes_and_far_hole_cannot_starve():
    today = date(2026, 9, 6)
    rows = [
        work(date(2026, 9, 13), missing=True),
        work(today, 200),
        work(date(2026, 9, 7), missing=True),
    ]
    assert scheduler.discovery_work(rows, today)[0]["next_offset"] == 200
    assert scheduler.discovery_work(rows, today, far=True)[0]["date"] == "2026-09-07"


def test_future_dates_eventually_get_a_slot_even_with_busy_today():
    today = date(2026, 9, 6)
    rows = [work(today, 200)] + [work(date(2026, 9, d), missing=True) for d in range(7, 14)]
    seen = []
    while any(r["reason"].startswith("DATE_MISSING") for r in rows):
        chosen = scheduler.discovery_work(rows, today, far=True)[0]
        seen.append(chosen["date"])
        rows.remove(chosen)
    assert seen == [f"2026-09-{d:02}" for d in range(7, 14)]


def test_fresh_work_is_not_restarted():
    assert scheduler.discovery_work([], date(2026, 9, 6)) == []


class Transport:
    def __init__(self, status=200):
        self.status = status
        self.calls = 0

    def send(self, request):
        self.calls += 1
        return TransportResponse(self.status, {}, b"{}")


class Clock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


@pytest.mark.parametrize("used,allowed", [(0, True), (79, True), (80, False), (100, False)])
def test_network_reserve_before_each_request(monkeypatch, used, allowed):
    monkeypatch.setattr(scheduler, "shared_daily_usage", lambda *a: used)
    fake = Transport()
    guard = scheduler.GovernedTransport(fake, None, float("inf"))
    request = SimpleNamespace(
        url="https://soccer.highlightly.net/matches?limit=100&offset=0&date=2026-09-06"
    )
    if allowed:
        guard.send(request)
    else:
        with pytest.raises(RuntimeError, match="RESERVE"):
            guard.send(request)
    assert fake.calls == int(allowed)


def test_global_cap_and_market_endpoint_allowlist(monkeypatch):
    monkeypatch.setattr(scheduler, "shared_daily_usage", lambda *a: 0)
    transport = Transport()
    guard = scheduler.GovernedTransport(transport, None, float("inf"))
    for _ in range(4):
        guard.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
    with pytest.raises(scheduler.ProviderCallBudgetYield, match="RUNTIME_BUDGET_CONTINUATION"):
        guard.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
    with pytest.raises(RuntimeError, match="ENDPOINT"):
        guard.send(SimpleNamespace(url="https://soccer.highlightly.net/odds"))
    assert transport.calls == 4

    market_guard = scheduler.GovernedTransport(transport, None, float("inf"))
    market_guard.send(
        TransportRequest("GET", "https://api.odds-api.io/v3/events?apiKey=secret", {}, None)
    )
    assert market_guard.calls[0]["query"] == "REDACTED"
    with pytest.raises(RuntimeError, match="ENDPOINT"):
        market_guard.send(SimpleNamespace(url="http://api.odds-api.io/v3/events"))


def test_provider_error_stops_later_phases(monkeypatch):
    monkeypatch.setattr(scheduler, "shared_daily_usage", lambda *a: 0)
    transport = Transport(429)
    guard = scheduler.GovernedTransport(transport, None, float("inf"))
    guard.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
    with pytest.raises(RuntimeError, match="FOOTBALL_NETWORK_BUDGET_EXHAUSTED") as refusal:
        guard.send(SimpleNamespace(url="https://soccer.highlightly.net/matches/1"))
    assert not isinstance(refusal.value, scheduler.SchedulerYield)
    assert transport.calls == 1


def test_representative_weekend_capacity_requires_hourly_activation():
    # 40 discovery pages + 10 recent-result pages + 120 due fixtures per day.
    # The hourly opt-in is necessary; the daily fallbacks cannot sustain this load.
    assert scheduler.DISCOVERY_CALLS * 24 >= 40
    assert scheduler.LIFECYCLE_CALLS * 24 >= 10
    assert scheduler.FEATURE_LIMIT * 24 >= 120
    assert scheduler.DISCOVERY_CALLS * 3 < 40
    assert 40 + 10 <= 100 - 20


def test_authentication_rejects_before_database_access(monkeypatch):
    from elevenvector_quantitative.football_http import handler

    monkeypatch.setenv("CRON_SECRET", "test-only")
    instance = object.__new__(handler)
    instance.headers = {"Authorization": "Bearer wrong"}
    result = []
    instance.respond = lambda *args: result.append(args)
    instance.do_GET()
    assert result == [(401, {"state": "UNAUTHORIZED", "provider_calls": 0})]


def test_transport_deadline_does_not_start_a_provider_call(monkeypatch):
    monkeypatch.setattr(scheduler, "shared_daily_usage", lambda *a: 0)
    transport = Transport()
    guard = scheduler.GovernedTransport(transport, None, 0)
    with pytest.raises(scheduler.SchedulerYield, match="RUNTIME_BUDGET_CONTINUATION"):
        guard.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
    assert not transport.calls


@pytest.mark.parametrize(
    ("now", "admitted"),
    [
        (29.0, True),
        (30.0, True),
        (30.000_001, False),
        (39.313_334, False),
        (40.0, False),
        (40.000_001, False),
    ],
)
@pytest.mark.parametrize("phase", ["lifecycle", "far"])
def test_network_phase_runtime_admission_boundary(monkeypatch, now, admitted, phase):
    monkeypatch.setattr(scheduler, "shared_daily_usage", lambda *a: 0)
    clock = Clock(now)
    connection = SimpleNamespace()
    scheduler.start_budget(connection, 45.0, clock=clock)
    connection.football_budget["phase"] = phase
    transport = Transport()
    guard = scheduler.GovernedTransport(transport, connection, 40.0)
    request = SimpleNamespace(url="https://soccer.highlightly.net/matches")

    if admitted:
        guard.send(request)
    else:
        with pytest.raises(scheduler.SchedulerYield, match="RUNTIME_BUDGET_CONTINUATION"):
            guard.send(request)

    assert transport.calls == int(admitted)
    assert len(guard.calls) == int(admitted)


def test_network_phase_classification_and_derived_headroom_are_exact():
    assert scheduler.NETWORK_CAPABLE_PHASES == {"near", "market", "lifecycle", "statistics", "far"}
    assert set(scheduler.CANONICAL_PHASES) - scheduler.NETWORK_CAPABLE_PHASES == {
        "debt",
        "features",
        "decision",
    }
    assert scheduler.NETWORK_OPERATION_ALLOWANCE_SECONDS == 3 + 7
    assert scheduler.NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS == 13


def test_debt_phase_chunk_cap_is_deterministic(monkeypatch):
    connection = SimpleNamespace()
    scheduler.start_budget(connection, float("inf"))
    connection.football_budget["phase"] = "debt"
    cursor = 0
    monkeypatch.setattr(
        scheduler,
        "retained_debt_selection_policy",
        lambda _connection: {
            "mode": "FIFO",
            "date": date(2026, 9, 21),
            "last_serviced_date": None,
        },
    )

    def governed_chunk(_connection):
        nonlocal cursor
        cursor += 3
        return {
            "state": "CHUNK_COMMITTED",
            "date": "2026-09-13",
            "offset": 0,
            "rows_processed": 3,
            "next_row_index": cursor,
            "provider_rows": 100,
            "canonicalized": 3,
            "excluded": 0,
            "unresolved": 0,
            "remaining_pages": 1,
        }

    monkeypatch.setattr(scheduler, "ingest_next_discovery_debt", governed_chunk)
    result = scheduler.service_retained_debt(connection, [], set())
    assert result["chunks_committed"] == scheduler.DEBT_PHASE_CHUNK_LIMIT == 12
    assert result["rows_processed"] == 36
    assert result["stop_reason"] == "PHASE_CHUNK_LIMIT"
    assert result["provider_calls"] == 0
