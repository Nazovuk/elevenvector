"""Controlled M9.6 hosted-data bootstrap; dry-run is the default.

All live HTTP execution is delegated to the M2 acquisition service. Provider
payloads reach canonical tables only through the M3/M8 normalization services.
"""
# ruff: noqa: E501

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .acquisition import (
    AcquisitionMode,
    AcquisitionResult,
    AcquisitionService,
    AcquisitionStatus,
    QuotaPolicy,
    QuotaState,
    UrllibTransport,
)
from .adapters import HighlightlyAdapter, OddsApiIoAdapter
from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration
from .decision import (
    CostStatus,
    DailyDecisionRun,
    DecisionService,
    EnrichmentProvider,
    PoolMode,
    ProviderCostSummary,
    RunMode,
)
from .identity import IdentityResolutionState, ProviderEntityType
from .ingestion import (
    HistoricalIngestionCoordinator,
    HistoricalIngestionService,
    HistoricalProviderPayload,
)
from .market import (
    CanonicalFixtureIdentity,
    EvidenceScope,
    Market,
    MarketService,
    MarketSnapshot,
    ProviderEventIdentity,
    ReconciledMarketContext,
    SourceProvider,
    VerifiedFixtureMapping,
    WilliamHillEvidenceObservation,
    WilliamHillEvidenceState,
    normalize_odds_api_io_moneyline,
    reconcile_provider_event,
)
from .persistence import PostgresAcquisitionStore, ProviderMappingWrite, write_provider_mapping
from .research import ResearchDatasetBuilder, ResearchStatus

BOOTSTRAP_POLICY_VERSION = "hosted-bootstrap-v1.0.0-free-only"
IDENTITY_MAPPING_VERSION = "hosted-bootstrap-identity-v1.0.0"
NEON_STORAGE_BUDGET_BYTES = 500_000_000
HISTORY_SAMPLE_THRESHOLD = 120
MAX_HISTORY_FIXTURES = 10
MAX_ODDS_BATCHES = 3


@dataclass(frozen=True)
class CompetitionTarget:
    canonical_name: str
    association_code: str
    tier: int
    highlightly_league_id: str
    history_offset: int | None = None


TARGETS = (
    CompetitionTarget("Championship", "GB-ENG", 2, "34824"),
    CompetitionTarget("2. Bundesliga", "DE", 2, "68013", 100),
    CompetitionTarget("Ligue 2", "FR", 2, "53546", 100),
    CompetitionTarget("K League 1", "KR", 1, "249276"),
)
TARGET_BY_LEAGUE = {target.highlightly_league_id: target for target in TARGETS}
HISTORY_TARGETS = tuple(target for target in TARGETS if target.history_offset is not None)


class BootstrapMode(StrEnum):
    DRY_RUN = "DRY_RUN"
    LIVE = "LIVE"


@dataclass(frozen=True)
class PlannedOperation:
    provider: str
    operation: str
    estimated_units: int
    cached_units: int
    allowance_units: int
    reserve: int
    known_remaining: int | None
    cumulative_planned_live_units: int
    monetary_cost_gbp: str = "0.00"

    @property
    def planned_live_units(self) -> int:
        return max(0, self.estimated_units - self.cached_units)

    @property
    def reserve_after(self) -> int | None:
        if self.known_remaining is None:
            return None
        return self.known_remaining - self.cumulative_planned_live_units

    @property
    def projected_allowance_after(self) -> int:
        return self.allowance_units - self.cumulative_planned_live_units

    @property
    def allowed(self) -> bool:
        known_quota_safe = self.reserve_after is None or self.reserve_after >= self.reserve
        return (
            self.monetary_cost_gbp == "0.00"
            and self.projected_allowance_after >= self.reserve
            and known_quota_safe
        )


@dataclass(frozen=True)
class BootstrapPlan:
    policy_version: str
    mode: BootstrapMode
    report_date: date
    window_days: int
    target_competitions: tuple[str, ...]
    operations: tuple[PlannedOperation, ...]
    expected_canonical_records: dict[str, int]
    completed_history_skips: int
    expected_monetary_cost_gbp: str = "0.00"
    automatic_paid_operations: str = "BLOCKED"

    @property
    def allowed(self) -> bool:
        return self.expected_monetary_cost_gbp == "0.00" and all(
            operation.allowed for operation in self.operations
        )

    def safe_dict(self) -> dict[str, object]:
        operations = []
        for item in self.operations:
            value = asdict(item)
            value.update(
                {
                    "planned_live_units": item.planned_live_units,
                    "reserve_after": item.reserve_after,
                    "projected_allowance_after": item.projected_allowance_after,
                    "allowed": item.allowed,
                }
            )
            operations.append(value)
        return {
            "policy_version": self.policy_version,
            "mode": self.mode.value,
            "report_date": self.report_date.isoformat(),
            "window_days": self.window_days,
            "target_competitions": list(self.target_competitions),
            "operations": operations,
            "expected_canonical_records": self.expected_canonical_records,
            "completed_history_skips": self.completed_history_skips,
            "expected_monetary_cost_gbp": self.expected_monetary_cost_gbp,
            "automatic_paid_operations": self.automatic_paid_operations,
            "allowed": self.allowed,
        }


def build_bootstrap_plan(
    *,
    report_date: date,
    window_days: int,
    known_remaining: dict[str, int | None] | None = None,
    cached_units: dict[tuple[str, str], int] | None = None,
    completed_history_skips: int = 0,
    mode: BootstrapMode = BootstrapMode.DRY_RUN,
) -> BootstrapPlan:
    if not 1 <= window_days <= 7:
        raise ValueError("window_days must be between 1 and 7")
    remaining = {
        "highlightly": None,
        "odds_api_io": None,
        "the_odds_api": None,
        **(known_remaining or {}),
    }
    cached = cached_units or {}
    historical = max(0, MAX_HISTORY_FIXTURES - completed_history_skips)
    specs = (
        ("highlightly", "current_fixture_dates", window_days + 1, 100, 20),
        ("highlightly", "historical_fixture_discovery", len(HISTORY_TARGETS), 100, 20),
        ("highlightly", "historical_domains", MAX_HISTORY_FIXTURES * 3, 100, 20),
        ("odds_api_io", "william_hill_event_discovery", 1, 500, 100),
        ("odds_api_io", "william_hill_moneyline_batches", MAX_ODDS_BATCHES, 500, 100),
        ("the_odds_api", "selective_binary_markets", 0, 500, 250),
    )
    cumulative: dict[str, int] = {}
    operations_list: list[PlannedOperation] = []
    for provider, operation, units, allowance, reserve in specs:
        cached_for_operation = min(units, cached.get((provider, operation), 0))
        cumulative[provider] = cumulative.get(provider, 0) + max(0, units - cached_for_operation)
        operations_list.append(
            PlannedOperation(
                provider,
                operation,
                units,
                cached_for_operation,
                allowance,
                reserve,
                remaining.get(provider),
                cumulative[provider],
            )
        )
    operations = tuple(operations_list)
    return BootstrapPlan(
        BOOTSTRAP_POLICY_VERSION,
        mode,
        report_date,
        window_days,
        tuple(target.canonical_name for target in TARGETS),
        operations,
        {
            "upcoming_fixtures_estimate": 40,
            "completed_history_max_new": historical,
            "historical_domain_rows_estimate": historical * 4,
            "william_hill_1x2_max_fixtures": MAX_ODDS_BATCHES * 10,
        },
        completed_history_skips,
    )


def _rows(payload: object) -> list[dict[str, Any]]:
    value = payload.get("data", payload) if isinstance(payload, dict) else payload
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _aware_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("provider fixture date is missing")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("provider fixture date must be timezone-aware")
    return parsed.astimezone(UTC)


def _fixture_status(match: dict[str, Any]) -> str:
    state = match.get("state")
    value = state.get("description") if isinstance(state, dict) else state
    return {
        "finished": "COMPLETED",
        "completed": "COMPLETED",
        "not started": "SCHEDULED",
        "scheduled": "SCHEDULED",
        "postponed": "POSTPONED",
        "cancelled": "CANCELLED",
        "canceled": "CANCELLED",
        "in progress": "IN_PROGRESS",
        "live": "IN_PROGRESS",
        "abandoned": "ABANDONED",
    }.get(str(value).strip().casefold(), "UNKNOWN")


def _provider_id(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("id")
    if value is None or not str(value).strip():
        raise ValueError("provider identity is missing")
    return str(value)


def _provider_name(value: object) -> str:
    if not isinstance(value, dict) or not isinstance(value.get("name"), str):
        raise ValueError("provider name is missing")
    name = value["name"].strip()
    if not name:
        raise ValueError("provider name is missing")
    return name


def _mapping_target(
    connection: psycopg.Connection[Any], provider: str, entity_type: str, provider_id: str
) -> tuple[UUID | None, str] | None:
    column = {
        "COMPETITION": "competition_id",
        "COMPETITION_SEASON": "competition_season_id",
        "TEAM": "team_id",
        "FIXTURE": "fixture_id",
    }[entity_type]
    return connection.execute(
        f"SELECT {column}, mapping_state FROM provider_entity_mappings "
        "WHERE provider = %s AND entity_type = %s AND provider_entity_id = %s AND valid_to IS NULL",
        (provider, entity_type, provider_id),
    ).fetchone()


def _ensure_mapping(
    connection: psycopg.Connection[Any],
    *,
    provider: str,
    entity_type: ProviderEntityType,
    provider_id: str,
    canonical_id: UUID,
    state: IdentityResolutionState = IdentityResolutionState.AUTO_HIGH_CONFIDENCE,
    evidence: dict[str, object],
) -> UUID:
    existing = _mapping_target(connection, provider, entity_type.value, provider_id)
    if existing:
        if existing[0] != canonical_id or existing[1] not in {
            "VERIFIED",
            "AUTO_HIGH_CONFIDENCE",
            "AUTO_PROVISIONAL",
        }:
            raise ValueError("existing provider identity is not safely compatible")
        row = connection.execute(
            "SELECT id FROM provider_entity_mappings WHERE provider = %s AND entity_type = %s "
            "AND provider_entity_id = %s AND valid_to IS NULL",
            (provider, entity_type.value, provider_id),
        ).fetchone()
        return row[0]
    result = write_provider_mapping(
        connection,
        ProviderMappingWrite(
            provider=provider,
            entity_type=entity_type,
            provider_entity_id=provider_id,
            state=state,
            mapping_version=IDENTITY_MAPPING_VERSION,
            canonical_entity_id=canonical_id,
            confidence=1 if state is IdentityResolutionState.VERIFIED else Decimal("0.99"),
            evidence=evidence,
        ),
    )
    if result.mapping_id is None:
        raise ValueError("provider mapping could not be created")
    return result.mapping_id


def _ensure_competition(
    connection: psycopg.Connection[Any], target: CompetitionTarget, season_label: str
) -> tuple[UUID, UUID]:
    row = connection.execute(
        "SELECT id FROM competitions WHERE canonical_name = %s AND association_code = %s "
        "AND competition_type = 'DOMESTIC_LEAGUE' AND tier = %s ORDER BY created_at LIMIT 1",
        (target.canonical_name, target.association_code, target.tier),
    ).fetchone()
    competition_id = (
        row[0]
        if row
        else connection.execute(
            "INSERT INTO competitions (canonical_name, association_code, competition_type, tier, coverage_status, is_official) "
            "VALUES (%s, %s, 'DOMESTIC_LEAGUE', %s, 'ACTIVE', TRUE) RETURNING id",
            (target.canonical_name, target.association_code, target.tier),
        ).fetchone()[0]
    )
    _ensure_mapping(
        connection,
        provider="highlightly",
        entity_type=ProviderEntityType.COMPETITION,
        provider_id=target.highlightly_league_id,
        canonical_id=competition_id,
        evidence={"source": BOOTSTRAP_POLICY_VERSION, "match": "EXACT_PROVIDER_LEAGUE_ID"},
    )
    season = connection.execute(
        "SELECT id FROM competition_seasons WHERE competition_id = %s AND season_label = %s",
        (competition_id, season_label),
    ).fetchone()
    season_id = (
        season[0]
        if season
        else connection.execute(
            "INSERT INTO competition_seasons (competition_id, season_label) VALUES (%s, %s) RETURNING id",
            (competition_id, season_label),
        ).fetchone()[0]
    )
    _ensure_mapping(
        connection,
        provider="highlightly",
        entity_type=ProviderEntityType.COMPETITION_SEASON,
        provider_id=f"{target.highlightly_league_id}:{season_label}",
        canonical_id=season_id,
        evidence={"source": BOOTSTRAP_POLICY_VERSION, "season": season_label},
    )
    return competition_id, season_id


def _ensure_team(connection: psycopg.Connection[Any], team: dict[str, Any], country: str) -> UUID:
    provider_id, name = _provider_id(team), _provider_name(team)
    existing = _mapping_target(connection, "highlightly", "TEAM", provider_id)
    if existing:
        if existing[0] is None or existing[1] not in {
            "VERIFIED",
            "AUTO_HIGH_CONFIDENCE",
            "AUTO_PROVISIONAL",
        }:
            raise ValueError("team provider identity is unresolved or conflicted")
        return existing[0]
    row = connection.execute(
        "SELECT id FROM teams WHERE canonical_name = %s AND country_code = %s "
        "AND team_class = 'SENIOR_MEN' ORDER BY created_at LIMIT 1",
        (name, country),
    ).fetchone()
    team_id = (
        row[0]
        if row
        else connection.execute(
            "INSERT INTO teams (canonical_name, country_code, team_class) VALUES (%s, %s, 'SENIOR_MEN') RETURNING id",
            (name, country),
        ).fetchone()[0]
    )
    _ensure_mapping(
        connection,
        provider="highlightly",
        entity_type=ProviderEntityType.TEAM,
        provider_id=provider_id,
        canonical_id=team_id,
        evidence={"source": BOOTSTRAP_POLICY_VERSION, "provider_name": name},
    )
    return team_id


def persist_highlightly_fixture(
    connection: psycopg.Connection[Any], match: dict[str, Any]
) -> UUID | None:
    league = match.get("league")
    if not isinstance(league, dict):
        return None
    target = TARGET_BY_LEAGUE.get(_provider_id(league))
    if target is None or str(league.get("name")) != target.canonical_name:
        return None
    provider_fixture_id = _provider_id(match)
    existing = _mapping_target(connection, "highlightly", "FIXTURE", provider_fixture_id)
    if existing:
        if existing[0] is None or existing[1] not in {
            "VERIFIED",
            "AUTO_HIGH_CONFIDENCE",
            "AUTO_PROVISIONAL",
        }:
            return None
        return existing[0]
    _, season_id = _ensure_competition(connection, target, str(league.get("season")))
    home, away = match.get("homeTeam"), match.get("awayTeam")
    if not isinstance(home, dict) or not isinstance(away, dict):
        return None
    home_id = _ensure_team(connection, home, target.association_code)
    away_id = _ensure_team(connection, away, target.association_code)
    fixture_id = connection.execute(
        "INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status, round_label) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (
            season_id,
            home_id,
            away_id,
            _aware_datetime(match.get("date")),
            _fixture_status(match),
            match.get("round"),
        ),
    ).fetchone()[0]
    _ensure_mapping(
        connection,
        provider="highlightly",
        entity_type=ProviderEntityType.FIXTURE,
        provider_id=provider_fixture_id,
        canonical_id=fixture_id,
        evidence={
            "source": BOOTSTRAP_POLICY_VERSION,
            "identity": "EXACT_LEAGUE_TEAM_ORIENTATION_KICKOFF",
        },
    )
    return fixture_id


def _success(result: AcquisitionResult) -> bool:
    return result.status in {
        AcquisitionStatus.SUCCESS_DATA,
        AcquisitionStatus.SUCCESS_EMPTY,
        AcquisitionStatus.CACHE_HIT,
    }


def _name_from_event(event: dict[str, Any], side: str) -> str | None:
    for key in (f"{side}Team", side, f"{side}_team"):
        value = event.get(key)
        if isinstance(value, dict):
            value = value.get("name")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


class BootstrapExecutor:
    def __init__(self, connection: psycopg.Connection[Any], environment: dict[str, str]) -> None:
        self.connection = connection
        store = PostgresAcquisitionStore(connection)
        used = self._provider_usage_today()
        self.acquisition = AcquisitionService(
            UrllibTransport(),
            store=store,
            quota_policies={
                "highlightly": QuotaPolicy("highlightly", reserve_units=20),
                "odds_api_io": QuotaPolicy("odds_api_io", reserve_units=100),
                "the_odds_api": QuotaPolicy("the_odds_api", reserve_units=250),
            },
            quota_states={
                "highlightly": QuotaState(remaining=max(0, 100 - used["highlightly"])),
                "odds_api_io": QuotaState(remaining=max(0, 500 - used["odds_api_io"])),
                "the_odds_api": QuotaState(remaining=max(0, 500 - used["the_odds_api"])),
            },
            max_attempts=1,
        )
        self.highlightly = HighlightlyAdapter(
            self.acquisition, environment.get("HIGHLIGHTLY_API_KEY")
        )
        self.odds_api_io = OddsApiIoAdapter(self.acquisition, environment.get("ODDS_API_IO_KEY"))

    def _provider_usage_today(self) -> dict[str, int]:
        rows = self.connection.execute(
            "SELECT provider, COALESCE(sum(actual_units), 0)::int FROM usage_ledger "
            "WHERE occurred_at >= date_trunc('day', CURRENT_TIMESTAMP) GROUP BY provider"
        ).fetchall()
        used = {"highlightly": 0, "odds_api_io": 0, "the_odds_api": 0}
        used.update({str(provider).lower(): int(units) for provider, units in rows})
        return used

    def execute(self, *, plan: BootstrapPlan) -> dict[str, object]:
        if not plan.allowed or plan.expected_monetary_cost_gbp != "0.00":
            raise RuntimeError("bootstrap plan failed the free-only preflight")
        current = self._current_fixtures(plan.report_date, plan.window_days)
        historical = self._historical_fixtures()
        markets = self._markets(current, plan.report_date, plan.window_days)
        self.connection.execute(
            "DELETE FROM provider_response_cache WHERE retention_state = 'LOCAL_EPHEMERAL' "
            "AND expires_at < CURRENT_TIMESTAMP"
        )
        research = hosted_research_progress(self.connection)
        self._persist_cost_summary(plan, len(current))
        return {
            "mode": BootstrapMode.LIVE.value,
            "policy_version": BOOTSTRAP_POLICY_VERSION,
            "current_fixtures_persisted": len(current),
            "historical_fixtures_ingested": historical,
            "market_snapshots_persisted": markets,
            "research_progress": research,
            "provider_usage": self._safe_usage_report(),
            "database": hosted_database_status(self.connection),
            "monetary_cost_gbp": "0.00",
        }

    def _current_fixtures(self, start: date, window_days: int) -> set[UUID]:
        fixtures: set[UUID] = set()
        for offset in range(window_days + 1):
            day = start + timedelta(days=offset)
            result = self.highlightly.matches(
                limit=100, date=day.isoformat(), mode=AcquisitionMode.FREE_ONLY
            )
            if not _success(result):
                continue
            for match in _rows(result.payload):
                fixture_id = persist_highlightly_fixture(self.connection, match)
                if fixture_id is not None:
                    fixtures.add(fixture_id)
        return fixtures

    def _historical_fixtures(self) -> int:
        candidates: list[tuple[UUID, dict[str, Any]]] = []
        per_target = MAX_HISTORY_FIXTURES // len(HISTORY_TARGETS)
        for target in HISTORY_TARGETS:
            result = self.highlightly.matches(
                limit=100,
                offset=target.history_offset or 0,
                league_id=target.highlightly_league_id,
                season=2026,
                mode=AcquisitionMode.FREE_ONLY,
            )
            if not _success(result):
                continue
            matches = sorted(
                (match for match in _rows(result.payload) if _fixture_status(match) == "COMPLETED"),
                key=lambda item: _aware_datetime(item.get("date")),
                reverse=True,
            )[:per_target]
            for match in matches:
                fixture_id = persist_highlightly_fixture(self.connection, match)
                if fixture_id is not None:
                    candidates.append((fixture_id, match))

        service = HistoricalIngestionService(self.connection)
        coordinator = HistoricalIngestionCoordinator(service)
        ingested = 0
        for fixture_id, match in candidates[:MAX_HISTORY_FIXTURES]:
            provider_fixture_id = _provider_id(match)

            def acquire(domains: tuple[object, ...]) -> HistoricalProviderPayload:
                del domains
                stats = self.highlightly.statistics(
                    provider_fixture_id, mode=AcquisitionMode.FREE_ONLY
                )
                lineups = self.highlightly.lineups(
                    provider_fixture_id, mode=AcquisitionMode.FREE_ONLY
                )
                box = self.highlightly.box_score(
                    provider_fixture_id, mode=AcquisitionMode.FREE_ONLY
                )
                if not all(_success(item) for item in (stats, lineups, box)):
                    raise RuntimeError("historical provider domains did not complete safely")
                return HistoricalProviderPayload(
                    match=match,
                    statistics=stats.payload,
                    lineups=lineups.payload if isinstance(lineups.payload, dict) else {},
                    box_score=box.payload,
                )

            if coordinator.acquire_and_ingest_if_needed(
                fixture_id=fixture_id,
                provider="highlightly",
                observed_at=datetime.now(UTC),
                acquire=acquire,
            ):
                ingested += 1
        return ingested

    def _markets(self, fixture_ids: set[UUID], start: date, window_days: int) -> int:
        if not fixture_ids:
            return 0
        discovery = self.odds_api_io.william_hill_events(
            from_date=start.isoformat(),
            to_date=(start + timedelta(days=window_days)).isoformat(),
            mode=AcquisitionMode.FREE_ONLY,
        )
        if not _success(discovery):
            return 0
        events = _rows(discovery.payload)
        fixtures = self.connection.execute(
            """SELECT fixture.id, competition.id, fixture.home_team_id, fixture.away_team_id,
                      home.canonical_name, away.canonical_name, fixture.kickoff_at
               FROM fixtures AS fixture
               JOIN competition_seasons season ON season.id = fixture.competition_season_id
               JOIN competitions competition ON competition.id = season.competition_id
               JOIN teams home ON home.id = fixture.home_team_id
               JOIN teams away ON away.id = fixture.away_team_id
               WHERE fixture.id = ANY(%s)""",
            (list(fixture_ids),),
        ).fetchall()
        contexts: list[ReconciledMarketContext] = []
        for fixture in fixtures:
            fixture_identity = CanonicalFixtureIdentity(*fixture)
            for event in events:
                home, away = _name_from_event(event, "home"), _name_from_event(event, "away")
                if (
                    home != fixture_identity.home_team_name
                    or away != fixture_identity.away_team_name
                ):
                    continue
                try:
                    event_kickoff = _aware_datetime(event.get("date") or event.get("commence_time"))
                except ValueError:
                    continue
                if abs(event_kickoff - fixture_identity.kickoff_at.astimezone(UTC)) > timedelta(
                    minutes=10
                ):
                    continue
                provider_event_id = _provider_id(event)
                mapping_id = _ensure_mapping(
                    self.connection,
                    provider="ODDS_API_IO",
                    entity_type=ProviderEntityType.FIXTURE,
                    provider_id=provider_event_id,
                    canonical_id=fixture_identity.fixture_id,
                    state=IdentityResolutionState.VERIFIED,
                    evidence={
                        "source": BOOTSTRAP_POLICY_VERSION,
                        "identity": "EXACT_NAMES_ORIENTATION_KICKOFF",
                    },
                )
                mapping = VerifiedFixtureMapping(
                    mapping_id,
                    SourceProvider.ODDS_API_IO,
                    provider_event_id,
                    fixture_identity.fixture_id,
                )
                event_identity = ProviderEventIdentity(
                    SourceProvider.ODDS_API_IO,
                    provider_event_id,
                    fixture_identity.competition_id,
                    fixture_identity.home_team_id,
                    fixture_identity.away_team_id,
                    home,
                    away,
                    event_kickoff,
                )
                contexts.append(reconcile_provider_event(fixture_identity, mapping, event_identity))
                break
        service = MarketService(self.connection)
        persisted = 0
        for index in range(0, min(len(contexts), MAX_ODDS_BATCHES * 10), 10):
            batch = contexts[index : index + 10]
            result = self.odds_api_io.william_hill_moneyline(
                tuple(context.mapping.provider_event_id for context in batch),
                mode=AcquisitionMode.FREE_ONLY,
            )
            if not _success(result):
                continue
            for context in batch:
                fixture_evidence = WilliamHillEvidenceObservation.create(
                    fixture_id=context.fixture.fixture_id,
                    scope=EvidenceScope.FIXTURE,
                    market=None,
                    state=WilliamHillEvidenceState.CONFIRMED,
                    reason_code="WILLIAM_HILL_FIXTURE_OBSERVED",
                    source_provider=SourceProvider.ODDS_API_IO,
                    provider_event_id=context.mapping.provider_event_id,
                    provider_fixture_mapping_id=context.mapping.id,
                    observed_at=result.observed_at,
                    retrieved_at=result.observed_at,
                )
                service.persist_evidence(fixture_evidence)
                normalized = normalize_odds_api_io_moneyline(result, context)
                for evidence in normalized.evidence:
                    service.persist_evidence(evidence)
                for quote in normalized.quotes:
                    service.persist_quote(quote)
                if normalized.quotes:
                    service.persist_market_snapshot(
                        MarketSnapshot.create(
                            fixture=context.fixture,
                            market=Market.MATCH_RESULT_1X2,
                            quotes=normalized.quotes,
                            as_of=result.observed_at,
                        )
                    )
                    persisted += 1
        return persisted

    def _safe_usage_report(self) -> list[dict[str, object]]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT provider, count(*) AS requests,
                          COALESCE(sum(actual_units), 0)::int AS units,
                          COALESCE(sum(actual_cost), 0)::numeric AS cost,
                          count(*) FILTER (WHERE cache_status = 'HIT') AS cache_hits
                   FROM usage_ledger
                   WHERE occurred_at >= date_trunc('day', CURRENT_TIMESTAMP)
                   GROUP BY provider ORDER BY provider"""
            )
            return [
                {
                    "provider": row["provider"],
                    "requests_or_cache_records": row["requests"],
                    "units": row["units"],
                    "cache_hits": row["cache_hits"],
                    "monetary_cost_gbp": f"{Decimal(row['cost']):.2f}",
                }
                for row in cursor.fetchall()
            ]

    def _persist_cost_summary(self, plan: BootstrapPlan, s0_count: int) -> None:
        now = datetime.now(UTC)
        run = DailyDecisionRun.create(
            report_date=plan.report_date,
            as_of=now,
            mode=RunMode.PRODUCTION,
            pool_mode=PoolMode.AUTOMATIC,
            s0_count=s0_count,
            s1_retained_count=0,
            s2_candidate_count=0,
            candidate_count=0,
            actionable_count=0,
            primary_count=0,
            production_status="NO_PRODUCTION_CHAMPION",
        )
        service = DecisionService(self.connection)
        service.persist_run(run)
        provider_map = {
            "highlightly": EnrichmentProvider.HIGHLIGHTLY,
            "odds_api_io": EnrichmentProvider.ODDS_API_IO,
            "the_odds_api": EnrichmentProvider.THE_ODDS_API,
        }
        planned = {
            provider: sum(
                operation.planned_live_units
                for operation in plan.operations
                if operation.provider == provider
            )
            for provider in provider_map
        }
        rows = {
            row[0]: row[1:]
            for row in self.connection.execute(
                """SELECT provider, COALESCE(sum(actual_units), 0)::int,
                          count(*) FILTER (WHERE cache_status = 'HIT')::int,
                          count(*) FILTER (WHERE cache_status <> 'HIT')::int
                   FROM usage_ledger WHERE occurred_at >= date_trunc('day', CURRENT_TIMESTAMP)
                   GROUP BY provider"""
            ).fetchall()
        }
        limits = {"highlightly": (100, 20), "odds_api_io": (500, 100), "the_odds_api": (500, 250)}
        for name, provider in provider_map.items():
            used, cache_hits, requests = rows.get(name, (0, 0, 0))
            limit, reserve = limits[name]
            remaining = max(0, limit - used)
            status = CostStatus.RESERVE_PRESSURE if remaining <= reserve else CostStatus.OK
            service.persist_cost_summary(
                run.id,
                ProviderCostSummary(
                    provider,
                    used,
                    planned[name],
                    remaining,
                    reserve,
                    cache_hits,
                    requests,
                    0,
                    Decimal("0.00"),
                    status,
                ),
            )


REQUIRED_TABLES = frozenset(
    {
        "competitions",
        "competition_seasons",
        "teams",
        "fixtures",
        "provider_entity_mappings",
        "provider_response_cache",
        "provider_requests",
        "usage_ledger",
        "fixture_ingestion_states",
        "fixture_results",
        "feature_snapshots",
        "model_artifacts",
        "prediction_snapshots",
        "william_hill_evidence_observations",
        "market_quote_observations",
        "market_snapshots",
        "daily_decision_runs",
        "decision_snapshots",
        "decision_cost_summaries",
        "player_impact_snapshots",
        "player_availability_observations",
        "expected_xi_snapshots",
        "expected_xi_players",
        "prediction_xi_adjustments",
    }
)


def hosted_research_progress(connection: psycopg.Connection[Any]) -> dict[str, object]:
    completed = connection.execute(
        "SELECT count(*) FROM fixtures WHERE fixture_status = 'COMPLETED'"
    ).fetchone()[0]
    try:
        samples = ResearchDatasetBuilder(connection, persist_feature_snapshots=False).build()
        eligible = sum(sample.status is ResearchStatus.OK for sample in samples)
        sample_count = len(samples)
    except (ValueError, psycopg.Error):
        eligible, sample_count = 0, 0
    return {
        "canonical_completed_fixtures": completed,
        "research_samples": sample_count,
        "eligible_samples": eligible,
        "required_threshold": HISTORY_SAMPLE_THRESHOLD,
        "gap_remaining": max(0, HISTORY_SAMPLE_THRESHOLD - eligible),
        "state": "READY_FOR_MODEL_RESEARCH_RERUN"
        if eligible >= HISTORY_SAMPLE_THRESHOLD
        else "INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION",
    }


def hosted_database_status(connection: psycopg.Connection[Any]) -> dict[str, object]:
    migrations = connection.execute(
        "SELECT version FROM schema_migrations ORDER BY version"
    ).fetchall()
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    database_size = int(
        connection.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    )
    largest = connection.execute(
        """SELECT relname, pg_total_relation_size(relid)::bigint
           FROM pg_catalog.pg_statio_user_tables
           ORDER BY pg_total_relation_size(relid) DESC, relname LIMIT 10"""
    ).fetchall()
    counts = {
        table: int(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        for table in (
            "competitions",
            "teams",
            "fixtures",
            "fixture_results",
            "provider_requests",
            "usage_ledger",
            "market_quote_observations",
            "market_snapshots",
            "william_hill_evidence_observations",
            "daily_decision_runs",
            "decision_snapshots",
            "decision_cost_summaries",
        )
        if table in tables
    }
    provider_requests = connection.execute(
        """SELECT provider, operation, result_state, count(*)::int
           FROM provider_requests
           GROUP BY provider, operation, result_state
           ORDER BY provider, operation, result_state"""
    ).fetchall()
    usage = connection.execute(
        """SELECT provider, endpoint_or_model, cache_status,
                  count(*)::int, COALESCE(sum(actual_units), 0)::int,
                  COALESCE(sum(actual_cost), 0)::numeric
           FROM usage_ledger
           GROUP BY provider, endpoint_or_model, cache_status
           ORDER BY provider, endpoint_or_model, cache_status"""
    ).fetchall()
    ingestion = connection.execute(
        """SELECT domain, state, count(*)::int
           FROM fixture_ingestion_states
           GROUP BY domain, state ORDER BY domain, state"""
    ).fetchall()
    linked_requests = int(
        connection.execute(
            "SELECT count(*) FROM provider_requests WHERE usage_operation_id IS NOT NULL"
        ).fetchone()[0]
    )
    fixture_preview = connection.execute(
        """SELECT fixture.id, fixture.kickoff_at, competition.canonical_name,
                  home.canonical_name, away.canonical_name, fixture.fixture_status
           FROM fixtures AS fixture
           JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
           JOIN competitions AS competition ON competition.id = season.competition_id
           JOIN teams AS home ON home.id = fixture.home_team_id
           JOIN teams AS away ON away.id = fixture.away_team_id
           ORDER BY fixture.kickoff_at DESC, fixture.id LIMIT 10"""
    ).fetchall()
    return {
        "migrations": [row[0] for row in migrations],
        "required_tables_present": sorted(REQUIRED_TABLES & tables),
        "missing_required_tables": sorted(REQUIRED_TABLES - tables),
        "schema_integrity": "OK" if REQUIRED_TABLES <= tables else "INCOMPLETE",
        "database_size_bytes": database_size,
        "storage_budget_bytes": NEON_STORAGE_BUDGET_BYTES,
        "storage_used_percent": round(database_size * 100 / NEON_STORAGE_BUDGET_BYTES, 4),
        "largest_tables": [{"table": name, "bytes": size} for name, size in largest],
        "canonical_counts": counts,
        "provider_request_summary": [
            {
                "provider": provider,
                "operation": operation,
                "state": state,
                "requests": request_count,
            }
            for provider, operation, state, request_count in provider_requests
        ],
        "usage_summary": [
            {
                "provider": provider,
                "operation": operation,
                "cache_state": cache_state,
                "records": records,
                "units": units,
                "monetary_cost_gbp": f"{Decimal(cost):.2f}",
            }
            for provider, operation, cache_state, records, units, cost in usage
        ],
        "provider_requests_linked_to_usage": linked_requests,
        "ingestion_state_summary": [
            {"domain": domain, "state": state, "fixtures": fixture_count}
            for domain, state, fixture_count in ingestion
        ],
        "research_progress": hosted_research_progress(connection),
        "fixture_preview": [
            {
                "fixture_id": str(fixture_id),
                "kickoff_at": kickoff_at.isoformat(),
                "competition": competition,
                "home_team": home,
                "away_team": away,
                "fixture_status": status,
            }
            for fixture_id, kickoff_at, competition, home, away, status in fixture_preview
        ],
    }


def _completed_history_skips(connection: psycopg.Connection[Any]) -> int:
    return int(
        connection.execute(
            """SELECT count(*) FROM (
                   SELECT state.fixture_id
                   FROM fixture_ingestion_states AS state
                   JOIN provider_entity_mappings mapping ON mapping.fixture_id = state.fixture_id
                   WHERE state.provider = 'highlightly'
                     AND state.state IN ('COMPLETE', 'PARTIAL', 'UNAVAILABLE', 'NOT_REQUIRED')
                     AND mapping.provider = 'highlightly' AND mapping.entity_type = 'FIXTURE'
                     AND mapping.valid_to IS NULL
                   GROUP BY state.fixture_id
                   HAVING count(DISTINCT state.domain) = 4
               ) AS terminal_fixtures"""
        ).fetchone()[0]
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), default="local")
    parser.add_argument("--window-days", type=int, default=7)
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--database-url-env", default="DATABASE_URL_UNPOOLED")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--status-only", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    environment = load_local_environment()
    database_url = environment.get(args.database_url_env) or environment.get("DATABASE_URL")
    connection: psycopg.Connection[Any] | None = None
    skips = 0
    if database_url:
        try:
            require_safe_migration(
                database_url,
                args.environment,
                allow_production_migration=args.environment == DatabaseEnvironment.PRODUCTION,
            )
            connection = psycopg.connect(database_url, autocommit=True)
            skips = _completed_history_skips(connection)
        except (psycopg.Error, ValueError):
            print(
                json.dumps(
                    {
                        "state": "DATABASE_UNAVAILABLE",
                        "error": "secure database connection failed",
                    }
                )
            )
            return 1
    if args.status_only:
        if connection is None:
            print(json.dumps({"state": "BLOCKED", "reason": "hosted database is not configured"}))
            return 1
        print(json.dumps(hosted_database_status(connection), indent=2, sort_keys=True))
        connection.close()
        return 0
    plan = build_bootstrap_plan(
        report_date=args.date,
        window_days=args.window_days,
        completed_history_skips=min(skips, MAX_HISTORY_FIXTURES),
        mode=BootstrapMode.LIVE if args.live else BootstrapMode.DRY_RUN,
    )
    preflight = plan.safe_dict()
    if connection:
        preflight["database"] = hosted_database_status(connection)
    print(json.dumps(preflight, indent=2, sort_keys=True))
    if not args.live:
        if connection:
            connection.close()
        return 0
    if connection is None:
        print(json.dumps({"state": "BLOCKED", "reason": "hosted database is not configured"}))
        return 1
    missing = [
        name for name in ("HIGHLIGHTLY_API_KEY", "ODDS_API_IO_KEY") if not environment.get(name)
    ]
    if missing:
        print(json.dumps({"state": "BLOCKED", "missing_configuration": missing}))
        connection.close()
        return 1
    try:
        result = BootstrapExecutor(connection, environment).execute(plan=plan)
    except (psycopg.Error, RuntimeError, ValueError):
        print(json.dumps({"state": "BLOCKED", "error": "bootstrap operation failed safely"}))
        return 1
    finally:
        connection.close()
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
