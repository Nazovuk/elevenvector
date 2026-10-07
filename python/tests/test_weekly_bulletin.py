from datetime import UTC, date, datetime

import pytest

from elevenvector_quantitative.weekly_bulletin import (
    chunk_for,
    football_week,
    partition_exhausted,
    provider_dates,
    validate_page,
)


@pytest.mark.parametrize(
    ("now", "hours", "partitions"),
    [
        ("2026-10-07T12:00:00+00:00", 168, 8),
        ("2026-03-25T12:00:00+00:00", 167, 7),
        ("2026-10-21T12:00:00+00:00", 169, 8),
        ("2026-11-04T12:00:00+00:00", 168, 7),
    ],
)
def test_london_week_and_dst(now, hours, partitions):
    start, end = football_week(datetime.fromisoformat(now))
    assert start.weekday() == 0 and start.hour == end.hour == 0
    assert (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() == hours * 3600
    days = provider_dates(start, end)
    assert len(days) == partitions
    assert {chunk_for(day, start) for day in days} == {"A", "B"}


def test_monday_rollover_not_sliding_horizon():
    a = football_week(datetime.fromisoformat("2026-10-11T22:59:59+00:00"))
    b = football_week(datetime.fromisoformat("2026-10-11T23:00:00+00:00"))
    assert a[1] == b[0]
    with pytest.raises(ValueError):
        football_week(datetime(2026, 10, 7))


@pytest.mark.parametrize(
    "payload",
    [
        {"data": None, "pagination": {"offset": 0, "limit": 100, "totalCount": 10}},
        {"data": [], "pagination": {"offset": 0, "limit": 100, "totalCount": True}},
        {"data": [], "pagination": {"offset": 100, "limit": 100, "totalCount": 0}},
        {
            "data": [{"id": 1, "date": "2026-11-03T00:00:00Z"}],
            "pagination": {"offset": 0, "limit": 100, "totalCount": 1},
        },
    ],
)
def test_missing_truncated_or_wrong_partition_never_completes(payload):
    with pytest.raises(ValueError):
        validate_page(payload, date(2026, 11, 2), 0)


@pytest.mark.parametrize(
    "rows,total,offset,live,drift,done",
    [
        (100, 166, 100, False, False, False),
        (100, 200, 100, True, False, False),
        (72, 172, 100, False, True, False),
        (72, 172, 100, True, True, True),
        (50, 250, 100, True, False, False),
        (0, 1000, 200, True, True, True),
        (0, 0, 200, False, True, False),
        (0, 0, 0, False, False, True),
    ],
)
def test_terminal_authority(rows, total, offset, live, drift, done):
    assert partition_exhausted(rows, total, offset, acquired_live=live, drift=drift) == done
