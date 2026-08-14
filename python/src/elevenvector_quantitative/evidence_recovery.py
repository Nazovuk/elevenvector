"""M13.12 zero-network recovery of retained Highlightly statistics evidence.

The command reads only already-retained ``statistics`` responses.  It never
constructs a provider adapter or transport, and live mode appends normalized
statistics before rebuilding the existing M4, forecast, and Shadow evidence.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration
from .ingestion import HistoricalIngestionService, normalize_highlightly_statistics
from .product_refresh import _materialize_forecasts
from .shadow import ShadowService

M13_11_STATISTICS_COHORT_START = datetime.fromisoformat("2026-08-14T10:45:52.702596+00:00")
SAFE_RECOVERY_KEYS = frozenset(
    {
        "passes_total",
        "passes_successful",
        "passes_failed",
        "tackles_total",
        "tackles_successful",
    }
)


def _provider_fixture_id(metadata: object) -> str | None:
    if not isinstance(metadata, dict):
        return None
    path = metadata.get("path")
    if not isinstance(path, str):
        return None
    parts = [part for part in path.split("/") if part]
    if len(parts) != 2 or parts[0] != "statistics" or not parts[1]:
        return None
    return parts[1]


def retained_statistics(
    connection: psycopg.Connection[Any], *, since: datetime
) -> tuple[dict[str, Any], ...]:
    """Return one retained response per exact M13.11 provider fixture request."""

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT DISTINCT ON (request.request_fingerprint)
                      request.request_fingerprint,request.request_metadata,
                      cache.payload,cache.observed_at
               FROM provider_requests request
               JOIN provider_response_cache cache USING (request_fingerprint)
               WHERE request.provider='highlightly' AND request.operation='statistics'
                 AND request.requested_at >= %s AND cache.status='SUCCESS_DATA'
                 AND cache.payload IS NOT NULL
               ORDER BY request.request_fingerprint,request.requested_at DESC""",
            (since,),
        )
        rows = cursor.fetchall()
    retained = []
    for row in rows:
        provider_fixture_id = _provider_fixture_id(row["request_metadata"])
        if provider_fixture_id is None:
            raise ValueError("retained statistics request has no exact /statistics/<id> path")
        retained.append({**dict(row), "provider_fixture_id": provider_fixture_id})
    return tuple(retained)


def recovery_plan(
    connection: psycopg.Connection[Any], *, since: datetime = M13_11_STATISTICS_COHORT_START
) -> dict[str, object]:
    retained = retained_statistics(connection, since=since)
    metrics = Counter()
    safe = Counter()
    unknown = Counter()
    fixture_ids = []
    for response in retained:
        mapping = connection.execute(
            """SELECT fixture_id FROM provider_entity_mappings
               WHERE provider='highlightly' AND entity_type='FIXTURE'
                 AND provider_entity_id=%s AND valid_to IS NULL
                 AND mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')""",
            (response["provider_fixture_id"],),
        ).fetchone()
        if mapping is None:
            raise ValueError("retained statistics fixture identity is not safely mapped")
        fixture_ids.append(str(mapping[0]))
        for statistic in normalize_highlightly_statistics(response["payload"]):
            metrics[statistic.provider_stat_name] += 1
            if statistic.canonical_stat_key in SAFE_RECOVERY_KEYS:
                safe[statistic.canonical_stat_key] += 1
            if statistic.canonical_stat_key is None:
                unknown[statistic.provider_stat_name] += 1
    return {
        "mode": "PLAN",
        "retained_responses": len(retained),
        "canonical_fixtures": len(set(fixture_ids)),
        "received_rows": sum(metrics.values()),
        "safe_recovery_rows": sum(safe.values()),
        "safe_recovery_keys": dict(sorted(safe.items())),
        "deliberately_unmapped_rows": sum(unknown.values()),
        "deliberately_unmapped_metrics": dict(sorted(unknown.items())),
        "provider_requests": 0,
        "network_calls": 0,
        "monetary_cost_gbp": "0.00",
    }


def execute_recovery(
    connection: psycopg.Connection[Any],
    *,
    as_of: datetime,
    since: datetime = M13_11_STATISTICS_COHORT_START,
) -> dict[str, object]:
    retained = retained_statistics(connection, since=since)
    ingestion = HistoricalIngestionService(connection)
    inserted = 0
    outcomes = []
    for response in retained:
        mapping = connection.execute(
            """SELECT fixture_id FROM provider_entity_mappings
               WHERE provider='highlightly' AND entity_type='FIXTURE'
                 AND provider_entity_id=%s AND valid_to IS NULL
                 AND mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')""",
            (response["provider_fixture_id"],),
        ).fetchone()
        if mapping is None:
            raise ValueError("retained statistics fixture identity is not safely mapped")
        added = ingestion.ingest_completed_statistics(
            fixture_id=UUID(str(mapping[0])),
            provider="highlightly",
            provider_fixture_id=response["provider_fixture_id"],
            statistics_payload=response["payload"],
            observed_at=response["observed_at"],
        )
        inserted += added
        outcomes.append(
            {
                "fixture_id": str(mapping[0]),
                "provider_fixture_id": response["provider_fixture_id"],
                "rows_appended": added,
            }
        )
    horizon_end = as_of + timedelta(days=7)
    forecasts = _materialize_forecasts(connection, as_of=as_of, horizon_end=horizon_end)
    decisions = ShadowService(connection).materialize_product_evidence(as_of=as_of)
    return {
        "mode": "LIVE_EXISTING_CACHE_ONLY",
        "retained_responses": len(retained),
        "statistics_rows_appended": inserted,
        "outcomes": outcomes,
        "forecast_materialization": forecasts,
        "decision_materialization": decisions,
        "provider_requests": 0,
        "network_calls": 0,
        "ai_calls": 0,
        "production_champion_promotions": 0,
        "monetary_cost_gbp": "0.00",
    }


def _environment() -> dict[str, str]:
    values = load_local_environment()
    if not (values.get("DATABASE_URL_UNPOOLED") or values.get("DATABASE_URL")):
        production = Path.cwd() / ".vercel" / ".env.production.local"
        if production.is_file():
            values = load_local_environment(production)
    return values


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "live"))
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), default="local")
    parser.add_argument("--as-of")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    environment = _environment()
    database_url = environment.get("DATABASE_URL_UNPOOLED") or environment.get("DATABASE_URL")
    if not database_url:
        print(json.dumps({"status": "BLOCKED", "reason": "database is not configured"}))
        return 1
    require_safe_migration(
        database_url,
        args.environment,
        allow_production_migration=args.environment == DatabaseEnvironment.PRODUCTION,
    )
    as_of = datetime.fromisoformat(args.as_of).astimezone(UTC) if args.as_of else datetime.now(UTC)
    try:
        with psycopg.connect(database_url, autocommit=True) as connection:
            result = (
                recovery_plan(connection)
                if args.command == "plan"
                else execute_recovery(connection, as_of=as_of)
            )
    except (OSError, RuntimeError, ValueError, psycopg.Error) as error:
        print(
            json.dumps(
                {"status": "FAILED", "reason": type(error).__name__, "monetary_cost_gbp": "0.00"}
            )
        )
        return 1
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
