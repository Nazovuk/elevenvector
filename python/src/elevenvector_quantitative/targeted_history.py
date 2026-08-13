"""M13.6 targeted, result-only historical coverage expansion.

The dry-run is read-only. Live execution uses only the governed M2 Highlightly
adapter and M3 historical ingestion service; no rich domains or market provider
are called.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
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
    HISTORY_SAMPLE_THRESHOLD,
    TARGET_BY_LEAGUE,
    TARGETS,
    _fixture_status,
    _provider_id,
    _rows,
    hosted_database_status,
    persist_highlightly_fixture,
)
from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration
from .features import FeatureEngine, PredictionStage, effective_sample_size, recency_weight
from .goal_model import input_from_feature_snapshot
from .ingestion import HistoricalIngestionService
from .persistence import PostgresAcquisitionStore
from .research import ResearchDatasetBuilder

TARGETED_HISTORY_POLICY_VERSION = "targeted-history-v1.0.0"
HIGHLIGHTLY_DAILY_ALLOWANCE = 100
HIGHLIGHTLY_PROTECTED_RESERVE = 20
TARGETED_HISTORY_SEASON = 2025
TARGETED_PAGE_LIMIT = 100
TARGETED_COMPETITIONS = frozenset({"Championship", "2. Bundesliga", "Ligue 2"})
MODEL_HISTORY_HALF_LIFE_DAYS = 90.0


@dataclass(frozen=True)
class HistoricalQuery:
    competition: str
    league_id: str
    season: int = TARGETED_HISTORY_SEASON
    limit: int = TARGETED_PAGE_LIMIT
    offset: int = 0


TARGETED_QUERIES = tuple(
    HistoricalQuery(target.canonical_name, target.highlightly_league_id)
    for target in TARGETS
    if target.canonical_name in TARGETED_COMPETITIONS
)


@dataclass(frozen=True)
class CandidateFixture:
    provider_fixture_id: str
    competition: str
    home_team_key: str
    away_team_key: str
    kickoff: datetime
    model_available_at: datetime
    payload: dict[str, Any]
    observed_at: datetime


@dataclass(frozen=True)
class SimulationFixture:
    key: str
    competition: str
    home_team_key: str
    away_team_key: str
    kickoff: datetime
    model_available_at: datetime


@dataclass(frozen=True)
class SimulationResult:
    eligible_count: int
    eligible_keys: frozenset[str]
    covered_upcoming_team_keys: frozenset[str]


def minimum_additional_prior_matches(prior_kickoffs: Sequence[datetime], cutoff: datetime) -> int:
    """Return the minimum practical result-only additions needed for M4 team state.

    Two distinct football matches cannot have identical effective recency, so a
    team with fewer than three prior matches needs enough additions to reach
    three. Existing histories at or above that count are checked by effective
    sample size rather than by a raw-count shortcut.
    """

    weights = [
        recency_weight((cutoff - kickoff).total_seconds() / 86400, MODEL_HISTORY_HALF_LIFE_DAYS)
        for kickoff in prior_kickoffs
        if kickoff < cutoff
    ]
    for additional in range(0, 11):
        hypothetical = [
            recency_weight(float(day), MODEL_HISTORY_HALF_LIFE_DAYS)
            for day in range(1, additional + 1)
        ]
        if effective_sample_size([*weights, *hypothetical]) >= 2.0:
            return additional
    raise ValueError("team history cannot reach the M4 effective-sample threshold")


def simulate_basic_eligibility(
    fixtures: Iterable[SimulationFixture], upcoming_team_keys: frozenset[str]
) -> SimulationResult:
    """Replay the exact result-only M4 prerequisites with simultaneous safety."""

    ordered = sorted(fixtures, key=lambda item: (item.kickoff, item.key))
    competition_history: dict[str, list[SimulationFixture]] = defaultdict(list)
    team_history: dict[str, list[SimulationFixture]] = defaultdict(list)
    eligible: set[str] = set()
    covered: set[str] = set()
    for fixture in ordered:
        cutoff = fixture.kickoff - timedelta(minutes=1)
        competition_prior = any(
            item.model_available_at <= cutoff for item in competition_history[fixture.competition]
        )

        def team_ready(team_key: str) -> bool:
            kickoffs = [
                item.kickoff for item in team_history[team_key] if item.model_available_at <= cutoff
            ]
            weights = [
                recency_weight(
                    (cutoff - kickoff).total_seconds() / 86400,
                    MODEL_HISTORY_HALF_LIFE_DAYS,
                )
                for kickoff in kickoffs
            ]
            return effective_sample_size(weights) >= 2.0

        if (
            competition_prior
            and team_ready(fixture.home_team_key)
            and team_ready(fixture.away_team_key)
        ):
            eligible.add(fixture.key)
            covered.update({fixture.home_team_key, fixture.away_team_key} & upcoming_team_keys)
        competition_history[fixture.competition].append(fixture)
        team_history[fixture.home_team_key].append(fixture)
        team_history[fixture.away_team_key].append(fixture)
    return SimulationResult(len(eligible), frozenset(eligible), frozenset(covered))


def select_targeted_candidates(
    *,
    existing: Sequence[SimulationFixture],
    candidates: Sequence[CandidateFixture],
    upcoming_team_keys: frozenset[str],
    threshold: int = HISTORY_SAMPLE_THRESHOLD,
) -> tuple[CandidateFixture, ...]:
    """Return a deterministic one-minimal set for threshold and team overlap.

    The greedy phase prioritises newly covered upcoming teams, then newly
    eligible samples, then direct upcoming-team overlap. A reverse deletion
    pass removes every individually redundant result.
    """

    current_simulation = simulate_basic_eligibility(existing, upcoming_team_keys)
    if current_simulation.eligible_count >= threshold:
        return ()
    deduplicated = {candidate.provider_fixture_id: candidate for candidate in candidates}
    remaining = sorted(
        deduplicated.values(),
        key=lambda item: (item.kickoff, item.competition, item.provider_fixture_id),
    )
    all_simulation = simulate_basic_eligibility(
        [*existing, *(_simulation(candidate) for candidate in remaining)],
        upcoming_team_keys,
    )
    target_eligible = min(threshold, all_simulation.eligible_count)
    target_covered = all_simulation.covered_upcoming_team_keys
    selected: list[CandidateFixture] = []

    while remaining:
        current = simulate_basic_eligibility(
            [*existing, *(_simulation(candidate) for candidate in selected)],
            upcoming_team_keys,
        )
        if (
            current.eligible_count >= target_eligible
            and current.covered_upcoming_team_keys >= target_covered
        ):
            break

        best: CandidateFixture | None = None
        best_score: tuple[int, int, int, float, str] | None = None
        for candidate in remaining:
            trial = simulate_basic_eligibility(
                [
                    *existing,
                    *(_simulation(item) for item in selected),
                    _simulation(candidate),
                ],
                upcoming_team_keys,
            )
            score = (
                len(trial.covered_upcoming_team_keys - current.covered_upcoming_team_keys),
                trial.eligible_count - current.eligible_count,
                len({candidate.home_team_key, candidate.away_team_key} & upcoming_team_keys),
                -candidate.kickoff.timestamp(),
                candidate.provider_fixture_id,
            )
            if best_score is None or score > best_score:
                best, best_score = candidate, score
        assert best is not None
        selected.append(best)
        remaining.remove(best)

    changed = True
    while changed:
        changed = False
        for candidate in tuple(reversed(selected)):
            trial_selected = [item for item in selected if item is not candidate]
            trial = simulate_basic_eligibility(
                [*existing, *(_simulation(item) for item in trial_selected)],
                upcoming_team_keys,
            )
            if (
                trial.eligible_count >= target_eligible
                and trial.covered_upcoming_team_keys >= target_covered
            ):
                selected = trial_selected
                changed = True
    return tuple(sorted(selected, key=lambda item: (item.kickoff, item.provider_fixture_id)))


def _simulation(candidate: CandidateFixture) -> SimulationFixture:
    return SimulationFixture(
        f"highlightly:{candidate.provider_fixture_id}",
        candidate.competition,
        candidate.home_team_key,
        candidate.away_team_key,
        candidate.kickoff,
        candidate.model_available_at,
    )


def _highlightly_request(query: HistoricalQuery) -> AcquisitionRequest:
    return AcquisitionRequest(
        provider="highlightly",
        operation="matches",
        base_url="https://soccer.highlightly.net",
        path="/matches",
        query={
            "limit": query.limit,
            "offset": query.offset,
            "leagueId": query.league_id,
            "season": query.season,
        },
        reason="structured_football_evidence",
        mode=AcquisitionMode.FREE_ONLY,
        cache_policy=CachePolicy(
            timedelta(minutes=30), retain_payload=True, retention_state="LOCAL_EPHEMERAL"
        ),
    )


def _usage_today(connection: psycopg.Connection[Any]) -> tuple[int, int, Decimal]:
    row = connection.execute(
        """SELECT count(*)::int, COALESCE(sum(actual_units), 0)::int,
                  COALESCE(sum(actual_cost), 0)::numeric
           FROM usage_ledger WHERE provider = 'highlightly'
             AND occurred_at >= date_trunc('day', CURRENT_TIMESTAMP)"""
    ).fetchone()
    return int(row[0]), int(row[1]), Decimal(row[2])


def build_preflight(connection: psycopg.Connection[Any]) -> dict[str, object]:
    ledger_records, used_units, cost = _usage_today(connection)
    cache_hits = 0
    for query in TARGETED_QUERIES:
        fingerprint = _highlightly_request(query).fingerprint()
        row = connection.execute(
            "SELECT expires_at > CURRENT_TIMESTAMP FROM provider_response_cache "
            "WHERE request_fingerprint = %s",
            (fingerprint,),
        ).fetchone()
        cache_hits += int(bool(row and row[0]))
    live_requests = len(TARGETED_QUERIES) - cache_hits
    allowance_after = HIGHLIGHTLY_DAILY_ALLOWANCE - used_units - live_requests
    return {
        "policy_version": TARGETED_HISTORY_POLICY_VERSION,
        "mode": "DRY_RUN",
        "operations": [
            {
                "provider": "highlightly",
                "operation": "matches",
                "competition": query.competition,
                "season": query.season,
                "limit": query.limit,
                "offset": query.offset,
                "expected_units": 1,
                "expected_monetary_cost_gbp": "0.00",
            }
            for query in TARGETED_QUERIES
        ],
        "network_requests": live_requests,
        "cache_hits": cache_hits,
        "expected_units": live_requests,
        "used_units_before": used_units,
        "ledger_records_before": ledger_records,
        "local_allowance_after": allowance_after,
        "protected_reserve": HIGHLIGHTLY_PROTECTED_RESERVE,
        "expected_discovered_fixtures_max": len(TARGETED_QUERIES) * TARGETED_PAGE_LIMIT,
        "expected_new_fixture_result_rows_max": len(TARGETED_QUERIES) * TARGETED_PAGE_LIMIT,
        "expected_db_growth_bytes_max": len(TARGETED_QUERIES)
        * TARGETED_PAGE_LIMIT
        * ESTIMATED_RESULT_BYTES,
        "expected_monetary_cost_gbp": "0.00",
        "no_overage_possible": allowance_after >= HIGHLIGHTLY_PROTECTED_RESERVE,
        "allowed": cost == 0 and allowance_after >= HIGHLIGHTLY_PROTECTED_RESERVE,
    }


def _team_key(provider_id: str, mappings: dict[str, UUID]) -> str:
    canonical = mappings.get(provider_id)
    return str(canonical) if canonical else f"highlightly:{provider_id}"


def _provider_team_mappings(connection: psycopg.Connection[Any]) -> dict[str, UUID]:
    return {
        str(provider_id): team_id
        for provider_id, team_id in connection.execute(
            """SELECT provider_entity_id, team_id FROM provider_entity_mappings
               WHERE provider = 'highlightly' AND entity_type = 'TEAM'
                 AND valid_to IS NULL AND team_id IS NOT NULL
                 AND mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')"""
        ).fetchall()
    }


def _existing_simulation_fixtures(
    connection: psycopg.Connection[Any], mappings: dict[str, UUID]
) -> tuple[SimulationFixture, ...]:
    reverse = {team_id: str(team_id) for team_id in mappings.values()}
    rows = connection.execute(
        """WITH active_final AS (
               SELECT result.* FROM fixture_results result
               WHERE result.result_finality = 'FINAL'
                 AND NOT EXISTS (SELECT 1 FROM fixture_results replacement
                                 WHERE replacement.supersedes_result_id = result.id)
           )
           SELECT fixture.id, competition.canonical_name, fixture.home_team_id,
                  fixture.away_team_id, fixture.kickoff_at,
                  COALESCE(availability.model_available_at, result.observed_at)
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           JOIN competitions competition ON competition.id = season.competition_id
           JOIN active_final result ON result.fixture_id = fixture.id
           LEFT JOIN historical_evidence_availability availability
             ON availability.source_domain = 'RESULT'
            AND availability.source_record_id = result.id
           WHERE fixture.fixture_status = 'COMPLETED' AND competition.is_official"""
    ).fetchall()
    return tuple(
        SimulationFixture(
            str(fixture_id),
            competition,
            reverse.get(home_id, str(home_id)),
            reverse.get(away_id, str(away_id)),
            kickoff.astimezone(UTC),
            available.astimezone(UTC),
        )
        for fixture_id, competition, home_id, away_id, kickoff, available in rows
    )


def _upcoming_team_keys(connection: psycopg.Connection[Any]) -> frozenset[str]:
    rows = connection.execute(
        """SELECT home_team_id, away_team_id FROM fixtures
           WHERE fixture_status IN ('SCHEDULED','POSTPONED')
             AND kickoff_at >= CURRENT_TIMESTAMP
           ORDER BY kickoff_at, id LIMIT 12"""
    ).fetchall()
    return frozenset(str(team_id) for row in rows for team_id in row)


def _candidate_from_match(
    match: dict[str, Any], observed_at: datetime, mappings: dict[str, UUID]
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
    target = TARGET_BY_LEAGUE.get(_provider_id(league))
    if target is None or target.canonical_name not in TARGETED_COMPETITIONS:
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
    model_available = max(kickoff + timedelta(hours=8), source_time or kickoff)
    return CandidateFixture(
        _provider_id(match),
        target.canonical_name,
        _team_key(_provider_id(home), mappings),
        _team_key(_provider_id(away), mappings),
        kickoff.astimezone(UTC),
        model_available.astimezone(UTC),
        match,
        observed_at,
    )


def _research_summary(
    connection: psycopg.Connection[Any], *, rebuild: bool = False
) -> dict[str, object]:
    builder = ResearchDatasetBuilder(
        connection,
        persist_feature_snapshots=rebuild,
        reuse_cached_snapshots=not rebuild,
    )
    samples = builder.build()
    audit = builder.eligibility_audit(samples)
    eligible = [sample for sample in samples if sample.eligible]
    audit["eligible_by_competition"] = dict(
        sorted(Counter(sample.competition_name for sample in eligible).items())
    )
    audit["eligible_team_ids"] = sorted(
        {
            str(team_id)
            for sample in eligible
            for team_id in (sample.home_team_id, sample.away_team_id)
        }
    )
    return audit


def coverage_gap_report(connection: psycopg.Connection[Any]) -> dict[str, object]:
    """Quantify active next-12 competition and team history without provider calls."""

    builder = ResearchDatasetBuilder(connection, persist_feature_snapshots=False)
    samples = builder.build()
    eligible = [sample for sample in samples if sample.eligible]
    eligible_competitions = Counter(sample.competition_name for sample in eligible)
    eligible_team_matches = Counter(
        str(team_id)
        for sample in eligible
        for team_id in (sample.home_team_id, sample.away_team_id)
    )
    upcoming = connection.execute(
        """SELECT fixture.id, fixture.kickoff_at, competition.id,
                  competition.canonical_name, fixture.home_team_id,
                  fixture.away_team_id, home.canonical_name, away.canonical_name
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           JOIN competitions competition ON competition.id = season.competition_id
           JOIN teams home ON home.id = fixture.home_team_id
           JOIN teams away ON away.id = fixture.away_team_id
           WHERE fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at >= CURRENT_TIMESTAMP
           ORDER BY fixture.kickoff_at, fixture.id LIMIT 12"""
    ).fetchall()
    feature_engine = FeatureEngine(connection)
    fixtures: list[dict[str, object]] = []
    competition_upcoming = Counter(str(row[3]) for row in upcoming)
    competition_history: dict[str, int] = {}
    for competition in competition_upcoming:
        competition_history[competition] = int(
            connection.execute(
                """SELECT count(DISTINCT fixture.id) FROM fixtures fixture
                   JOIN competition_seasons season ON season.id = fixture.competition_season_id
                   JOIN competitions competition ON competition.id = season.competition_id
                   JOIN fixture_current_results result ON result.fixture_id = fixture.id
                   WHERE competition.canonical_name = %s
                     AND fixture.fixture_status = 'COMPLETED'
                     AND result.result_finality = 'FINAL'""",
                (competition,),
            ).fetchone()[0]
        )

    for fixture_id, kickoff, competition_id, competition, home_id, away_id, home, away in upcoming:
        cutoff = kickoff - timedelta(minutes=1)
        snapshot = feature_engine.build_snapshot(
            fixture_id=fixture_id,
            prediction_timestamp=min(datetime.now(UTC), cutoff),
            prediction_stage=PredictionStage.EARLY,
        )
        forecast_eligible = input_from_feature_snapshot(snapshot).input is not None
        team_rows = []
        for team_id, team_name in ((home_id, home), (away_id, away)):
            canonical_kickoffs = [
                row[0].astimezone(UTC)
                for row in connection.execute(
                    """SELECT DISTINCT fixture.kickoff_at FROM fixtures fixture
                       JOIN fixture_current_results result ON result.fixture_id = fixture.id
                       WHERE fixture.fixture_status = 'COMPLETED'
                         AND result.result_finality = 'FINAL'
                         AND fixture.kickoff_at < %s
                         AND %s IN (fixture.home_team_id, fixture.away_team_id)
                       ORDER BY fixture.kickoff_at""",
                    (kickoff, team_id),
                ).fetchall()
            ]
            admissible_kickoffs = [
                row[0].astimezone(UTC)
                for row in connection.execute(
                    """SELECT DISTINCT fixture.kickoff_at FROM fixtures fixture
                       JOIN fixture_current_results result ON result.fixture_id = fixture.id
                       LEFT JOIN historical_evidence_availability availability
                         ON availability.source_domain = 'RESULT'
                        AND availability.source_record_id = result.id
                       WHERE fixture.fixture_status = 'COMPLETED'
                         AND result.result_finality = 'FINAL'
                         AND fixture.kickoff_at < %s
                         AND COALESCE(availability.model_available_at, result.observed_at) <= %s
                         AND %s IN (fixture.home_team_id, fixture.away_team_id)
                       ORDER BY fixture.kickoff_at""",
                    (kickoff, cutoff, team_id),
                ).fetchall()
            ]
            team_rows.append(
                {
                    "team_id": str(team_id),
                    "team": team_name,
                    "historical_canonical_matches": len(canonical_kickoffs),
                    "m6_admissible_prior_matches": len(admissible_kickoffs),
                    "eligible_sample_appearances": eligible_team_matches[str(team_id)],
                    "appears_in_eligible_set": eligible_team_matches[str(team_id)] > 0,
                    "minimum_additional_prior_matches": minimum_additional_prior_matches(
                        admissible_kickoffs, cutoff
                    ),
                    "strict_b2_b3_fitting_includes_team": eligible_team_matches[str(team_id)] > 0,
                }
            )
        strict_covered = eligible_competitions[str(competition)] > 0 and all(
            bool(team["strict_b2_b3_fitting_includes_team"]) for team in team_rows
        )
        fixtures.append(
            {
                "fixture_id": str(fixture_id),
                "competition_id": str(competition_id),
                "competition": competition,
                "fixture": f"{home} vs {away}",
                "kickoff": kickoff.isoformat(),
                "competition_prior_exists": competition_history[str(competition)] > 0,
                "minimum_additional_competition_matches": int(
                    competition_history[str(competition)] == 0
                ),
                "current_forecast_eligible": forecast_eligible,
                "strict_b2_b3_projected_coverage": strict_covered,
                "teams": team_rows,
            }
        )
    return {
        "research_samples": len(samples),
        "eligible_samples": len(eligible),
        "eligible_by_competition": dict(sorted(eligible_competitions.items())),
        "active_competitions": {
            competition: {
                "completed_canonical_history": competition_history[competition],
                "eligible_history": eligible_competitions[competition],
                "current_upcoming_fixtures": competition_upcoming[competition],
            }
            for competition in sorted(competition_upcoming)
        },
        "upcoming_teams_covered": len(_upcoming_team_keys(connection) & set(eligible_team_matches)),
        "strict_b2_b3_projected_fixtures": sum(
            bool(fixture["strict_b2_b3_projected_coverage"]) for fixture in fixtures
        ),
        "fixtures": fixtures,
    }


def rebuild_targeted_snapshots(connection: psycopg.Connection[Any]) -> dict[str, object]:
    """Append refreshed M4 snapshots only for competitions changed by M13.6."""

    rows = connection.execute(
        "SELECT id FROM competitions WHERE canonical_name = ANY(%s) ORDER BY canonical_name",
        (list(TARGETED_COMPETITIONS),),
    ).fetchall()
    builder = ResearchDatasetBuilder(
        connection,
        persist_feature_snapshots=True,
        reuse_cached_snapshots=False,
    )
    for (competition_id,) in rows:
        builder.build(competition_id=competition_id)
    return _research_summary(connection)


def execute(connection: psycopg.Connection[Any], api_key: str) -> dict[str, object]:
    preflight = build_preflight(connection)
    if not preflight["allowed"]:
        raise RuntimeError("targeted history preflight did not protect the free-tier reserve")
    before = _research_summary(connection)
    database_before = hosted_database_status(connection)
    mappings = _provider_team_mappings(connection)
    existing = _existing_simulation_fixtures(connection, mappings)
    upcoming = _upcoming_team_keys(connection)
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
    candidates: list[CandidateFixture] = []
    acquisition_results = []
    for query in TARGETED_QUERIES:
        result = adapter.matches(
            limit=query.limit,
            offset=query.offset,
            league_id=query.league_id,
            season=query.season,
            mode=AcquisitionMode.FREE_ONLY,
        )
        acquisition_results.append(result)
        if result.status not in {
            AcquisitionStatus.SUCCESS_DATA,
            AcquisitionStatus.SUCCESS_EMPTY,
            AcquisitionStatus.CACHE_HIT,
        }:
            continue
        for match in _rows(result.payload):
            candidate = _candidate_from_match(match, result.observed_at, mappings)
            if candidate is not None:
                candidates.append(candidate)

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
        candidate
        for candidate in candidates
        if candidate.provider_fixture_id not in existing_provider_ids
    ]
    selected = select_targeted_candidates(
        existing=existing,
        candidates=candidates,
        upcoming_team_keys=upcoming,
    )
    ingestion = HistoricalIngestionService(connection)
    added = 0
    for candidate in selected:
        fixture_id = persist_highlightly_fixture(connection, candidate.payload)
        if fixture_id is None:
            continue
        if ingestion.ingest_completed_result(
            fixture_id=fixture_id,
            provider="highlightly",
            match=candidate.payload,
            observed_at=candidate.observed_at,
        ):
            added += 1

    after = rebuild_targeted_snapshots(connection)
    database_after = hosted_database_status(connection)
    requests = sum(result.provider_request_id is not None for result in acquisition_results)
    cache_hits = sum(result.cache_state.value == "HIT" for result in acquisition_results)
    units = sum(result.request_units for result in acquisition_results)
    newly_eligible = int(after["eligible_samples"]) - int(before["eligible_samples"])
    before_teams = set(before["eligible_team_ids"])
    after_teams = set(after["eligible_team_ids"])
    newly_covered = len((after_teams - before_teams) & upcoming)
    return {
        "policy_version": TARGETED_HISTORY_POLICY_VERSION,
        "preflight": preflight,
        "candidate_results_discovered": len(candidates),
        "selected_results": len(selected),
        "results_added": added,
        "provider": {
            "highlightly": {
                "network_requests": requests,
                "cache_hits": cache_hits,
                "units": units,
                "monetary_cost_gbp": "0.00",
            }
        },
        "research_before": before,
        "research_after": after,
        "newly_eligible_samples": newly_eligible,
        "newly_covered_upcoming_teams": newly_covered,
        "requests_per_newly_eligible_sample": (
            round(requests / newly_eligible, 6) if newly_eligible else None
        ),
        "units_per_newly_eligible_sample": (
            round(units / newly_eligible, 6) if newly_eligible else None
        ),
        "requests_per_newly_covered_upcoming_team": (
            round(requests / newly_covered, 6) if newly_covered else None
        ),
        "database_before": database_before,
        "database_after": database_after,
        "threshold_reached": int(after["eligible_samples"]) >= HISTORY_SAMPLE_THRESHOLD,
        "state": (
            "READY_FOR_MODEL_SELECTION_RESEARCH"
            if int(after["eligible_samples"]) >= HISTORY_SAMPLE_THRESHOLD
            else "INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION"
        ),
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
        print(json.dumps(preflight, indent=2, sort_keys=True))
        if not args.live:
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
