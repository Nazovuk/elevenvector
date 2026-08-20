from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from elevenvector_quantitative.wave2_history import early_stage_open_count

NOW = datetime(2026, 8, 20, 12, tzinfo=UTC)


def test_early_stage_window_boundaries_are_exact() -> None:
    kickoffs = (
        NOW + timedelta(hours=48, seconds=1),  # before EARLY opens
        NOW + timedelta(hours=48),  # exact EARLY open boundary
        NOW + timedelta(hours=24),  # inside EARLY
        NOW + timedelta(minutes=5),  # after EARLY, before later stages
        NOW + timedelta(minutes=10),  # exact safety cutoff
        NOW + timedelta(minutes=9),  # after safety cutoff
        NOW - timedelta(minutes=1),  # post-kickoff
    )

    assert early_stage_open_count(kickoffs, NOW) == 2


def test_old_inverted_upper_bound_would_count_post_kickoff_fixture() -> None:
    kickoff = NOW - timedelta(hours=1)

    old_inverted_predicate = kickoff <= NOW + timedelta(hours=48)

    assert old_inverted_predicate is True
    assert early_stage_open_count((kickoff,), NOW) == 0


def test_early_stage_window_is_timezone_safe() -> None:
    london_now = datetime(2026, 8, 20, 13, 0, tzinfo=ZoneInfo("Europe/London"))
    kickoff_utc = datetime(2026, 8, 22, 12, 0, tzinfo=UTC)

    assert early_stage_open_count((kickoff_utc,), london_now) == 1
