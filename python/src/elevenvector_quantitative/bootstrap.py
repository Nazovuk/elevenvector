"""Controlled M9.6 hosted-data bootstrap; dry-run is the default.

All live HTTP execution is delegated to the M2 acquisition service. Provider
payloads reach canonical tables only through the M3/M8 normalization services.
"""
# ruff: noqa: E501

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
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
from .adapters import HighlightlyAdapter, OddsApiIoAdapter, TheOddsApiAdapter
from .competition_universe import (
    ACTIVE_COMPETITIONS,
    TARGET_BY_PROVIDER_ID,
    CompetitionTarget,
)
from .config import load_local_environment
from .context import ContextEngine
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
from .features import FeatureEngine, PredictionStage
from .identity import IdentityResolutionState, ProviderEntityType
from .ingestion import (
    HistoricalIngestionService,
    IngestionDomain,
    completed_fixture_acquisition_domains,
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
    normalize_the_odds_api_markets,
    reconcile_provider_event,
)
from .market_attempts import capture, validated_rows
from .persistence import PostgresAcquisitionStore, ProviderMappingWrite, write_provider_mapping
from .research import ResearchDatasetBuilder, ResearchStatus

BOOTSTRAP_POLICY_VERSION = "hosted-bootstrap-v1.3.0-free-only"
IDENTITY_MAPPING_VERSION = "hosted-bootstrap-identity-v1.3.0"
NEON_STORAGE_BUDGET_BYTES = 500_000_000
HISTORY_SAMPLE_THRESHOLD = 120
HISTORY_RESULT_TARGET = 140
RICH_HISTORY_TARGET = 20
MAX_ODDS_BATCHES = 3
SCHEDULE_REFRESH_HOURS = 6
ESTIMATED_RESULT_BYTES = 12_000
ESTIMATED_RICH_FIXTURE_BYTES = 180_000
ESTIMATED_UPCOMING_FIXTURE_BYTES = 8_000


TARGETS = ACTIVE_COMPETITIONS
TARGET_BY_LEAGUE = TARGET_BY_PROVIDER_ID
HISTORY_TARGETS = tuple(target for target in TARGETS if target.history_offset is not None)

# Exact, empirically observed provider aliases. These are deliberately scoped by
# provider competition; anything not enumerated remains unresolved.
ODDS_API_IO_COMPETITION_ALIASES = {
    "Championship": "England - Championship",
    "2. Bundesliga": "Germany - 2. Bundesliga",
    "Ligue 2": "France - Ligue 2",
}
ODDS_API_IO_TEAM_ALIASES = {
    ("England - Championship", "Bolton Wanderers"): "Bolton",
    ("England - Championship", "Preston North End"): "Preston",
    ("England - Championship", "Millwall FC"): "Millwall",
    ("England - Championship", "Charlton Athletic"): "Charlton",
    ("England - Championship", "Derby County"): "Derby",
    ("England - Championship", "Middlesbrough FC"): "Middlesbrough",
    ("England - Championship", "Lincoln City"): "Lincoln",
    ("England - Championship", "West Bromwich Albion"): "West Brom",
    ("England - Championship", "Queens Park Rangers"): "QPR",
    ("England - Championship", "Swansea City"): "Swansea",
    ("England - Championship", "Sheffield United"): "Sheffield United",
    ("England - Championship", "Birmingham City"): "Birmingham",
    ("England - Championship", "Watford FC"): "Watford",
    ("England - Championship", "Southampton FC"): "Southampton",
    ("England - Championship", "Burnley FC"): "Burnley",
    ("England - Championship", "West Ham United"): "West Ham",
    ("England - Championship", "Wolverhampton Wanderers"): "Wolves",
    ("England - Championship", "Blackburn Rovers"): "Blackburn",
    ("England - Championship", "Cardiff City"): "Cardiff",
    ("England - Championship", "Wrexham AFC"): "Wrexham",
    ("Germany - 2. Bundesliga", "1 FC Kaiserslautern"): "FC Kaiserslautern",
    ("Germany - 2. Bundesliga", "Hertha BSC"): "Hertha Berlin",
    ("Germany - 2. Bundesliga", "1. FC Heidenheim"): "FC Heidenheim",
    ("Germany - 2. Bundesliga", "Greuther Furth"): "SpVgg Greuther Fürth",
    ("Germany - 2. Bundesliga", "1 FC Nuremberg"): "FC Nurnberg",
    ("Germany - 2. Bundesliga", "VfL 1899 Osnabruck"): "VfL Osnabrück",
    ("Germany - 2. Bundesliga", "1. FC Magdeburg"): "FC Magdeburg",
    ("Germany - 2. Bundesliga", "VFL Wolfsburg"): "VfL Wolfsburg",
    ("France - Ligue 2", "AS Saint-Etienne"): "Saint-Étienne",
    ("France - Ligue 2", "Clermont Foot 63"): "Clermont Foot",
    ("France - Ligue 2", "Dijon FCO"): "Dijon",
    ("France - Ligue 2", "Grenoble Foot"): "Grenoble",
    ("France - Ligue 2", "FC Metz"): "Metz",
    ("France - Ligue 2", "EA Guingamp"): "Guingamp",
    ("France - Ligue 2", "US Boulogne"): "Boulogne",
    ("France - Ligue 2", "Stade Lavallois MFC"): "Laval",
    ("France - Ligue 2", "FC Nantes"): "Nantes",
    ("France - Ligue 2", "Nancy-Lorraine"): "Nancy",
    ("France - Ligue 2", "Red Star FC"): "RED Star FC 93",
    ("France - Ligue 2", "Sochaux-Montbeliard"): "Sochaux",
    ("France - Ligue 2", "Stade Reims"): "Reims",
    ("France - Ligue 2", "USL Dunkerque"): "Dunkerque",
    ("France - Ligue 2", "FC Annecy"): "Annecy",
    ("France - Ligue 2", "Rodez Aveyron Football"): "Rodez",
}

THE_ODDS_API_SPORT_KEYS = {
    "Championship": "soccer_efl_champ",
    "2. Bundesliga": "soccer_germany_bundesliga2",
    "Ligue 2": "soccer_france_ligue_two",
    "K League 1": "soccer_korea_kleague1",
    "Eliteserien": "soccer_norway_eliteserien",
}
THE_ODDS_API_TEAM_ALIASES = {
    ("soccer_france_ligue_two", "Stade de Reims"): "Reims",
    ("soccer_france_ligue_two", "USL Dunkerque"): "Dunkerque",
    ("soccer_france_ligue_two", "Montpellier"): "Montpellier HSC",
    ("soccer_france_ligue_two", "Saint Etienne"): "Saint-Étienne",
    ("soccer_france_ligue_two", "Clermont"): "Clermont Foot",
}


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
    used_units_before: int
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
        return self.allowance_units - self.used_units_before - self.cumulative_planned_live_units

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
    canonical_completed_before: int
    rich_history_before: int
    schedule_fresh_skips: int
    expected_db_growth_bytes: int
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
            "canonical_completed_before": self.canonical_completed_before,
            "rich_history_before": self.rich_history_before,
            "schedule_fresh_skips": self.schedule_fresh_skips,
            "expected_db_growth_bytes": self.expected_db_growth_bytes,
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
    canonical_completed_before: int = 0,
    rich_history_before: int = 0,
    schedule_fresh_skips: int = 0,
    used_units: dict[str, int] | None = None,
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
    used = {"highlightly": 0, "odds_api_io": 0, "the_odds_api": 0, **(used_units or {})}
    historical = max(0, HISTORY_RESULT_TARGET - canonical_completed_before)
    rich = max(0, RICH_HISTORY_TARGET - rich_history_before)
    schedule_requests = max(0, window_days + 1 - schedule_fresh_skips)
    specs = (
        ("highlightly", "current_fixture_dates", schedule_requests, 100, 20),
        (
            "highlightly",
            "historical_fixture_discovery",
            len(HISTORY_TARGETS) if historical or rich else 0,
            100,
            20,
        ),
        ("highlightly", "historical_domains", rich * 3, 100, 20),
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
                used[provider],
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
            "rich_history_max_new": rich,
            "historical_domain_rows_estimate": rich * 4,
            "william_hill_1x2_max_fixtures": MAX_ODDS_BATCHES * 10,
        },
        canonical_completed_before,
        rich_history_before,
        schedule_fresh_skips,
        historical * ESTIMATED_RESULT_BYTES
        + rich * ESTIMATED_RICH_FIXTURE_BYTES
        + 40 * ESTIMATED_UPCOMING_FIXTURE_BYTES,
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


def _active_verified_odds_api_io_fixture_mappings(
    connection: psycopg.Connection[Any], fixture_ids: Sequence[UUID]
) -> dict[UUID, tuple[UUID, str]]:
    """Return only unambiguous durable fixture mappings safe for direct odds refresh."""

    if not fixture_ids:
        return {}
    rows = connection.execute(
        """SELECT id, provider_entity_id, fixture_id
           FROM provider_entity_mappings
           WHERE provider = 'ODDS_API_IO'
             AND entity_type = 'FIXTURE'
             AND mapping_state = 'VERIFIED'
             AND valid_to IS NULL
             AND fixture_id = ANY(%s)""",
        (list(fixture_ids),),
    ).fetchall()
    candidates: dict[UUID, list[tuple[UUID, str]]] = {}
    for mapping_id, provider_event_id, fixture_id in rows:
        candidates.setdefault(fixture_id, []).append((mapping_id, str(provider_event_id)))
    return {fixture_id: values[0] for fixture_id, values in candidates.items() if len(values) == 1}


def _ensure_competition(
    connection: psycopg.Connection[Any],
    target: CompetitionTarget,
    season_label: str,
    *,
    coverage_status: str = "ACTIVE",
    competition_type: str = "DOMESTIC_LEAGUE",
) -> tuple[UUID, UUID]:
    row = connection.execute(
        "SELECT id FROM competitions WHERE canonical_name = %s AND association_code = %s "
        "AND competition_type = %s AND tier = %s ORDER BY created_at LIMIT 1",
        (target.canonical_name, target.association_code, competition_type, target.tier),
    ).fetchone()
    competition_id = (
        row[0]
        if row
        else connection.execute(
            "INSERT INTO competitions (canonical_name, association_code, competition_type, tier, coverage_status, is_official) "
            "VALUES (%s, %s, %s, %s, %s, TRUE) RETURNING id",
            (
                target.canonical_name,
                target.association_code,
                competition_type,
                target.tier,
                coverage_status,
            ),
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
    rows = connection.execute(
        "SELECT id FROM teams WHERE canonical_name = %s AND country_code = %s "
        "AND team_class = 'SENIOR_MEN' ORDER BY created_at LIMIT 2",
        (name, country),
    ).fetchall()
    if len(rows) > 1:
        raise ValueError("exact team alias is ambiguous")
    row = rows[0] if rows else None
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
    if target is None or str(league.get("name")) != target.expected_provider_name:
        return None
    return persist_highlightly_fixture_for_target(
        connection, match, target, coverage_status="ACTIVE"
    )


def persist_highlightly_fixture_for_target(
    connection: psycopg.Connection[Any],
    match: dict[str, Any],
    target: CompetitionTarget,
    *,
    coverage_status: str = "CONTEXT_ONLY",
    competition_type: str = "DOMESTIC_LEAGUE",
) -> UUID | None:
    """Persist an exact governed league result without expanding product coverage."""

    with connection.transaction():
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            ("highlightly-fixture:" + _provider_id(match),),
        )
        fixture_id = _persist_highlightly_fixture_for_target(
            connection,
            match,
            target,
            coverage_status=coverage_status,
            competition_type=competition_type,
        )
        if fixture_id is not None:
            from .fixture_provenance import record_discovery_identity

            record_discovery_identity(connection, fixture_id, match)
        return fixture_id


def _persist_highlightly_fixture_for_target(
    connection: psycopg.Connection[Any],
    match: dict[str, Any],
    target: CompetitionTarget,
    *,
    coverage_status: str,
    competition_type: str,
) -> UUID | None:

    league = match.get("league")
    if (
        not isinstance(league, dict)
        or _provider_id(league) != target.highlightly_league_id
        or str(league.get("name")) != target.expected_provider_name
    ):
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
        kickoff = _aware_datetime(match.get("date"))
        status = _fixture_status(match)
        identity = connection.execute(
            """SELECT f.kickoff_at,f.fixture_status,f.home_team_id,f.away_team_id,
                      s.competition_id,s.season_label,f.round_label
               FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
               WHERE f.id=%s LIMIT 1 FOR UPDATE OF f""",
            (existing[0],),
        ).fetchone()
        home = _mapping_target(
            connection, "highlightly", "TEAM", _provider_id(match.get("homeTeam"))
        )
        away = _mapping_target(
            connection, "highlightly", "TEAM", _provider_id(match.get("awayTeam"))
        )
        competition = _mapping_target(
            connection, "highlightly", "COMPETITION", _provider_id(league)
        )
        safe = {"VERIFIED", "AUTO_HIGH_CONFIDENCE", "AUTO_PROVISIONAL"}
        if not identity or any(m is None or m[1] not in safe for m in (home, away, competition)):
            raise ValueError("existing fixture identity is unresolved")
        if (home[0], away[0], competition[0], str(league.get("season"))) != tuple(identity[2:6]):
            raise ValueError("provider fixture ID reused with conflicting immutable identity")
        if identity[0] != kickoff:
            if identity[1] == "COMPLETED":
                raise ValueError("completed fixture schedule correction requires reconciliation")
            connection.execute(
                """INSERT INTO fixture_schedule_observations
                   (fixture_id,provider,provider_fixture_id,previous_kickoff_at,kickoff_at,evidence)
                   VALUES (%s,'highlightly',%s,%s,%s,%s::jsonb)""",
                (
                    existing[0],
                    provider_fixture_id,
                    identity[0],
                    kickoff,
                    json.dumps(
                        {"policy": IDENTITY_MAPPING_VERSION, "match": match}, sort_keys=True
                    ),
                ),
            )
        elif identity[1] == "COMPLETED" or (
            identity[1] == status and match.get("round") in (None, identity[6])
        ):
            return existing[0]  # An unchanged replay must not manufacture a fresh observation.
        connection.execute(
            """UPDATE fixtures SET
                   original_kickoff_at = CASE
                     WHEN fixture_status = 'COMPLETED' OR kickoff_at = %s THEN original_kickoff_at
                     ELSE COALESCE(original_kickoff_at, kickoff_at)
                   END,
                   kickoff_at = CASE WHEN fixture_status = 'COMPLETED' THEN kickoff_at ELSE %s END,
                   fixture_status = CASE WHEN fixture_status = 'COMPLETED' THEN fixture_status ELSE %s END,
                   round_label = COALESCE(%s, round_label), updated_at = CURRENT_TIMESTAMP
               WHERE id = %s""",
            (kickoff, kickoff, status, match.get("round"), existing[0]),
        )
        return existing[0]
    _, season_id = _ensure_competition(
        connection,
        target,
        str(league.get("season")),
        coverage_status=coverage_status,
        competition_type=competition_type,
    )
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


def _league_name_from_event(event: dict[str, Any]) -> str | None:
    league = event.get("league")
    if isinstance(league, dict) and isinstance(league.get("name"), str):
        return league["name"].strip() or None
    return None


def _exact_odds_api_io_alias(
    *, canonical_name: str, provider_name: str | None, provider_league_name: str
) -> bool:
    if provider_name == canonical_name:
        return True
    if provider_name is None:
        return False
    return ODDS_API_IO_TEAM_ALIASES.get((provider_league_name, provider_name)) == canonical_name


def _exact_the_odds_api_alias(
    *, canonical_name: str, provider_name: str | None, sport_key: str
) -> bool:
    if provider_name == canonical_name:
        return True
    if provider_name is None:
        return False
    return THE_ODDS_API_TEAM_ALIASES.get((sport_key, provider_name)) == canonical_name


class BootstrapExecutor:
    def __init__(
        self, connection: psycopg.Connection[Any], environment: dict[str, str], *, transport=None
    ) -> None:
        self.connection = connection
        store = PostgresAcquisitionStore(connection)
        used = self._provider_usage_today()
        self.acquisition = AcquisitionService(
            transport or UrllibTransport(),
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
        self.the_odds_api = TheOddsApiAdapter(self.acquisition, environment.get("THE_ODDS_API_KEY"))

    def _provider_usage_today(self) -> dict[str, int]:
        rows = self.connection.execute(
            "SELECT provider, COALESCE(sum(actual_units), 0)::int FROM usage_ledger "
            "WHERE provider IN ('highlightly','odds_api_io','the_odds_api') "
            "AND occurred_at >= CASE WHEN provider='the_odds_api' "
            "THEN date_trunc('month', CURRENT_TIMESTAMP) "
            "ELSE date_trunc('day', CURRENT_TIMESTAMP) END GROUP BY provider LIMIT 3"
        ).fetchall()
        used = {"highlightly": 0, "odds_api_io": 0, "the_odds_api": 0}
        used.update({str(provider).lower(): int(units) for provider, units in rows})
        return used

    def execute(self, *, plan: BootstrapPlan) -> dict[str, object]:
        if not plan.allowed or plan.expected_monetary_cost_gbp != "0.00":
            raise RuntimeError("bootstrap plan failed the free-only preflight")
        current = self._current_fixtures(plan.report_date, plan.window_days)
        historical = self._historical_fixtures()
        local = self._generate_local_snapshots(plan.report_date, plan.window_days)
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
            "historical": historical,
            "local_snapshots": local,
            "market_snapshots_persisted": markets,
            "research_progress": research,
            "provider_usage": self._safe_usage_report(),
            "database": hosted_database_status(self.connection),
            "monetary_cost_gbp": "0.00",
        }

    def _current_fixtures(self, start: date, window_days: int) -> set[UUID]:
        fixtures: set[UUID] = set()
        history_service = HistoricalIngestionService(self.connection)
        fresh_dates = self._fresh_schedule_dates()
        for offset in range(window_days + 1):
            day = start + timedelta(days=offset)
            if day.isoformat() in fresh_dates:
                continue
            result = self.highlightly.matches(
                limit=100, date=day.isoformat(), mode=AcquisitionMode.FREE_ONLY
            )
            if not _success(result):
                continue
            for match in _rows(result.payload):
                fixture_id = persist_highlightly_fixture(self.connection, match)
                if fixture_id is not None and _fixture_status(match) == "COMPLETED":
                    history_service.ingest_completed_result(
                        fixture_id=fixture_id,
                        provider="highlightly",
                        match=match,
                        observed_at=result.observed_at,
                    )
                elif fixture_id is not None:
                    fixtures.add(fixture_id)
        rows = self.connection.execute(
            """SELECT fixture.id FROM fixtures AS fixture
               JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
               JOIN competitions AS competition ON competition.id = season.competition_id
               WHERE competition.canonical_name = ANY(%s)
                 AND fixture.kickoff_at >= %s::date
                 AND fixture.kickoff_at < (%s::date + %s * INTERVAL '1 day')
                 AND fixture.fixture_status IN ('SCHEDULED', 'POSTPONED')""",
            (list(target.canonical_name for target in TARGETS), start, start, window_days + 1),
        ).fetchall()
        fixtures.update(row[0] for row in rows)
        return fixtures

    def _fresh_schedule_dates(self) -> set[str]:
        rows = self.connection.execute(
            """SELECT request_metadata->'query'->>'date'
               FROM provider_requests
               WHERE provider = 'highlightly' AND operation = 'matches'
                 AND result_state = 'SUCCEEDED'
                 AND requested_at >= CURRENT_TIMESTAMP - %s * INTERVAL '1 hour'
                 AND request_metadata->'query' ? 'date'""",
            (SCHEDULE_REFRESH_HOURS,),
        ).fetchall()
        return {str(row[0]) for row in rows if row[0]}

    def _historical_fixtures(self) -> dict[str, int]:
        result_before, rich_before = _history_counts(self.connection)
        result_gap = max(0, HISTORY_RESULT_TARGET - result_before)
        rich_gap = max(0, RICH_HISTORY_TARGET - rich_before)
        if not result_gap and not rich_gap:
            return {
                "result_fixtures_added": 0,
                "rich_fixtures_added": 0,
                "discovery_requests_needed": 0,
                "complete_skips": result_before,
            }
        candidates: list[tuple[UUID, dict[str, Any]]] = []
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
            )
            for match in matches:
                fixture_id = persist_highlightly_fixture(self.connection, match)
                if fixture_id is not None:
                    candidates.append((fixture_id, match))

        upcoming_teams = {
            row[0]
            for row in self.connection.execute(
                """SELECT DISTINCT unnest(ARRAY[home_team_id, away_team_id])
                   FROM fixtures WHERE fixture_status IN ('SCHEDULED','POSTPONED')
                     AND kickoff_at >= CURRENT_TIMESTAMP"""
            ).fetchall()
        }
        team_rows = self.connection.execute(
            """SELECT provider_entity_id, team_id FROM provider_entity_mappings
               WHERE provider = 'highlightly' AND entity_type = 'TEAM' AND valid_to IS NULL"""
        ).fetchall()
        upcoming_provider_teams = {
            str(provider_id) for provider_id, team_id in team_rows if team_id in upcoming_teams
        }

        def priority(candidate: tuple[UUID, dict[str, Any]]) -> tuple[int, datetime]:
            match = candidate[1]
            teams = {_provider_id(match.get("homeTeam")), _provider_id(match.get("awayTeam"))}
            return (int(bool(teams & upcoming_provider_teams)), _aware_datetime(match.get("date")))

        candidates.sort(key=priority, reverse=True)
        service = HistoricalIngestionService(self.connection)
        result_added = 0
        observed_at = datetime.now(UTC)
        for fixture_id, match in candidates:
            if result_added >= result_gap:
                break
            if service.ingest_completed_result(
                fixture_id=fixture_id,
                provider="highlightly",
                match=match,
                observed_at=observed_at,
            ):
                result_added += 1

        rich_added = 0
        for fixture_id, match in candidates:
            if rich_added >= rich_gap:
                break
            missing = set(
                completed_fixture_acquisition_domains(
                    self.connection, fixture_id=fixture_id, provider="highlightly"
                )
            )
            required = {
                IngestionDomain.TEAM_STATS,
                IngestionDomain.LINEUP,
                IngestionDomain.PLAYER_BOX,
            }
            if not required <= missing:
                continue
            provider_fixture_id = _provider_id(match)
            stats = self.highlightly.statistics(provider_fixture_id, mode=AcquisitionMode.FREE_ONLY)
            lineups = self.highlightly.lineups(provider_fixture_id, mode=AcquisitionMode.FREE_ONLY)
            box = self.highlightly.box_score(provider_fixture_id, mode=AcquisitionMode.FREE_ONLY)
            if not all(_success(item) for item in (stats, lineups, box)):
                continue
            service.ingest_completed_fixture(
                fixture_id=fixture_id,
                provider="highlightly",
                match=match,
                statistics_payload=stats.payload,
                lineups_payload=lineups.payload if isinstance(lineups.payload, dict) else {},
                box_score_payload=box.payload,
                observed_at=observed_at,
            )
            rich_added += 1
        return {
            "result_fixtures_added": result_added,
            "rich_fixtures_added": rich_added,
            "discovery_requests_needed": len(HISTORY_TARGETS),
            "complete_skips": max(0, len(candidates) - result_added),
        }

    def _generate_local_snapshots(self, start: date, window_days: int) -> dict[str, object]:
        now = datetime.now(UTC)
        rows = self.connection.execute(
            """SELECT id FROM fixtures
               WHERE fixture_status IN ('SCHEDULED','POSTPONED')
                 AND kickoff_at > %s AND kickoff_at < (%s::date + %s * INTERVAL '1 day')
               ORDER BY kickoff_at, id""",
            (now, start, window_days + 1),
        ).fetchall()
        feature_engine = FeatureEngine(self.connection)
        context_engine = ContextEngine(self.connection)
        data_classes: dict[str, int] = {}
        failures: dict[str, int] = {}
        features = contexts = 0
        for (fixture_id,) in rows:
            try:
                snapshot = feature_engine.persist(
                    feature_engine.build_snapshot(
                        fixture_id=fixture_id,
                        prediction_timestamp=now,
                        prediction_stage=PredictionStage.EARLY,
                    )
                )
                features += 1
                data_classes[snapshot.data_class.value] = (
                    data_classes.get(snapshot.data_class.value, 0) + 1
                )
                context_engine.persist(
                    context_engine.build_snapshot(
                        fixture_id=fixture_id,
                        prediction_timestamp=now,
                        prediction_stage=PredictionStage.EARLY,
                        m4_snapshot=snapshot,
                    )
                )
                contexts += 1
            except (ValueError, psycopg.Error) as error:
                reason = type(error).__name__
                failures[reason] = failures.get(reason, 0) + 1
        return {
            "fixtures_considered": len(rows),
            "feature_snapshots_generated": features,
            "context_snapshots_generated": contexts,
            "data_classes": data_classes,
            "failures": failures,
            "provider_calls": 0,
        }

    def _markets(
        self,
        fixture_ids: Sequence[UUID],
        start: date,
        window_days: int,
        *,
        outcomes: dict | None = None,
    ) -> int:
        if not fixture_ids:
            return 0
        fixtures = self.connection.execute(
            """SELECT fixture.id, competition.id, fixture.home_team_id, fixture.away_team_id,
                      home.canonical_name, away.canonical_name, fixture.kickoff_at,
                      competition.canonical_name
               FROM fixtures AS fixture
               JOIN competition_seasons season ON season.id = fixture.competition_season_id
               JOIN competitions competition ON competition.id = season.competition_id
               JOIN teams home ON home.id = fixture.home_team_id
               JOIN teams away ON away.id = fixture.away_team_id
               WHERE fixture.id = ANY(%s) LIMIT 10""",
            (list(fixture_ids),),
        ).fetchall()
        fixture_order = {fixture_id: index for index, fixture_id in enumerate(fixture_ids)}
        durable_mappings = _active_verified_odds_api_io_fixture_mappings(
            self.connection, [fixture[0] for fixture in fixtures]
        )
        contexts: list[ReconciledMarketContext] = []
        discovery_candidates: list[tuple[tuple[Any, ...], CanonicalFixtureIdentity, str]] = []
        for fixture in fixtures:
            fixture_identity = CanonicalFixtureIdentity(*fixture[:7])
            expected_league = ODDS_API_IO_COMPETITION_ALIASES.get(fixture[7])
            if expected_league is None:
                capture(
                    outcomes,
                    fixture_identity.fixture_id,
                    "TERMINAL_PROVIDER_FAILURE",
                    "UNSUPPORTED_COMPETITION",
                )
                continue
            durable_mapping = durable_mappings.get(fixture_identity.fixture_id)
            if durable_mapping is not None:
                mapping_id, provider_event_id = durable_mapping
                contexts.append(
                    ReconciledMarketContext(
                        fixture_identity,
                        VerifiedFixtureMapping(
                            mapping_id,
                            SourceProvider.ODDS_API_IO,
                            provider_event_id,
                            fixture_identity.fixture_id,
                        ),
                    )
                )
                continue
            discovery_candidates.append((fixture, fixture_identity, expected_league))

        events: list[dict[str, Any]] = []
        if discovery_candidates:
            discovery = self.odds_api_io.william_hill_events(
                from_date=datetime.combine(start, datetime.min.time(), tzinfo=UTC)
                .isoformat()
                .replace("+00:00", "Z"),
                to_date=datetime.combine(
                    start + timedelta(days=window_days), datetime.max.time(), tzinfo=UTC
                )
                .isoformat()
                .replace("+00:00", "Z"),
                mode=AcquisitionMode.FREE_ONLY,
            )
            if outcomes is not None:
                events, failure = validated_rows(discovery, discovery=True)
                if failure:
                    for fixture, _, _ in discovery_candidates:
                        capture(outcomes, fixture[0], *failure, discovery)
                    discovery_candidates = []
                events = events or []
            elif _success(discovery):
                events = _rows(discovery.payload)

        for fixture, fixture_identity, expected_league in discovery_candidates:
            matching_reason = "PROVIDER_LEAGUE_MISMATCH"
            matched = False
            for event in events:
                home, away = _name_from_event(event, "home"), _name_from_event(event, "away")
                provider_league = _league_name_from_event(event)
                if provider_league != expected_league:
                    continue
                matching_reason = "PROVIDER_TEAM_ORIENTATION_MISMATCH"
                if not _exact_odds_api_io_alias(
                    canonical_name=fixture_identity.home_team_name,
                    provider_name=home,
                    provider_league_name=provider_league,
                ) or not _exact_odds_api_io_alias(
                    canonical_name=fixture_identity.away_team_name,
                    provider_name=away,
                    provider_league_name=provider_league,
                ):
                    continue
                matching_reason = "PROVIDER_KICKOFF_INVALID"
                try:
                    event_kickoff = _aware_datetime(event.get("date") or event.get("commence_time"))
                except ValueError:
                    continue
                matching_reason = "PROVIDER_KICKOFF_MISMATCH"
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
                        "identity": "EXACT_VERSIONED_ALIASES_ORIENTATION_KICKOFF",
                        "provider_competition_name": provider_league,
                        "provider_home_team_name": home,
                        "provider_away_team_name": away,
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
                    fixture_identity.home_team_name,
                    fixture_identity.away_team_name,
                    event_kickoff,
                )
                contexts.append(reconcile_provider_event(fixture_identity, mapping, event_identity))
                matched = True
                break
            if not matched:
                capture(
                    outcomes,
                    fixture_identity.fixture_id,
                    "MATCHING_FAILED" if events else "NO_QUOTE",
                    matching_reason if events else "PROVIDER_EVENT_CATALOGUE_EMPTY",
                    discovery,
                )
        contexts.sort(key=lambda context: fixture_order[context.fixture.fixture_id])
        service = MarketService(self.connection)
        persisted = 0
        for index in range(0, min(len(contexts), MAX_ODDS_BATCHES * 10), 10):
            batch = contexts[index : index + 10]
            result = self.odds_api_io.william_hill_moneyline(
                tuple(context.mapping.provider_event_id for context in batch),
                mode=AcquisitionMode.FREE_ONLY,
            )
            if outcomes is not None:
                _, failure = validated_rows(result, discovery=False)
                if failure:
                    for context in batch:
                        capture(outcomes, context.fixture.fixture_id, *failure, result)
                    continue
            elif not _success(result):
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
                    snapshot = service.persist_market_snapshot(
                        MarketSnapshot.create(
                            fixture=context.fixture,
                            market=Market.MATCH_RESULT_1X2,
                            quotes=normalized.quotes,
                            as_of=result.observed_at,
                        )
                    )
                    persisted += 1
                    capture(
                        outcomes,
                        context.fixture.fixture_id,
                        "SUCCESS",
                        "WILLIAM_HILL_SNAPSHOT_PERSISTED",
                        result,
                    )
                    if outcomes is not None:
                        outcomes[context.fixture.fixture_id]["snapshot_id"] = str(snapshot.id)
                        outcomes[context.fixture.fixture_id]["completion_state"] = (
                            snapshot.completion_state.value
                        )
                else:
                    capture(
                        outcomes,
                        context.fixture.fixture_id,
                        "NO_QUOTE",
                        normalized.evidence[0].reason_code,
                        result,
                    )
        return persisted

    def _the_odds_api_markets(self, fixture_ids: Sequence[UUID]) -> int:
        """Acquire one exact-WH h2h response per requested governed competition."""

        if not fixture_ids:
            return 0
        fixtures = self.connection.execute(
            """SELECT fixture.id, competition.id, fixture.home_team_id, fixture.away_team_id,
                      home.canonical_name, away.canonical_name, fixture.kickoff_at,
                      competition.canonical_name
               FROM fixtures AS fixture
               JOIN competition_seasons season ON season.id = fixture.competition_season_id
               JOIN competitions competition ON competition.id = season.competition_id
               JOIN teams home ON home.id = fixture.home_team_id
               JOIN teams away ON away.id = fixture.away_team_id
               WHERE fixture.id = ANY(%s)""",
            (list(fixture_ids),),
        ).fetchall()
        by_competition: dict[str, list[tuple[Any, ...]]] = {}
        for fixture in fixtures:
            if fixture[7] in THE_ODDS_API_SPORT_KEYS:
                by_competition.setdefault(str(fixture[7]), []).append(fixture)
        service = MarketService(self.connection)
        persisted = 0
        for competition in sorted(by_competition):
            sport_key = THE_ODDS_API_SPORT_KEYS[competition]
            result = self.the_odds_api.william_hill_odds(
                sport_key, ("h2h",), mode=AcquisitionMode.FREE_ONLY
            )
            if not _success(result):
                continue
            events = result.payload if isinstance(result.payload, list) else []
            for fixture in by_competition[competition]:
                fixture_identity = CanonicalFixtureIdentity(*fixture[:7])
                matches: list[dict[str, Any]] = []
                for event in events:
                    if not isinstance(event, dict):
                        continue
                    home = _name_from_event(event, "home")
                    away = _name_from_event(event, "away")
                    if not _exact_the_odds_api_alias(
                        canonical_name=fixture_identity.home_team_name,
                        provider_name=home,
                        sport_key=sport_key,
                    ) or not _exact_the_odds_api_alias(
                        canonical_name=fixture_identity.away_team_name,
                        provider_name=away,
                        sport_key=sport_key,
                    ):
                        continue
                    try:
                        event_kickoff = _aware_datetime(event.get("commence_time"))
                    except ValueError:
                        continue
                    if abs(
                        event_kickoff - fixture_identity.kickoff_at.astimezone(UTC)
                    ) <= timedelta(minutes=10):
                        matches.append(event)
                if len(matches) != 1:
                    continue
                event = matches[0]
                provider_event_id = _provider_id(event)
                mapping_id = _ensure_mapping(
                    self.connection,
                    provider="the_odds_api",
                    entity_type=ProviderEntityType.FIXTURE,
                    provider_id=provider_event_id,
                    canonical_id=fixture_identity.fixture_id,
                    state=IdentityResolutionState.VERIFIED,
                    evidence={
                        "source": BOOTSTRAP_POLICY_VERSION,
                        "identity": "EXACT_VERSIONED_ALIASES_ORIENTATION_KICKOFF",
                        "provider_sport_key": sport_key,
                        "provider_home_team_name": _name_from_event(event, "home"),
                        "provider_away_team_name": _name_from_event(event, "away"),
                    },
                )
                mapping = VerifiedFixtureMapping(
                    mapping_id,
                    SourceProvider.THE_ODDS_API,
                    provider_event_id,
                    fixture_identity.fixture_id,
                )
                event_identity = ProviderEventIdentity(
                    SourceProvider.THE_ODDS_API,
                    provider_event_id,
                    fixture_identity.competition_id,
                    fixture_identity.home_team_id,
                    fixture_identity.away_team_id,
                    fixture_identity.home_team_name,
                    fixture_identity.away_team_name,
                    _aware_datetime(event.get("commence_time")),
                )
                context = reconcile_provider_event(fixture_identity, mapping, event_identity)
                normalized = normalize_the_odds_api_markets(
                    result, context, (Market.MATCH_RESULT_1X2,)
                )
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
            _, reserve = limits[name]
            service.persist_cost_summary(
                run.id,
                ProviderCostSummary(
                    provider,
                    used,
                    planned[name],
                    None,
                    reserve,
                    cache_hits,
                    requests,
                    0,
                    Decimal("0.00"),
                    CostStatus.UNKNOWN_QUOTA,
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


def _history_counts(connection: psycopg.Connection[Any]) -> tuple[int, int]:
    completed = int(
        connection.execute(
            "SELECT count(DISTINCT fixture_id) FROM fixture_current_results "
            "WHERE result_finality = 'FINAL'"
        ).fetchone()[0]
    )
    rich = int(
        connection.execute(
            """SELECT count(*) FROM (
                   SELECT fixture_id FROM fixture_ingestion_states
                   WHERE provider = 'highlightly'
                     AND domain IN ('TEAM_STATS','LINEUP','PLAYER_BOX')
                     AND state IN ('COMPLETE','PARTIAL','UNAVAILABLE','NOT_REQUIRED')
                   GROUP BY fixture_id HAVING count(DISTINCT domain) = 3
               ) AS terminal_rich"""
        ).fetchone()[0]
    )
    return completed, rich


def _usage_today(connection: psycopg.Connection[Any]) -> dict[str, int]:
    rows = connection.execute(
        """SELECT provider, COALESCE(sum(actual_units), 0)::int FROM usage_ledger
           WHERE occurred_at >= date_trunc('day', CURRENT_TIMESTAMP)
           GROUP BY provider"""
    ).fetchall()
    usage = {"highlightly": 0, "odds_api_io": 0, "the_odds_api": 0}
    usage.update({str(provider).lower(): int(units) for provider, units in rows})
    return usage


def _fresh_schedule_count(
    connection: psycopg.Connection[Any], *, report_date: date, window_days: int
) -> int:
    dates = {
        str(row[0])
        for row in connection.execute(
            """SELECT DISTINCT request_metadata->'query'->>'date'
               FROM provider_requests
               WHERE provider = 'highlightly' AND operation = 'matches'
                 AND result_state = 'SUCCEEDED'
                 AND requested_at >= CURRENT_TIMESTAMP - %s * INTERVAL '1 hour'
                 AND request_metadata->'query' ? 'date'""",
            (SCHEDULE_REFRESH_HOURS,),
        ).fetchall()
        if row[0]
    }
    expected = {
        (report_date + timedelta(days=offset)).isoformat() for offset in range(window_days + 1)
    }
    return len(dates & expected)


def _valid_cache_units(connection: psycopg.Connection[Any]) -> dict[tuple[str, str], int]:
    rows = connection.execute(
        """SELECT provider, operation, count(*)::int FROM provider_response_cache
           WHERE expires_at > CURRENT_TIMESTAMP GROUP BY provider, operation"""
    ).fetchall()
    translated: dict[tuple[str, str], int] = {}
    for provider, operation, count in rows:
        key = (str(provider), str(operation))
        translated[key] = int(count)
    return translated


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
    completed = rich = fresh_schedule = 0
    used_units: dict[str, int] = {}
    cached_units: dict[tuple[str, str], int] = {}
    if database_url:
        try:
            require_safe_migration(
                database_url,
                args.environment,
                allow_production_migration=args.environment == DatabaseEnvironment.PRODUCTION,
            )
            connection = psycopg.connect(database_url, autocommit=True)
            completed, rich = _history_counts(connection)
            fresh_schedule = _fresh_schedule_count(
                connection, report_date=args.date, window_days=args.window_days
            )
            used_units = _usage_today(connection)
            cached_units = _valid_cache_units(connection)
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
        canonical_completed_before=completed,
        rich_history_before=rich,
        schedule_fresh_skips=fresh_schedule,
        used_units=used_units,
        cached_units={
            ("odds_api_io", "william_hill_event_discovery"): cached_units.get(
                ("odds_api_io", "william_hill_event_discovery"), 0
            ),
            ("odds_api_io", "william_hill_moneyline_batches"): cached_units.get(
                ("odds_api_io", "william_hill_moneyline"), 0
            ),
        },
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
