from datetime import UTC, date, datetime, timedelta

import pytest

from elevenvector_quantitative.result_lifecycle import (
    due_work,
    needs_result_refresh,
    pending_dates,
    refresh_results,
)

NOW = datetime(2026, 9, 5, 12, tzinfo=UTC)


def row(**changes):
    value = dict(
        date=date(2026, 8, 22),
        pending=4,
        next_offset=100,
        total=130,
        state=None,
        observed_at=None,
        due=None,
    )
    return {**value, **changes}


def test_discovery_completeness_does_not_close_past_fixture_lifecycle():
    # A terminal lifecycle checkpoint also cannot hide newly missing canonical results.
    work = due_work([row(state="COMPLETE", due=NOW - timedelta(seconds=1))], NOW)
    assert len(work) == 1
    assert work[0]["date"] < NOW.date()
    assert work[0]["offset"] == 0


@pytest.mark.parametrize(
    "status", ["SCHEDULED", "POSTPONED", "IN_PROGRESS", "UNKNOWN", "COMPLETED"]
)
def test_nonterminal_or_missing_result_remains_refreshable(status):
    assert needs_result_refresh(status, False)
    assert not needs_result_refresh(status, True)


@pytest.mark.parametrize("status", ["CANCELLED", "ABANDONED"])
def test_terminal_without_result_is_suppressed(status):
    assert not needs_result_refresh(status, False)


def test_resumable_page_and_retry_cooldown_do_not_rescan_first_page():
    work = due_work(
        [row(state="PARTIAL", due=NOW), row(state="RETRY", due=NOW + timedelta(hours=1))], NOW
    )
    assert len(work) == 1 and work[0]["offset"] == 100
    assert due_work([row(pending=0)], NOW) == []


def test_metadata_overflow_and_naive_time_fail_closed():
    class Connection:
        def execute(self, sql, params=None):
            if "canonical_country_registry" in sql:
                return self
            assert "LIMIT 367" in sql
            assert "prospective_observations" not in sql
            assert "fixture_discovery_checkpoints" not in sql
            assert "r.result_finality='FINAL'" in sql
            self.rows = [(date(2026, 8, 22), 1, None, None, None, None, None)] * 367
            return self

        def fetchone(self):
            return ("test-registry-authority",)

        def fetchall(self):
            return self.rows

    with pytest.raises(RuntimeError, match="DATE_BOUND"):
        pending_dates(Connection(), NOW)
    with pytest.raises(ValueError, match="aware"):
        pending_dates(Connection(), NOW.replace(tzinfo=None))


def test_missing_schema_blocks_before_any_provider_or_write():
    class Connection:
        def execute(self, sql):
            assert "to_regclass" in sql
            return self

        def fetchone(self):
            return (False,)

    assert refresh_results(Connection(), {}, as_of=NOW) == {
        "status": "BLOCKED_SCHEMA_NOT_INSTALLED",
        "provider_units": 0,
        "new_results": 0,
    }


def test_page_bound_requires_review_instead_of_repeated_history_download():
    assert due_work([row(state="BLOCKED", due=NOW, next_offset=1000)], NOW) == []
