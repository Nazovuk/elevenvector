"""M13.8 final result-only team coverage closure.

The dry run is read-only. Live execution uses the governed M2 acquisition
service and M3 historical result ingestion. Prior competitions are retained as
official ``CONTEXT_ONLY`` history and never enter the product schedule.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg

from .acquisition import (
    AcquisitionMode,
    AcquisitionRequest,
    AcquisitionService,
    AcquisitionStatus,
    CachePolicy,
    QuotaPolicy,
    QuotaState,
    UrllibTransport,
)
from .adapters import HighlightlyAdapter
from .bootstrap import (
    ESTIMATED_RESULT_BYTES,
    CompetitionTarget,
    _fixture_status,
    _provider_id,
    _rows,
    hosted_database_status,
    persist_highlightly_fixture_for_target,
)
from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration
from .ingestion import HistoricalIngestionService
from .persistence import PostgresAcquisitionStore
from .research import ResearchDatasetBuilder
from .targeted_history import (
    HIGHLIGHTLY_DAILY_ALLOWANCE,
    HIGHLIGHTLY_PROTECTED_RESERVE,
    CandidateFixture,
    SimulationFixture,
    _existing_simulation_fixtures,
    _provider_team_mappings,
    _research_summary,
    _simulation,
    _team_key,
    coverage_gap_report,
    simulate_basic_eligibility,
)

POLICY_VERSION = "team-coverage-closure-v1.0.0"
SEASON = 2025
PAGE_LIMIT = 100
TARGET_TEAM_NAMES = ("Sochaux", "Metz", "Nantes", "Dijon", "Wolves", "Cardiff")
DISCOVERY_COUNTRIES = ("England", "France")


@dataclass(frozen=True)
class PriorLeagueSpec:
    country_name: str
    provider_names: tuple[str, ...]
    association_code: str
    tier: int
    target_teams: tuple[str, ...]


PRIOR_LEAGUES = (
    PriorLeagueSpec("France", ("Ligue 1",), "FR", 1, ("Metz", "Nantes")),
    PriorLeagueSpec(
        "France",
        ("National", "National 1", "Championnat National"),
        "FR",
        3,
        ("Sochaux", "Dijon"),
    ),
    PriorLeagueSpec("England", ("Premier League",), "GB-ENG", 1, ("Wolves",)),
    PriorLeagueSpec("England", ("League One", "EFL League One"), "GB-ENG", 3, ("Cardiff",)),
)


def _league_request(country_name: str) -> AcquisitionRequest:
    return AcquisitionRequest(
        provider="highlightly",
        operation="leagues",
        base_url="https://soccer.highlightly.net",
        path="/leagues",
        query={
            "limit": PAGE_LIMIT,
            "offset": 0,
            "season": SEASON,
            "countryName": country_name,
        },
        reason="structured_football_evidence",
        mode=AcquisitionMode.FREE_ONLY,
        cache_policy=CachePolicy(
            timedelta(minutes=30), retain_payload=True, retention_state="LOCAL_EPHEMERAL"
        ),
    )


def _usage_snapshot(connection: psycopg.Connection[Any]) -> dict[str, object]:
    rows = connection.execute(
        """SELECT provider, count(*)::int, COALESCE(sum(actual_units), 0)::numeric,
                  count(*) FILTER (WHERE cache_status = 'HIT')::int,
                  COALESCE(sum(actual_cost), 0)::numeric
           FROM usage_ledger GROUP BY provider ORDER BY provider"""
    ).fetchall()
    requests = connection.execute(
        "SELECT provider, count(*)::int FROM provider_requests GROUP BY provider ORDER BY provider"
    ).fetchall()
    return {
        "usage": {
            provider: {
                "records": int(records),
                "actual_units": str(units),
                "cache_hits": int(cache_hits),
                "actual_cost_gbp": str(cost),
            }
            for provider, records, units, cache_hits, cost in rows
        },
        "provider_requests": {provider: int(count) for provider, count in requests},
    }


def _today_highlightly_usage(connection: psycopg.Connection[Any]) -> tuple[int, int, Decimal]:
    row = connection.execute(
        """SELECT count(*)::int, COALESCE(sum(actual_units), 0)::int,
                  COALESCE(sum(actual_cost), 0)::numeric
           FROM usage_ledger WHERE provider = 'highlightly'
             AND occurred_at >= date_trunc('day', CURRENT_TIMESTAMP)"""
    ).fetchone()
    return int(row[0]), int(row[1]), Decimal(row[2])


def build_preflight(connection: psycopg.Connection[Any]) -> dict[str, object]:
    records, used_units, cost = _today_highlightly_usage(connection)
    discovery_hits = 0
    for country in DISCOVERY_COUNTRIES:
        row = connection.execute(
            "SELECT expires_at > CURRENT_TIMESTAMP FROM provider_response_cache "
            "WHERE request_fingerprint = %s",
            (_league_request(country).fingerprint(),),
        ).fetchone()
        discovery_hits += int(bool(row and row[0]))
    # Four league IDs are unknown until exact governed discovery. Treat every
    # subsequent match query as live for the conservative preflight.
    maximum_network_requests = (
        (len(DISCOVERY_COUNTRIES) - discovery_hits) + (len(PRIOR_LEAGUES) - 1) + 8
    )
    allowance_after = HIGHLIGHTLY_DAILY_ALLOWANCE - used_units - maximum_network_requests
    return {
        "policy_version": POLICY_VERSION,
        "provider": "highlightly",
        "operations": {
            "league_discovery": len(DISCOVERY_COUNTRIES),
            "result_only_team_orientation_queries": 8,
            "result_only_league_queries": len(PRIOR_LEAGUES) - 1,
        },
        "network_requests_max": maximum_network_requests,
        "expected_units_max": maximum_network_requests,
        "cache_hits_known": discovery_hits,
        "used_units_before": used_units,
        "ledger_records_before": records,
        "local_allowance_after": allowance_after,
        "protected_reserve": HIGHLIGHTLY_PROTECTED_RESERVE,
        "target_team_prior_appearances_minimum": 14,
        "expected_eligible_sample_gain": "POSITIVE_BOUNDED_BY_PROVIDER_RESULTS",
        "expected_db_growth_bytes_max": len(PRIOR_LEAGUES) * PAGE_LIMIT * ESTIMATED_RESULT_BYTES,
        "expected_monetary_cost_gbp": "0.00",
        "no_overage_possible": allowance_after >= HIGHLIGHTLY_PROTECTED_RESERVE,
        "allowed": cost == 0 and allowance_after >= HIGHLIGHTLY_PROTECTED_RESERVE,
    }


def _target_team_ids(connection: psycopg.Connection[Any]) -> dict[str, UUID]:
    rows = connection.execute(
        "SELECT canonical_name, id FROM teams WHERE canonical_name = ANY(%s)",
        (list(TARGET_TEAM_NAMES),),
    ).fetchall()
    result = {str(name): team_id for name, team_id in rows}
    missing = set(TARGET_TEAM_NAMES) - set(result)
    if missing:
        raise RuntimeError(f"canonical target teams missing: {sorted(missing)}")
    return result


def _resolve_prior_leagues(payloads: Sequence[Any]) -> tuple[CompetitionTarget, ...]:
    leagues = [row for payload in payloads for row in _rows(payload) if isinstance(row, dict)]
    resolved: list[CompetitionTarget] = []
    for spec in PRIOR_LEAGUES:
        matches = [
            row
            for row in leagues
            if str(row.get("name")) in spec.provider_names
            and (
                not isinstance(row.get("country"), dict)
                or str(row["country"].get("name")) == spec.country_name
            )
            and any(
                int(item.get("season", -1)) == SEASON
                for item in row.get("seasons", [])
                if isinstance(item, dict)
            )
        ]
        if not matches and spec.target_teams == ("Sochaux", "Dijon"):
            continue
        if len(matches) != 1:
            raise RuntimeError(
                f"exact prior league resolution failed for {spec.target_teams}: {len(matches)}"
            )
        league = matches[0]
        resolved.append(
            CompetitionTarget(
                str(league["name"]),
                spec.association_code,
                spec.tier,
                _provider_id(league),
                None,
            )
        )
    return tuple(resolved)


def _resolve_hidden_prior_scope(payloads: Sequence[Any]) -> CompetitionTarget:
    spec = next(item for item in PRIOR_LEAGUES if item.target_teams == ("Sochaux", "Dijon"))
    leagues: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        for match in _rows(payload):
            if not isinstance(match, dict) or _fixture_status(match) != "COMPLETED":
                continue
            league = match.get("league")
            if (
                isinstance(league, dict)
                and str(league.get("name")) in {*spec.provider_names, "Coupe de France"}
                and int(league.get("season", -1)) in {SEASON - 1, SEASON}
            ):
                leagues[_provider_id(league)] = league
    if len(leagues) != 1:
        raise RuntimeError(
            f"target result queries did not resolve one National identity: {sorted(leagues)}"
        )
    provider_id, league = next(iter(leagues.items()))
    return CompetitionTarget(
        str(league["name"]),
        spec.association_code,
        1 if str(league["name"]) == "Coupe de France" else spec.tier,
        provider_id,
        None,
    )


def _candidate_from_match(
    match: dict[str, Any],
    observed_at: datetime,
    mappings: dict[str, UUID],
    targets: dict[str, CompetitionTarget],
) -> CandidateFixture | None:
    league = match.get("league")
    home, away = match.get("homeTeam"), match.get("awayTeam")
    if (
        not isinstance(league, dict)
        or not isinstance(home, dict)
        or not isinstance(away, dict)
        or _fixture_status(match) != "COMPLETED"
    ):
        return None
    target = targets.get(_provider_id(league))
    if target is None or str(league.get("name")) != target.canonical_name:
        return None
    kickoff = datetime.fromisoformat(str(match.get("date")).replace("Z", "+00:00"))
    if kickoff.tzinfo is None:
        return None
    provider_observed = match.get("updatedAt") or match.get("lastUpdated")
    try:
        source_time = (
            datetime.fromisoformat(str(provider_observed).replace("Z", "+00:00"))
            if provider_observed
            else None
        )
    except ValueError:
        source_time = None
    if source_time is not None and source_time.tzinfo is None:
        source_time = source_time.replace(tzinfo=UTC)
    return CandidateFixture(
        _provider_id(match),
        target.canonical_name,
        _team_key(_provider_id(home), mappings),
        _team_key(_provider_id(away), mappings),
        kickoff.astimezone(UTC),
        max(kickoff + timedelta(hours=8), source_time or kickoff).astimezone(UTC),
        match,
        observed_at,
    )


def select_closure_candidates(
    *,
    existing: Sequence[SimulationFixture],
    candidates: Sequence[CandidateFixture],
    target_team_keys: frozenset[str],
) -> tuple[CandidateFixture, ...]:
    """Select a reverse-minimal result set attaining every available target team."""

    remaining = sorted(
        {item.provider_fixture_id: item for item in candidates}.values(),
        key=lambda item: (item.kickoff, item.competition, item.provider_fixture_id),
    )
    attainable = (
        simulate_basic_eligibility(
            [*existing, *(_simulation(item) for item in remaining)], target_team_keys
        ).covered_upcoming_team_keys
        & target_team_keys
    )
    selected: list[CandidateFixture] = []
    while remaining:
        current = simulate_basic_eligibility(
            [*existing, *(_simulation(item) for item in selected)], target_team_keys
        )
        if current.covered_upcoming_team_keys >= attainable:
            break
        best = max(
            remaining,
            key=lambda item: (
                len(
                    simulate_basic_eligibility(
                        [
                            *existing,
                            *(_simulation(value) for value in selected),
                            _simulation(item),
                        ],
                        target_team_keys,
                    ).covered_upcoming_team_keys
                    - current.covered_upcoming_team_keys
                ),
                simulate_basic_eligibility(
                    [
                        *existing,
                        *(_simulation(value) for value in selected),
                        _simulation(item),
                    ],
                    target_team_keys,
                ).eligible_count
                - current.eligible_count,
                len({item.home_team_key, item.away_team_key} & target_team_keys),
                -item.kickoff.timestamp(),
                item.provider_fixture_id,
            ),
        )
        selected.append(best)
        remaining.remove(best)
    changed = True
    while changed:
        changed = False
        for candidate in tuple(reversed(selected)):
            trial = [item for item in selected if item is not candidate]
            coverage = simulate_basic_eligibility(
                [*existing, *(_simulation(item) for item in trial)], target_team_keys
            ).covered_upcoming_team_keys
            if coverage >= attainable:
                selected = trial
                changed = True
    return tuple(sorted(selected, key=lambda item: (item.kickoff, item.provider_fixture_id)))


def _rebuild_competitions(
    connection: psycopg.Connection[Any], competition_names: Sequence[str]
) -> dict[str, object]:
    builder = ResearchDatasetBuilder(
        connection, persist_feature_snapshots=True, reuse_cached_snapshots=False
    )
    rows = connection.execute(
        "SELECT id FROM competitions WHERE canonical_name = ANY(%s) ORDER BY canonical_name",
        (list(competition_names),),
    ).fetchall()
    for (competition_id,) in rows:
        builder.build(competition_id=competition_id)
    return _research_summary(connection)


def execute(connection: psycopg.Connection[Any], api_key: str) -> dict[str, object]:
    preflight = build_preflight(connection)
    if not preflight["allowed"]:
        raise RuntimeError("M13.8 preflight did not protect free-tier reserve")
    before = _research_summary(connection)
    coverage_before = coverage_gap_report(connection)
    database_before = hosted_database_status(connection)
    ledger_before = _usage_snapshot(connection)
    mappings = _provider_team_mappings(connection)
    target_ids = _target_team_ids(connection)
    target_keys = frozenset(str(value) for value in target_ids.values())
    existing = _existing_simulation_fixtures(connection, mappings)
    service = AcquisitionService(
        UrllibTransport(),
        store=PostgresAcquisitionStore(connection),
        quota_policies={
            "highlightly": QuotaPolicy("highlightly", reserve_units=HIGHLIGHTLY_PROTECTED_RESERVE)
        },
        quota_states={
            "highlightly": QuotaState(
                remaining=HIGHLIGHTLY_DAILY_ALLOWANCE - int(preflight["used_units_before"])
            )
        },
        max_attempts=1,
    )
    adapter = HighlightlyAdapter(service, api_key)
    discovery = [
        adapter.leagues(
            limit=PAGE_LIMIT,
            season=SEASON,
            country_name=country,
            mode=AcquisitionMode.FREE_ONLY,
        )
        for country in DISCOVERY_COUNTRIES
    ]
    if any(
        item.status not in {AcquisitionStatus.SUCCESS_DATA, AcquisitionStatus.CACHE_HIT}
        for item in discovery
    ):
        raise RuntimeError("governed prior-league discovery failed")
    scopes = _resolve_prior_leagues([item.payload for item in discovery])
    fallback_results = []
    if len(scopes) != len(PRIOR_LEAGUES):
        reverse_mappings = {team_id: provider_id for provider_id, team_id in mappings.items()}
        for name in ("Sochaux", "Dijon"):
            provider_team_id = reverse_mappings.get(target_ids[name])
            if provider_team_id is None:
                raise RuntimeError(f"{name} Highlightly identity mapping is unavailable")
            for season in (SEASON - 1, SEASON):
                fallback_results.extend(
                    (
                        adapter.matches(
                            limit=40,
                            season=season,
                            home_team_id=provider_team_id,
                            mode=AcquisitionMode.FREE_ONLY,
                        ),
                        adapter.matches(
                            limit=40,
                            season=season,
                            away_team_id=provider_team_id,
                            mode=AcquisitionMode.FREE_ONLY,
                        ),
                    )
                )
        if any(
            item.status
            not in {
                AcquisitionStatus.SUCCESS_DATA,
                AcquisitionStatus.SUCCESS_EMPTY,
                AcquisitionStatus.CACHE_HIT,
            }
            for item in fallback_results
        ):
            raise RuntimeError("governed target result identity fallback failed")
        scopes = (*scopes, _resolve_hidden_prior_scope([item.payload for item in fallback_results]))
    if len(scopes) != len(PRIOR_LEAGUES):
        raise RuntimeError("not every prior competition resolved exactly")
    scope_by_id = {scope.highlightly_league_id: scope for scope in scopes}
    match_results = [
        adapter.matches(
            limit=PAGE_LIMIT,
            league_id=scope.highlightly_league_id,
            season=SEASON,
            mode=AcquisitionMode.FREE_ONLY,
        )
        for scope in scopes
        if scope.canonical_name
        not in {"National", "National 1", "Championnat National", "Coupe de France"}
    ]
    if any(
        item.status
        not in {
            AcquisitionStatus.SUCCESS_DATA,
            AcquisitionStatus.SUCCESS_EMPTY,
            AcquisitionStatus.CACHE_HIT,
        }
        for item in match_results
    ):
        raise RuntimeError("governed prior result acquisition failed")
    candidates = [
        candidate
        for result in [*match_results, *fallback_results]
        for match in _rows(result.payload)
        if isinstance(match, dict)
        and (candidate := _candidate_from_match(match, result.observed_at, mappings, scope_by_id))
        is not None
    ]
    existing_provider_ids = {
        str(row[0])
        for row in connection.execute(
            """SELECT provider_entity_id FROM provider_entity_mappings
               WHERE provider = 'highlightly' AND entity_type = 'FIXTURE'
                 AND valid_to IS NULL AND fixture_id IN
                   (SELECT fixture_id FROM fixture_current_results
                    WHERE result_finality = 'FINAL')"""
        ).fetchall()
    }
    candidates = [
        item for item in candidates if item.provider_fixture_id not in existing_provider_ids
    ]
    selected = select_closure_candidates(
        existing=existing, candidates=candidates, target_team_keys=target_keys
    )
    ingestion = HistoricalIngestionService(connection)
    added = 0
    for candidate in selected:
        target = scope_by_id[_provider_id(candidate.payload["league"])]
        fixture_id = persist_highlightly_fixture_for_target(
            connection,
            candidate.payload,
            target,
            coverage_status="CONTEXT_ONLY",
            competition_type=(
                "DOMESTIC_CUP" if target.canonical_name == "Coupe de France" else "DOMESTIC_LEAGUE"
            ),
        )
        if fixture_id is not None and ingestion.ingest_completed_result(
            fixture_id=fixture_id,
            provider="highlightly",
            match=candidate.payload,
            observed_at=candidate.observed_at,
        ):
            added += 1
    after = _rebuild_competitions(
        connection,
        sorted({item.competition for item in selected} | {"Ligue 2", "Championship"}),
    )
    coverage_after = coverage_gap_report(connection)
    actual_results = [*discovery, *fallback_results, *match_results]
    target_ranges: dict[str, dict[str, object]] = {}
    reverse_targets = {str(value): key for key, value in target_ids.items()}
    for key, name in reverse_targets.items():
        rows = [item for item in selected if key in {item.home_team_key, item.away_team_key}]
        target_ranges[name] = {
            "selected_prior_appearances": len(rows),
            "earliest": min((item.kickoff for item in rows), default=None),
            "latest": max((item.kickoff for item in rows), default=None),
        }
    return {
        "policy_version": POLICY_VERSION,
        "preflight": preflight,
        "resolved_prior_leagues": [
            {
                "provider_league_id": item.highlightly_league_id,
                "competition": item.canonical_name,
                "association_code": item.association_code,
                "tier": item.tier,
            }
            for item in scopes
        ],
        "candidate_completed_results": len(candidates),
        "selected_results": len(selected),
        "results_added": added,
        "target_ranges": target_ranges,
        "provider": {
            "network_requests": sum(
                item.provider_request_id is not None for item in actual_results
            ),
            "cache_hits": sum(item.cache_state.value == "HIT" for item in actual_results),
            "units": sum(item.request_units for item in actual_results),
            "monetary_cost_gbp": "0.00",
        },
        "research_before": before,
        "research_after": after,
        "coverage_before": coverage_before,
        "coverage_after": coverage_after,
        "eligible_sample_gain": int(after["eligible_samples"]) - int(before["eligible_samples"]),
        "database_before": database_before,
        "database_after": hosted_database_status(connection),
        "ledger_before": ledger_before,
        "ledger_after": _usage_snapshot(connection),
        "state": "TEAM_COVERAGE_HISTORY_CLOSED",
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), default="local")
    parser.add_argument("--database-url-env", default="DATABASE_URL_UNPOOLED")
    parser.add_argument("--live", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    environment = load_local_environment()
    database_url = environment.get(args.database_url_env) or environment.get("DATABASE_URL")
    if not database_url:
        print(json.dumps({"state": "BLOCKED", "reason": "hosted database is not configured"}))
        return 1
    require_safe_migration(
        database_url,
        args.environment,
        allow_production_migration=args.environment == DatabaseEnvironment.PRODUCTION,
    )
    with psycopg.connect(database_url, autocommit=True) as connection:
        preflight = build_preflight(connection)
        preflight["coverage_gaps"] = coverage_gap_report(connection)
        preflight["database"] = hosted_database_status(connection)
        preflight["ledger"] = _usage_snapshot(connection)
        if not args.live:
            print(json.dumps(preflight, indent=2, sort_keys=True, default=str))
            return 0
        api_key = environment.get("HIGHLIGHTLY_API_KEY", "")
        if not api_key:
            print(json.dumps({"state": "BLOCKED", "reason": "HIGHLIGHTLY_API_KEY missing"}))
            return 1
        result = execute(connection, api_key)
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
