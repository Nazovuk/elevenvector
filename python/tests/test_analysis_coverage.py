from __future__ import annotations

from datetime import UTC, datetime, timedelta

from elevenvector_quantitative.analysis_coverage import recovery_plan
from elevenvector_quantitative.research import ResearchDatasetBuilder


class _Result:
    def __init__(self, rows: list[tuple[object, ...]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[tuple[object, ...]]:
        return self.rows

    def fetchone(self) -> tuple[object, ...]:
        return self.rows[0]


class _Connection:
    def execute(self, sql: str, parameters: object = None) -> _Result:
        if "SELECT DISTINCT ON" in sql:
            return _Result(
                [
                    (
                        "fingerprint",
                        {"query": {"leagueId": "34824", "season": 2025, "limit": 100, "offset": 0}},
                        {
                            "data": [
                                {
                                    "id": "result-1",
                                    "state": {"description": "completed"},
                                    "league": {"id": "34824", "name": "Championship"},
                                }
                            ]
                        },
                        datetime(2026, 8, 13, tzinfo=UTC),
                        datetime.now(UTC) - timedelta(days=1),
                    )
                ]
            )
        if "JOIN fixture_current_results" in sql:
            return _Result([])
        if "CURRENT_TIMESTAMP" in sql:
            return _Result([(datetime.now(UTC),)])
        raise AssertionError(sql)


def test_retained_history_plan_is_zero_network_and_expiry_does_not_reopen_transport() -> None:
    plan = recovery_plan(_Connection())  # type: ignore[arg-type]
    assert plan["retained_batches"] == 1
    assert plan["recoverable_results"] == 1
    assert plan["provider_requests"] == 0
    assert plan["network_calls"] == 0
    assert plan["market_provider_calls"] == 0
    assert plan["details"][0]["cache_expired"] is True  # type: ignore[index]


def test_frozen_research_verification_has_a_canonical_creation_cutoff() -> None:
    cutoff = datetime(2026, 8, 13, tzinfo=UTC)
    builder = ResearchDatasetBuilder(  # type: ignore[arg-type]
        object(), persist_feature_snapshots=False, canonical_created_before=cutoff
    )
    assert builder.canonical_created_before == cutoff
