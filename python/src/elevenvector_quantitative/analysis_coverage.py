"""M13.20 zero-network recovery of retained historical result batches.

Only exact, successful Highlightly league-season payloads already retained in
the canonical provider cache are eligible. Cache expiry does not invalidate
immutable completed results. The command never constructs a provider adapter.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import psycopg

from .bootstrap import _fixture_status, _provider_id, _rows, persist_highlightly_fixture
from .competition_universe import TARGET_BY_PROVIDER_ID
from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration
from .ingestion import HistoricalIngestionService
from .research import ResearchDatasetBuilder

POLICY_VERSION = "analysis-coverage-v1.0.0"


def retained_history_batches(connection: psycopg.Connection[Any]) -> tuple[dict[str, Any], ...]:
    """Return exact active-competition league-season batches, once per fingerprint."""

    rows = connection.execute(
        """SELECT DISTINCT ON (request.request_fingerprint)
                  request.request_fingerprint,request.request_metadata,
                  cache.payload,cache.observed_at,cache.expires_at
           FROM provider_requests request
           JOIN provider_response_cache cache USING (request_fingerprint)
           WHERE request.provider='highlightly' AND request.operation='matches'
             AND cache.status='SUCCESS_DATA' AND cache.payload IS NOT NULL
           ORDER BY request.request_fingerprint,request.requested_at DESC"""
    ).fetchall()
    retained = []
    for fingerprint, metadata, payload, observed_at, expires_at in rows:
        metadata = metadata if isinstance(metadata, dict) else {}
        query = metadata.get("query") if isinstance(metadata.get("query"), dict) else {}
        league_id = str(query.get("leagueId", ""))
        if not league_id or "season" not in query or "date" in query:
            continue
        target = TARGET_BY_PROVIDER_ID.get(league_id)
        if target is None:
            continue
        retained.append(
            {
                "fingerprint": fingerprint,
                "target": target,
                "payload": payload,
                "observed_at": observed_at,
                "expires_at": expires_at,
                "query": query,
            }
        )
    return tuple(retained)


def _existing_final_provider_ids(connection: psycopg.Connection[Any]) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            """SELECT mapping.provider_entity_id
               FROM provider_entity_mappings mapping
               JOIN fixture_current_results result ON result.fixture_id=mapping.fixture_id
               WHERE mapping.provider='highlightly' AND mapping.entity_type='FIXTURE'
                 AND mapping.valid_to IS NULL AND result.result_finality='FINAL'"""
        ).fetchall()
    }


def recovery_plan(connection: psycopg.Connection[Any]) -> dict[str, object]:
    existing = _existing_final_provider_ids(connection)
    batches = retained_history_batches(connection)
    details = []
    recoverable_total = 0
    for batch in batches:
        target = batch["target"]
        completed = [
            match
            for match in _rows(batch["payload"])
            if isinstance(match, dict)
            and _fixture_status(match) == "COMPLETED"
            and isinstance(match.get("league"), dict)
            and _provider_id(match["league"]) == target.highlightly_league_id
            and str(match["league"].get("name")) == target.expected_provider_name
        ]
        recoverable = [match for match in completed if _provider_id(match) not in existing]
        recoverable_total += len(recoverable)
        details.append(
            {
                "competition": target.canonical_name,
                "season": batch["query"]["season"],
                "page_offset": int(batch["query"].get("offset", 0)),
                "retained_completed": len(completed),
                "already_canonical_final": len(completed) - len(recoverable),
                "recoverable_results": len(recoverable),
                "cache_expired": batch["expires_at"]
                <= connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0],
            }
        )
    return {
        "policy_version": POLICY_VERSION,
        "mode": "PLAN_EXISTING_CACHE_ONLY",
        "retained_batches": len(batches),
        "recoverable_results": recoverable_total,
        "details": details,
        "provider_requests": 0,
        "network_calls": 0,
        "market_provider_calls": 0,
        "monetary_cost_gbp": "0.00",
    }


def _research_audit(connection: psycopg.Connection[Any]) -> dict[str, object]:
    builder = ResearchDatasetBuilder(connection, persist_feature_snapshots=False)
    samples = builder.build()
    audit = builder.eligibility_audit(samples)
    eligible = Counter(sample.competition_name for sample in samples if sample.eligible)
    return {**audit, "eligible_by_competition": dict(sorted(eligible.items()))}


def execute_recovery(connection: psycopg.Connection[Any]) -> dict[str, object]:
    before = _research_audit(connection)
    plan = recovery_plan(connection)
    existing = _existing_final_provider_ids(connection)
    ingestion = HistoricalIngestionService(connection)
    results_added = 0
    changed_competitions: set[str] = set()
    for batch in retained_history_batches(connection):
        target = batch["target"]
        for match in _rows(batch["payload"]):
            if (
                not isinstance(match, dict)
                or _fixture_status(match) != "COMPLETED"
                or _provider_id(match) in existing
                or not isinstance(match.get("league"), dict)
                or _provider_id(match["league"]) != target.highlightly_league_id
                or str(match["league"].get("name")) != target.expected_provider_name
            ):
                continue
            fixture_id = persist_highlightly_fixture(connection, match)
            if fixture_id is None:
                continue
            if ingestion.ingest_completed_result(
                fixture_id=fixture_id,
                provider="highlightly",
                match=match,
                observed_at=batch["observed_at"],
            ):
                results_added += 1
                existing.add(_provider_id(match))
                changed_competitions.add(target.canonical_name)
    if changed_competitions:
        builder = ResearchDatasetBuilder(
            connection, persist_feature_snapshots=True, reuse_cached_snapshots=False
        )
        rows = connection.execute(
            "SELECT id FROM competitions WHERE canonical_name=ANY(%s) ORDER BY canonical_name",
            (sorted(changed_competitions),),
        ).fetchall()
        for (competition_id,) in rows:
            builder.build(competition_id=competition_id)
    after = _research_audit(connection)
    return {
        **plan,
        "mode": "LIVE_EXISTING_CACHE_ONLY",
        "results_added": results_added,
        "changed_competitions": sorted(changed_competitions),
        "research_before": before,
        "research_after": after,
        "eligible_sample_gain": int(after["eligible_samples"]) - int(before["eligible_samples"]),
        "provider_requests": 0,
        "network_calls": 0,
        "market_provider_calls": 0,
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "live"))
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), default="local")
    args = parser.parse_args(argv)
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
    with psycopg.connect(database_url, autocommit=True) as connection:
        result = (
            recovery_plan(connection) if args.command == "plan" else execute_recovery(connection)
        )
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
