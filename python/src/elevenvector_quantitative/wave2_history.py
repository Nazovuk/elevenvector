"""M13.20 Wave 2 bounded shared-history acquisition.

The initial governed package is the exact, mapped 2025 J1 League result batch.
It is deliberately one package: callers must inspect the persisted result and
re-plan before any subsequent provider work.
"""
# ruff: noqa: E501

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg

from .acquisition import (
    AcquisitionMode,
    AcquisitionService,
    AcquisitionStatus,
    QuotaPolicy,
    QuotaState,
    UrllibTransport,
)
from .adapters import HighlightlyAdapter
from .bootstrap import _fixture_status, _provider_id, _rows, persist_highlightly_fixture
from .competition_universe import TARGET_BY_PROVIDER_ID
from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration
from .features import PredictionStage
from .ingestion import HistoricalIngestionService
from .persistence import PostgresAcquisitionStore
from .research import ResearchDatasetBuilder
from .shadow import StageSchedulePolicy
from .targeted_history import HIGHLIGHTLY_DAILY_ALLOWANCE, HIGHLIGHTLY_PROTECTED_RESERVE

POLICY_VERSION = "m13-20-wave2-v1.0.0"
LEAGUE_ID = "84182"
SEASON = 2025
PAGE_LIMIT = 100


def early_stage_open_count(
    kickoffs: Sequence[datetime],
    now: datetime,
    *,
    policy: StageSchedulePolicy = StageSchedulePolicy(),
) -> int:
    """Count fixtures currently inside the governed EARLY capture window."""

    return sum(policy.due(PredictionStage.EARLY, kickoff, now) for kickoff in kickoffs)


def plan(connection: psycopg.Connection[Any]) -> dict[str, object]:
    used = int(
        connection.execute(
            "SELECT COALESCE(sum(actual_units), 0)::int FROM usage_ledger "
            "WHERE provider='highlightly' AND occurred_at >= date_trunc('day', CURRENT_TIMESTAMP)"
        ).fetchone()[0]
    )
    target = TARGET_BY_PROVIDER_ID[LEAGUE_ID]
    fixture_rows = connection.execute(
        """WITH j1 AS (
             SELECT fixture.id, fixture.kickoff_at
             FROM fixtures fixture JOIN competition_seasons season ON season.id=fixture.competition_season_id
             JOIN competitions competition ON competition.id=season.competition_id
             WHERE competition.canonical_name='J1 League'
           ) SELECT CURRENT_TIMESTAMP, kickoff_at FROM j1"""
    ).fetchall()
    current_time = (
        fixture_rows[0][0]
        if fixture_rows
        else connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
    )
    existing = int(
        connection.execute(
            """SELECT count(*)::int FROM provider_requests
           WHERE provider='highlightly' AND operation='matches'
             AND request_metadata->'query'->>'leagueId'=%s
             AND request_metadata->'query'->>'season'=%s""",
            (LEAGUE_ID, str(SEASON)),
        ).fetchone()[0]
    )
    return {
        "policy_version": POLICY_VERSION,
        "package": {
            "competition": target.canonical_name,
            "provider_league_id": LEAGUE_ID,
            "season": SEASON,
            "route": "matches?leagueId=84182&season=2025&limit=100",
            "requests": 1,
            "units": 1,
            "existing_request_count": existing,
            "horizon_fixtures": len(fixture_rows),
            "stage_open_upper_bound": early_stage_open_count(
                [row[1] for row in fixture_rows], current_time
            ),
        },
        "quota": {
            "used_today": used,
            "limit": HIGHLIGHTLY_DAILY_ALLOWANCE,
            "reserve": HIGHLIGHTLY_PROTECTED_RESERVE,
            "allowance_after": HIGHLIGHTLY_DAILY_ALLOWANCE - used - 1,
        },
        "expected_cost_gbp": "0.00",
        "allowed": existing == 0
        and HIGHLIGHTLY_DAILY_ALLOWANCE - used - 1 >= HIGHLIGHTLY_PROTECTED_RESERVE,
    }


def execute(connection: psycopg.Connection[Any], api_key: str) -> dict[str, object]:
    before = ResearchDatasetBuilder(connection, persist_feature_snapshots=False).eligibility_audit(
        ResearchDatasetBuilder(connection, persist_feature_snapshots=False).build()
    )
    preflight = plan(connection)
    if not preflight["allowed"]:
        raise RuntimeError("Wave 2A preflight blocked")
    service = AcquisitionService(
        UrllibTransport(),
        store=PostgresAcquisitionStore(connection),
        quota_policies={
            "highlightly": QuotaPolicy("highlightly", reserve_units=HIGHLIGHTLY_PROTECTED_RESERVE)
        },
        quota_states={
            "highlightly": QuotaState(
                remaining=HIGHLIGHTLY_DAILY_ALLOWANCE - int(preflight["quota"]["used_today"])
            )
        },
        max_attempts=1,
    )
    result = HighlightlyAdapter(service, api_key).matches(
        limit=PAGE_LIMIT, league_id=LEAGUE_ID, season=SEASON, mode=AcquisitionMode.FREE_ONLY
    )
    if result.status not in {AcquisitionStatus.SUCCESS_DATA, AcquisitionStatus.CACHE_HIT}:
        raise RuntimeError(f"Wave 2A acquisition failed: {result.status.value}")
    seen = {
        str(row[0])
        for row in connection.execute(
            """SELECT mapping.provider_entity_id FROM provider_entity_mappings mapping
           JOIN fixture_current_results final ON final.fixture_id=mapping.fixture_id
           WHERE mapping.provider='highlightly' AND mapping.entity_type='FIXTURE'
             AND mapping.valid_to IS NULL AND final.result_finality='FINAL'"""
        ).fetchall()
    }
    target = TARGET_BY_PROVIDER_ID[LEAGUE_ID]
    ingestion = HistoricalIngestionService(connection)
    added = 0
    for match in _rows(result.payload):
        if (
            not isinstance(match, dict)
            or _fixture_status(match) != "COMPLETED"
            or _provider_id(match) in seen
        ):
            continue
        league = match.get("league")
        if (
            not isinstance(league, dict)
            or _provider_id(league) != LEAGUE_ID
            or str(league.get("name")) != target.expected_provider_name
        ):
            continue
        fixture_id = persist_highlightly_fixture(connection, match)
        if fixture_id and ingestion.ingest_completed_result(
            fixture_id=fixture_id,
            provider="highlightly",
            match=match,
            observed_at=result.observed_at,
        ):
            added += 1
            seen.add(_provider_id(match))
    if added:
        competition_id = connection.execute(
            "SELECT id FROM competitions WHERE canonical_name='J1 League'"
        ).fetchone()[0]
        ResearchDatasetBuilder(
            connection, persist_feature_snapshots=True, reuse_cached_snapshots=False
        ).build(competition_id=competition_id)
    after_samples = ResearchDatasetBuilder(connection, persist_feature_snapshots=False).build()
    after = ResearchDatasetBuilder.eligibility_audit(after_samples)
    return {
        "preflight": preflight,
        "results_added": added,
        "provider": {
            "requests": int(result.provider_request_id is not None),
            "units": result.request_units,
            "cost_gbp": "0.00",
        },
        "research_before": before,
        "research_after": after,
        "eligible_gain": int(after["eligible_samples"]) - int(before["eligible_samples"]),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "live"))
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), default="local")
    args = parser.parse_args(argv)
    values = load_local_environment(Path.cwd() / ".vercel" / ".env.production.local")
    values = {**values, **load_local_environment()}
    url = values.get("DATABASE_URL_UNPOOLED") or values.get("DATABASE_URL")
    if not url:
        raise RuntimeError("database is not configured")
    require_safe_migration(
        url,
        args.environment,
        allow_production_migration=args.environment == DatabaseEnvironment.PRODUCTION,
    )
    with psycopg.connect(url, autocommit=True) as connection:
        output = (
            plan(connection)
            if args.command == "plan"
            else execute(connection, values.get("HIGHLIGHTLY_API_KEY", ""))
        )
    print(json.dumps(output, indent=2, default=str, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
