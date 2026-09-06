from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb

from elevenvector_quantitative.scheduler_budget import (
    MAX_APPLICATION_BYTES,
    SchedulerYield,
    preflight,
    result_bytes,
    size,
    start_budget,
)


def test_complete_jsonb_payload_not_truncated_repr():
    payload = {"data": "x" * 50_000}
    assert size(Jsonb(payload)) == size(payload) > 50_000


def test_chunk_preflight_reserves_finalization_and_does_not_charge_refused_work():
    c = SimpleNamespace()
    start_budget(c, float("inf"))
    c.football_budget["bytes"] = 600_000
    with pytest.raises(SchedulerYield):
        preflight(c, 160_000)
    assert c.football_budget["bytes"] == 600_000
    c.football_budget["audit"] = True
    preflight(c, 149_999)
    with pytest.raises(SchedulerYield):
        preflight(c, 150_001)
    assert MAX_APPLICATION_BYTES == 750_000


def test_libpq_payload_includes_unread_rows_and_row_framing():
    result = SimpleNamespace(ntuples=2, nfields=2, get_value=lambda r, c: b"abcd" if c else None)
    assert result_bytes(result) == 2 * (7 + 4 + 4 + 4)


def test_partial_forward_progress_maps_to_http_200(monkeypatch):
    from elevenvector_quantitative import football_http

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setenv("CRON_SECRET", "local-test")
    monkeypatch.setenv("DATABASE_URL", "local-test")
    monkeypatch.setattr(football_http.psycopg, "connect", lambda *a, **kw: Connection())
    monkeypatch.setattr(
        football_http,
        "run_football_scheduler",
        lambda *a, **kw: {
            "state": "PARTIAL",
            "result": "PARTIAL_FORWARD_PROGRESS",
            "provider_calls": [],
        },
    )
    request = object.__new__(football_http.handler)
    request.headers = {"Authorization": "Bearer local-test"}
    responses = []
    request.respond = lambda *args: responses.append(args)
    request.do_GET()
    assert responses[0][0] == 200
    assert responses[0][1]["result"] == "PARTIAL_FORWARD_PROGRESS"
