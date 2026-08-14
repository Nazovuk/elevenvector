"""M13.10 governed production match-intelligence refresh.

The plan is read-only and conservative.  Live execution is bounded to the
canonical seven-day product horizon, routes every provider call through M2,
never performs a paid operation, and keeps fixture presence independent from
forecast or market availability.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from math import ceil
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .acquisition import AcquisitionMode, AcquisitionStatus, CacheState
from .bootstrap import (
    MAX_ODDS_BATCHES,
    ODDS_API_IO_COMPETITION_ALIASES,
    TARGET_BY_LEAGUE,
    TARGETS,
    BootstrapExecutor,
    _fixture_status,
    _provider_id,
    _rows,
    persist_highlightly_fixture,
)
from .config import load_local_environment
from .context import ContextEngine
from .db_safety import DatabaseEnvironment, require_safe_migration
from .features import FeatureEngine, PredictionStage
from .ingestion import HistoricalIngestionService
from .market import FreshnessPolicy, FreshnessState
from .registry import (
    CalibrationBundle,
    CompatibilityError,
    RegistryRole,
    RegistryService,
    apply_calibrators,
    build_prediction_snapshot,
    infer_with_artifact,
)
from .shadow import ShadowService, ShadowStatus, StageSchedulePolicy

PRODUCT_REFRESH_POLICY_VERSION = "product-refresh-v1.0.0"
PRODUCT_HORIZON_DAYS = 7
SCHEDULE_REFRESH_TTL = timedelta(hours=6)
MAX_FIXTURE_PAGES_PER_COMPETITION_DATE = 1
FIXTURE_REQUESTS_PER_DATE = len(TARGETS)
PAGE_LIMIT = 100
HIGHLIGHTLY_ALLOWANCE = 100
HIGHLIGHTLY_RESERVE = 20
ODDS_API_IO_ALLOWANCE = 500
ODDS_API_IO_RESERVE = 100
TEAM_SPECIFIC_ROUTE = "DIXON_COLES_TEAM_SPECIFIC_STRICT"
TEAM_SPECIFIC_LABEL = "Dixon–Coles · Team-specific"
POOLED_LABEL = "Independent Poisson · Pooled baseline"
SUCCESS_STATES = {
    AcquisitionStatus.SUCCESS_DATA,
    AcquisitionStatus.SUCCESS_EMPTY,
    AcquisitionStatus.CACHE_HIT,
}


@dataclass(frozen=True)
class ProductRefreshPlan:
    as_of: datetime
    horizon_start: date
    horizon_end: datetime
    fixture_dates_due: int
    fixture_requests_max: int
    fixture_units_max: int
    history_requests: int
    history_units: int
    market_fixtures_due: int
    market_fixtures_mappable: int
    market_requests_max: int
    market_units_max: int
    highlightly_used_today: int
    odds_api_io_used_today: int
    highlightly_allowance_after: int
    odds_api_io_allowance_after: int
    allowed: bool

    def serializable(self) -> dict[str, object]:
        return {
            "status": "PLAN_READY" if self.allowed else "BLOCKED_RESERVE",
            "policy_version": PRODUCT_REFRESH_POLICY_VERSION,
            "horizon": {
                "start": self.horizon_start.isoformat(),
                "end": self.horizon_end.isoformat(),
                "days": PRODUCT_HORIZON_DAYS,
            },
            "fixture": {
                "dates_due": self.fixture_dates_due,
                "requests_max": self.fixture_requests_max,
                "expected_units_max": self.fixture_units_max,
                "requests_per_date": FIXTURE_REQUESTS_PER_DATE,
                "pagination_bound_per_competition_date": (MAX_FIXTURE_PAGES_PER_COMPETITION_DATE),
            },
            "history": {
                "requests": self.history_requests,
                "expected_units": self.history_units,
                "policy": "ONLY_AFTER_POST_REFRESH_ROUTE_DIAGNOSTIC",
            },
            "market": {
                "fixtures_due": self.market_fixtures_due,
                "fixtures_with_governed_alias_scope": self.market_fixtures_mappable,
                "requests_max": self.market_requests_max,
                "expected_units_max": self.market_units_max,
            },
            "quota": {
                "highlightly": {
                    "used_today": self.highlightly_used_today,
                    "allowance": HIGHLIGHTLY_ALLOWANCE,
                    "reserve": HIGHLIGHTLY_RESERVE,
                    "allowance_after_max": self.highlightly_allowance_after,
                },
                "odds_api_io": {
                    "used_today": self.odds_api_io_used_today,
                    "allowance": ODDS_API_IO_ALLOWANCE,
                    "reserve": ODDS_API_IO_RESERVE,
                    "allowance_after_max": self.odds_api_io_allowance_after,
                },
            },
            "automatic_paid_operations": "BLOCKED",
            "expected_monetary_cost_gbp": "0.00",
            "allowed": self.allowed,
        }


@dataclass(frozen=True)
class RefreshItem:
    provider_fixture_id: str
    competition_name: str
    competition_id: UUID | None
    fixture_id: UUID | None
    kickoff_at: datetime
    source_status: str
    state: str
    reason: str
    identity_evidence: dict[str, object]


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("product refresh timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def _json_safe(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _percentage(numerator: int, denominator: int) -> float:
    return round(100 * numerator / denominator, 2) if denominator else 100.0


def _usage_today(connection: psycopg.Connection[Any]) -> dict[str, int]:
    result = {"highlightly": 0, "odds_api_io": 0}
    rows = connection.execute(
        """SELECT provider, COALESCE(sum(actual_units), 0)::int
           FROM usage_ledger
           WHERE occurred_at >= date_trunc('day', CURRENT_TIMESTAMP)
           GROUP BY provider"""
    ).fetchall()
    result.update({str(provider): int(units) for provider, units in rows})
    return result


def _recent_product_refresh(
    connection: psycopg.Connection[Any], as_of: datetime, horizon_end: datetime
) -> bool:
    row = connection.execute(
        """SELECT ended_at, horizon_end FROM product_refresh_runs
           WHERE status = 'COMPLETED'
           ORDER BY ended_at DESC LIMIT 1"""
    ).fetchone()
    return bool(
        row
        and row[0] >= as_of - SCHEDULE_REFRESH_TTL
        and row[1] >= horizon_end - timedelta(minutes=1)
    )


def _market_due_rows(
    connection: psycopg.Connection[Any], as_of: datetime, horizon_end: datetime
) -> list[tuple[UUID, str, str]]:
    rows = connection.execute(
        """SELECT fixture.id, competition.canonical_name, fixture.kickoff_at,
                  market.provider_updated_at, market.retrieved_at
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           JOIN competitions competition ON competition.id = season.competition_id
           LEFT JOIN LATERAL (
             SELECT provider_updated_at, retrieved_at
             FROM market_snapshots
             WHERE fixture_id = fixture.id AND market = 'MATCH_RESULT_1X2'
             ORDER BY observed_at DESC, created_at DESC, id DESC LIMIT 1
           ) market ON TRUE
           WHERE competition.canonical_name = ANY(%s)
             AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at > %s AND fixture.kickoff_at <= %s
           ORDER BY fixture.kickoff_at, fixture.id""",
        (list(target.canonical_name for target in TARGETS), as_of, horizon_end),
    ).fetchall()
    policy = FreshnessPolicy()
    due = []
    for fixture_id, competition, kickoff, provider_updated_at, retrieved_at in rows:
        freshness = (
            policy.classify(
                as_of=as_of,
                kickoff_at=kickoff,
                provider_updated_at=provider_updated_at,
                retrieved_at=retrieved_at,
            )
            if provider_updated_at is not None or retrieved_at is not None
            else FreshnessState.UNKNOWN
        )
        if freshness is not FreshnessState.FRESH:
            due.append((fixture_id, str(competition), freshness.value))
    return due


def build_product_refresh_plan(
    connection: psycopg.Connection[Any], *, as_of: datetime
) -> ProductRefreshPlan:
    now = _aware(as_of)
    horizon_end = now + timedelta(days=PRODUCT_HORIZON_DAYS)
    recent = _recent_product_refresh(connection, now, horizon_end)
    dates_due = 0 if recent else PRODUCT_HORIZON_DAYS + 1
    fixture_units = dates_due * FIXTURE_REQUESTS_PER_DATE
    market_due = _market_due_rows(connection, now, horizon_end)
    mappable = sum(
        competition in ODDS_API_IO_COMPETITION_ALIASES for _, competition, _ in market_due
    )
    market_requests = 0 if not mappable else 1 + min(MAX_ODDS_BATCHES, ceil(mappable / 10))
    usage = _usage_today(connection)
    highlightly_after = HIGHLIGHTLY_ALLOWANCE - usage["highlightly"] - fixture_units
    odds_after = ODDS_API_IO_ALLOWANCE - usage["odds_api_io"] - market_requests
    return ProductRefreshPlan(
        now,
        now.date(),
        horizon_end,
        dates_due,
        fixture_units,
        fixture_units,
        0,
        0,
        len(market_due),
        mappable,
        market_requests,
        market_requests,
        usage["highlightly"],
        usage["odds_api_io"],
        highlightly_after,
        odds_after,
        highlightly_after >= HIGHLIGHTLY_RESERVE and odds_after >= ODDS_API_IO_RESERVE,
    )


def _pagination_total(payload: object, returned: int, offset: int) -> int:
    if isinstance(payload, dict):
        pagination = payload.get("pagination")
        if isinstance(pagination, dict):
            for key in ("totalCount", "total", "count"):
                value = pagination.get(key)
                if isinstance(value, int) and value >= 0:
                    return value
    return offset + returned


def _competition_id(connection: psycopg.Connection[Any], competition_name: str) -> UUID | None:
    row = connection.execute(
        "SELECT id FROM competitions WHERE canonical_name = %s ORDER BY created_at LIMIT 1",
        (competition_name,),
    ).fetchone()
    return row[0] if row else None


def _refresh_fixture_horizon(
    connection: psycopg.Connection[Any],
    executor: BootstrapExecutor,
    plan: ProductRefreshPlan,
) -> tuple[list[RefreshItem], dict[str, object], list[str]]:
    items: dict[str, RefreshItem] = {}
    warnings: list[str] = []
    source_counts = Counter()
    page_count = cache_hits = units = 0
    if plan.fixture_dates_due == 0:
        rows = connection.execute(
            """SELECT mapping.provider_entity_id, competition.canonical_name,
                      competition.id, fixture.id, fixture.kickoff_at, fixture.fixture_status
               FROM fixtures fixture
               JOIN competition_seasons season ON season.id = fixture.competition_season_id
               JOIN competitions competition ON competition.id = season.competition_id
               JOIN provider_entity_mappings mapping ON mapping.fixture_id = fixture.id
                 AND mapping.provider = 'highlightly' AND mapping.entity_type = 'FIXTURE'
                 AND mapping.valid_to IS NULL
               WHERE competition.canonical_name = ANY(%s)
                 AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
                 AND fixture.kickoff_at > %s AND fixture.kickoff_at <= %s
               ORDER BY fixture.kickoff_at, fixture.id""",
            (
                list(target.canonical_name for target in TARGETS),
                plan.as_of,
                plan.horizon_end,
            ),
        ).fetchall()
        for provider_id, competition, competition_id, fixture_id, kickoff, status in rows:
            source_counts[str(competition)] += 1
            items[str(provider_id)] = RefreshItem(
                str(provider_id),
                str(competition),
                competition_id,
                fixture_id,
                kickoff,
                str(status),
                "REUSED_RECENT_REFRESH",
                "SOURCE_REFRESH_WITHIN_6_HOURS",
                {"mapping": "EXACT_ACTIVE_HIGHLIGHTLY_FIXTURE_ID"},
            )
        return (
            list(items.values()),
            {
                "pages": 0,
                "cache_hits": 0,
                "units": 0,
                "source_counts": dict(sorted(source_counts.items())),
                "reuse": True,
            },
            warnings,
        )

    history = HistoricalIngestionService(connection)
    for day_offset in range(PRODUCT_HORIZON_DAYS + 1):
        day = plan.horizon_start + timedelta(days=day_offset)
        for target in TARGETS:
            result = executor.highlightly.matches(
                limit=PAGE_LIMIT,
                date=day.isoformat(),
                league_id=target.highlightly_league_id,
                mode=AcquisitionMode.FREE_ONLY,
            )
            page_count += 1
            cache_hits += int(result.cache_state is CacheState.HIT)
            units += result.request_units
            if result.status not in SUCCESS_STATES:
                warnings.append(
                    f"FIXTURE_SOURCE_{target.canonical_name}_{day.isoformat()}:"
                    f"{result.status.value}"
                )
                continue
            page_rows = _rows(result.payload)
            total = _pagination_total(result.payload, len(page_rows), 0)
            if total > PAGE_LIMIT:
                warnings.append(
                    f"FIXTURE_COMPETITION_DATE_BOUND_EXCEEDED:"
                    f"{target.canonical_name}:{day.isoformat()}"
                )
            for match in page_rows:
                try:
                    league = match.get("league")
                    if not isinstance(league, dict):
                        continue
                    matched_target = TARGET_BY_LEAGUE.get(_provider_id(league))
                    if matched_target != target or str(league.get("name")) != target.canonical_name:
                        continue
                    provider_fixture_id = _provider_id(match)
                    kickoff = datetime.fromisoformat(
                        str(match.get("date")).replace("Z", "+00:00")
                    ).astimezone(UTC)
                    source_status = _fixture_status(match)
                    source_counts[target.canonical_name] += 1
                    if kickoff <= plan.as_of or kickoff > plan.horizon_end:
                        items[provider_fixture_id] = RefreshItem(
                            provider_fixture_id,
                            target.canonical_name,
                            _competition_id(connection, target.canonical_name),
                            None,
                            kickoff,
                            source_status,
                            "SOURCE_STATUS_EXCLUDED",
                            "HORIZON_POLICY_EXCLUSION",
                            {"league_id": target.highlightly_league_id},
                        )
                        continue
                    if source_status not in {"SCHEDULED", "POSTPONED"}:
                        fixture_id = persist_highlightly_fixture(connection, match)
                        if fixture_id is not None and source_status == "COMPLETED":
                            history.ingest_completed_result(
                                fixture_id=fixture_id,
                                provider="highlightly",
                                match=match,
                                observed_at=result.observed_at,
                            )
                        items[provider_fixture_id] = RefreshItem(
                            provider_fixture_id,
                            target.canonical_name,
                            _competition_id(connection, target.canonical_name),
                            fixture_id,
                            kickoff,
                            source_status,
                            "SOURCE_STATUS_EXCLUDED",
                            f"SOURCE_STATUS_{source_status}",
                            {"league_id": target.highlightly_league_id},
                        )
                        continue
                    fixture_id = persist_highlightly_fixture(connection, match)
                    if fixture_id is None:
                        items[provider_fixture_id] = RefreshItem(
                            provider_fixture_id,
                            target.canonical_name,
                            _competition_id(connection, target.canonical_name),
                            None,
                            kickoff,
                            source_status,
                            "UNRESOLVED",
                            "CANONICAL_FIXTURE_IDENTITY_UNRESOLVED",
                            {"league_id": target.highlightly_league_id},
                        )
                    else:
                        items[provider_fixture_id] = RefreshItem(
                            provider_fixture_id,
                            target.canonical_name,
                            _competition_id(connection, target.canonical_name),
                            fixture_id,
                            kickoff,
                            source_status,
                            "PERSISTED",
                            "EXACT_PROVIDER_LEAGUE_TEAM_ORIENTATION_KICKOFF",
                            {"league_id": target.highlightly_league_id},
                        )
                except (KeyError, TypeError, ValueError, psycopg.Error) as error:
                    warnings.append(f"FIXTURE_IDENTITY_{day.isoformat()}:{type(error).__name__}")
    return (
        list(items.values()),
        {
            "pages": page_count,
            "cache_hits": cache_hits,
            "units": units,
            "source_counts": {
                target.canonical_name: source_counts.get(target.canonical_name, 0)
                for target in TARGETS
            },
            "reuse": False,
        },
        warnings,
    )


def _code_commit() -> str:
    deployed = os.environ.get("VERCEL_GIT_COMMIT_SHA", "").strip()
    if deployed:
        return deployed
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "deployed-commit-unavailable"


def _materialize_forecasts(
    connection: psycopg.Connection[Any], *, as_of: datetime, horizon_end: datetime
) -> dict[str, object]:
    registry = RegistryService(connection)
    feature_engine = FeatureEngine(connection)
    context_engine = ContextEngine(connection)
    artifact_rows = connection.execute(
        """SELECT id FROM model_artifacts
           WHERE status IN ('SHADOW_ELIGIBLE','PRODUCTION_ELIGIBLE')
             AND prediction_stage = 'EARLY'
           ORDER BY CASE WHEN fitting_configuration->>'route_kind' = %s THEN 1 ELSE 0 END DESC,
                    created_at DESC, id DESC""",
        (TEAM_SPECIFIC_ROUTE,),
    ).fetchall()
    artifacts = [registry.get_model_artifact(row[0]) for row in artifact_rows]
    fixture_rows = connection.execute(
        """SELECT fixture.id, season.competition_id,
                  fixture.home_team_id, fixture.away_team_id
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           JOIN competitions competition ON competition.id = season.competition_id
           WHERE competition.canonical_name = ANY(%s)
             AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at > %s AND fixture.kickoff_at <= %s
           ORDER BY fixture.kickoff_at, fixture.id""",
        (list(target.canonical_name for target in TARGETS), as_of, horizon_end),
    ).fetchall()
    routes = Counter()
    unavailable = Counter()
    details = []
    commit = _code_commit()
    for fixture_id, competition_id, home_team_id, away_team_id in fixture_rows:
        try:
            feature = feature_engine.persist(
                feature_engine.build_snapshot(
                    fixture_id=fixture_id,
                    prediction_timestamp=as_of,
                    prediction_stage=PredictionStage.EARLY,
                )
            )
            context_engine.persist(
                context_engine.build_snapshot(
                    fixture_id=fixture_id,
                    prediction_timestamp=as_of,
                    prediction_stage=PredictionStage.EARLY,
                    m4_snapshot=feature,
                )
            )
        except (ValueError, psycopg.Error) as error:
            reason = f"FEATURE_BUILD_{type(error).__name__.upper()}"
            unavailable[reason] += 1
            details.append(
                {"fixture_id": str(fixture_id), "state": "UNAVAILABLE", "reason": reason}
            )
            continue
        selected = None
        result = None
        compatibility_reasons = []
        for artifact in artifacts:
            if artifact.data_class is not feature.data_class:
                continue
            try:
                result = infer_with_artifact(
                    artifact,
                    feature,
                    competition_id=competition_id,
                    home_team_id=home_team_id,
                    away_team_id=away_team_id,
                )
                selected = artifact
                break
            except CompatibilityError as error:
                compatibility_reasons.append(str(error))
        if selected is None or result is None:
            reason = (
                "TEAM_HISTORY_UNAVAILABLE"
                if feature.data_class.value == "MODEL_DEGRADED"
                else "ARTIFACT_SCOPE_INCOMPATIBLE"
                if compatibility_reasons
                else "NO_COMPATIBLE_SHADOW_ARTIFACT"
            )
            unavailable[reason] += 1
            details.append(
                {
                    "fixture_id": str(fixture_id),
                    "state": "UNAVAILABLE",
                    "reason": reason,
                    "data_class": feature.data_class.value,
                }
            )
            continue
        calibration = apply_calibrators(result, selected, CalibrationBundle())
        feature_id = connection.execute(
            "SELECT id FROM feature_snapshots WHERE content_hash = %s "
            "ORDER BY created_at DESC LIMIT 1",
            (feature.content_hash,),
        ).fetchone()[0]
        prediction = registry.persist_prediction_snapshot(
            build_prediction_snapshot(
                feature_snapshot_id=feature_id,
                feature_snapshot=feature,
                model_artifact=selected,
                result=result,
                calibration=calibration,
                calibrators=CalibrationBundle(),
                registry_role=RegistryRole.CHALLENGER,
                code_commit=commit,
                created_at=as_of,
            )
        )
        route_kind = selected.fitting_configuration.get("route_kind")
        route = TEAM_SPECIFIC_LABEL if route_kind == TEAM_SPECIFIC_ROUTE else POOLED_LABEL
        routes[route] += 1
        details.append(
            {
                "fixture_id": str(fixture_id),
                "state": "FORECAST_READY",
                "prediction_id": str(prediction.id),
                "artifact_id": str(selected.id),
                "route": route,
                "data_class": feature.data_class.value,
            }
        )
    return {
        "fixtures_considered": len(fixture_rows),
        "forecasts": sum(routes.values()),
        "routes": dict(sorted(routes.items())),
        "unavailable": dict(sorted(unavailable.items())),
        "details": details,
        "provider_calls": 0,
    }


def _capture_due_prospective(
    connection: psycopg.Connection[Any], *, as_of: datetime, trigger_source: str
) -> dict[str, object]:
    service = ShadowService(connection)
    policy = StageSchedulePolicy()
    due = service.due_fixtures(as_of, policy)
    outcomes = []
    warnings = []
    for item in due:
        outcome = service.capture_plan_with_diagnostics(item, now=as_of, code_commit=_code_commit())
        outcomes.append(outcome)
        if outcome.status in {ShadowStatus.FAILED, ShadowStatus.BLOCKED}:
            warnings.append(f"{item.fixture_id}:{item.stage.value}:{outcome.reason}")
    run_id = service.persist_run(
        run_kind="MANUAL",
        trigger_source=trigger_source,
        scheduled_at=as_of,
        started_at=as_of,
        ended_at=datetime.now(UTC),
        status="COMPLETED" if due else "NO_STAGE_DUE",
        policy=policy,
        fixtures_considered=len(due),
        fixtures_eligible=sum(item.status is ShadowStatus.CAPTURED for item in outcomes),
        snapshots_created=sum(len(item.snapshot_ids) for item in outcomes),
        snapshots_skipped=sum(item.status is not ShadowStatus.CAPTURED for item in outcomes),
        acquisition_requests=0,
        cache_hits=0,
        failures=len(warnings),
        monetary_cost_gbp=0.0,
        warnings=warnings,
        outcomes=outcomes,
    )
    return {
        "run_id": str(run_id),
        "due_stages": len(due),
        "snapshots_created": sum(len(item.snapshot_ids) for item in outcomes),
        "warnings": warnings,
    }


def _usage_delta(connection: psycopg.Connection[Any], started_at: datetime) -> dict[str, object]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT provider, endpoint_or_model AS operation,
                      count(*)::int AS records,
                      COALESCE(sum(actual_units),0)::int AS units,
                      count(*) FILTER (WHERE cache_status='HIT')::int AS cache_hits,
                      COALESCE(sum(actual_cost),0)::text AS cost
               FROM usage_ledger WHERE occurred_at >= %s
               GROUP BY provider, endpoint_or_model
               ORDER BY provider, endpoint_or_model""",
            (started_at,),
        )
        rows = [dict(row) for row in cursor.fetchall()]
    return {"operations": rows, "monetary_cost_gbp": "0.00"}


def _coverage_metrics(
    connection: psycopg.Connection[Any],
    *,
    as_of: datetime,
    horizon_end: datetime,
    items: Sequence[RefreshItem],
) -> dict[str, object]:
    expected_items = [
        item
        for item in items
        if item.source_status in {"SCHEDULED", "POSTPONED"}
        and item.state != "SOURCE_STATUS_EXCLUDED"
    ]
    expected = len(expected_items)
    persisted_expected = sum(item.fixture_id is not None for item in expected_items)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT fixture.id, fixture.kickoff_at,
                      competition.canonical_name AS competition,
                      home.canonical_name AS home_team, away.canonical_name AS away_team,
                      prediction.id AS prediction_id,
                      COALESCE(artifact.fitting_configuration->>'route_label',
                        CASE WHEN artifact.model_variant = 'DIXON_COLES' THEN %s
                             WHEN artifact.model_variant = 'INDEPENDENT_POISSON' THEN %s END
                      ) AS route_label,
                      market.id AS market_id, market.completion_state,
                      market.evidence_quality_state, market.overround_state,
                      market.provider_updated_at, market.retrieved_at,
                      EXISTS (SELECT 1 FROM market_intelligence_snapshots intelligence
                              WHERE intelligence.fixture_id = fixture.id
                                AND intelligence.comparison_scope = 'SHADOW'
                                AND intelligence.comparison_state = 'COMPARISON_AVAILABLE'
                                AND intelligence.created_at >= %s) AS compared,
                      EXISTS (SELECT 1 FROM decision_snapshots decision
                              WHERE decision.fixture_id = fixture.id AND decision.mode = 'SHADOW'
                                AND decision.decided_at >= %s) AS decided,
                      (SELECT count(*) FROM fixture_current_results result
                       JOIN fixtures past ON past.id = result.fixture_id
                       WHERE past.kickoff_at < fixture.kickoff_at
                         AND (past.home_team_id = fixture.home_team_id
                              OR past.away_team_id = fixture.home_team_id)) AS home_history,
                      (SELECT count(*) FROM fixture_current_results result
                       JOIN fixtures past ON past.id = result.fixture_id
                       WHERE past.kickoff_at < fixture.kickoff_at
                         AND (past.home_team_id = fixture.away_team_id
                              OR past.away_team_id = fixture.away_team_id)) AS away_history,
                      (SELECT count(*) FROM fixture_current_results result
                       JOIN fixtures past ON past.id = result.fixture_id
                       WHERE past.kickoff_at < fixture.kickoff_at
                         AND ARRAY[past.home_team_id,past.away_team_id] @>
                             ARRAY[fixture.home_team_id,fixture.away_team_id]) AS h2h_count,
                      feature.id IS NOT NULL AS schedule_state,
                      context.id IS NOT NULL AS context_state,
                      EXISTS (SELECT 1 FROM expected_xi_snapshots xi
                              WHERE xi.fixture_id = fixture.id) AS xi_available
               FROM fixtures fixture
               JOIN competition_seasons season ON season.id = fixture.competition_season_id
               JOIN competitions competition ON competition.id = season.competition_id
               JOIN teams home ON home.id = fixture.home_team_id
               JOIN teams away ON away.id = fixture.away_team_id
               LEFT JOIN LATERAL (
                 SELECT value.id, value.model_artifact_id
                 FROM prediction_snapshots value
                 JOIN model_artifacts candidate ON candidate.id = value.model_artifact_id
                 WHERE value.fixture_id = fixture.id AND value.registry_role = 'CHALLENGER'
                 ORDER BY CASE WHEN candidate.fitting_configuration->>'route_kind' = %s
                                   THEN 1 ELSE 0 END DESC,
                          value.prediction_timestamp DESC, value.created_at DESC LIMIT 1
               ) prediction ON TRUE
               LEFT JOIN model_artifacts artifact ON artifact.id = prediction.model_artifact_id
               LEFT JOIN LATERAL (
                 SELECT * FROM market_snapshots WHERE fixture_id = fixture.id
                   AND market = 'MATCH_RESULT_1X2'
                 ORDER BY observed_at DESC, created_at DESC LIMIT 1
               ) market ON TRUE
               LEFT JOIN LATERAL (
                 SELECT id FROM feature_snapshots WHERE fixture_id = fixture.id
                 ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
               ) feature ON TRUE
               LEFT JOIN LATERAL (
                 SELECT id FROM fixture_context_snapshots WHERE fixture_id = fixture.id
                 ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
               ) context ON TRUE
               WHERE competition.canonical_name = ANY(%s)
                 AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
                 AND fixture.kickoff_at > %s AND fixture.kickoff_at <= %s
               ORDER BY fixture.kickoff_at, competition.canonical_name, home.canonical_name""",
            (
                TEAM_SPECIFIC_LABEL,
                POOLED_LABEL,
                as_of,
                as_of,
                TEAM_SPECIFIC_ROUTE,
                list(target.canonical_name for target in TARGETS),
                as_of,
                horizon_end,
            ),
        )
        fixtures = [dict(row) for row in cursor.fetchall()]
    freshness = Counter()
    admissible_wh = 0
    policy = FreshnessPolicy()
    for fixture in fixtures:
        state = (
            policy.classify(
                as_of=as_of,
                kickoff_at=fixture["kickoff_at"],
                provider_updated_at=fixture["provider_updated_at"],
                retrieved_at=fixture["retrieved_at"],
            )
            if fixture["market_id"]
            else FreshnessState.UNKNOWN
        )
        freshness[state.value if fixture["market_id"] else "UNAVAILABLE"] += 1
        fixture["market_freshness"] = state.value if fixture["market_id"] else "UNAVAILABLE"
        admissible = bool(
            fixture["market_id"]
            and state in {FreshnessState.FRESH, FreshnessState.AGING}
            and fixture["completion_state"] == "COMPLETE"
            and fixture["evidence_quality_state"] in {"SINGLE_SOURCE", "CONSISTENT"}
            and fixture["overround_state"] == "NORMAL"
        )
        fixture["wh_admissible"] = admissible
        admissible_wh += int(admissible)
    persisted = len(fixtures)
    forecast = sum(item["prediction_id"] is not None for item in fixtures)
    team_specific = sum(item["route_label"] == TEAM_SPECIFIC_LABEL for item in fixtures)
    pooled = sum(item["route_label"] == POOLED_LABEL for item in fixtures)
    comparisons = sum(bool(item["compared"]) for item in fixtures)
    decisions = sum(bool(item["decided"]) for item in fixtures)
    last5_home = sum(int(item["home_history"]) >= 5 for item in fixtures)
    last5_away = sum(int(item["away_history"]) >= 5 for item in fixtures)
    last5_both = sum(
        int(item["home_history"]) >= 5 and int(item["away_history"]) >= 5 for item in fixtures
    )
    h2h = sum(int(item["h2h_count"]) > 0 for item in fixtures)
    schedule = sum(bool(item["schedule_state"]) for item in fixtures)
    context = sum(bool(item["context_state"]) for item in fixtures)
    xi = sum(bool(item["xi_available"]) for item in fixtures)
    unresolved = Counter(item.reason for item in expected_items if item.fixture_id is None)
    forecast_unavailable = Counter(
        "FORECAST_NOT_MATERIALIZED" for item in fixtures if item["prediction_id"] is None
    )
    competition_expected = Counter(item.competition_name for item in expected_items)
    competition_persisted = Counter(
        item.competition_name for item in expected_items if item.fixture_id is not None
    )
    by_date_competition = Counter(
        (
            item["kickoff_at"].astimezone(ZoneInfo("Europe/London")).date().isoformat(),
            item["competition"],
        )
        for item in fixtures
    )
    opportunity_count = connection.execute(
        """WITH latest AS (
             SELECT DISTINCT ON (decision.fixture_id, decision.market, decision.outcome)
                    decision.fixture_id, decision.edge, decision.expected_value
             FROM decision_snapshots decision
             JOIN fixtures fixture ON fixture.id = decision.fixture_id
             WHERE decision.mode = 'SHADOW' AND decision.decided_at >= %s
               AND fixture.kickoff_at > %s AND fixture.kickoff_at <= %s
             ORDER BY decision.fixture_id, decision.market, decision.outcome,
                      decision.decided_at DESC, decision.created_at DESC
           ) SELECT count(DISTINCT fixture_id)::int FROM latest
             WHERE edge > 0 AND expected_value > 0""",
        (as_of, as_of, horizon_end),
    ).fetchone()[0]
    return {
        "covered_competitions": len(TARGETS),
        "competition_fixture_coverage": [
            {
                "competition": target.canonical_name,
                "provider_competition_id": target.highlightly_league_id,
                "expected": competition_expected[target.canonical_name],
                "persisted": competition_persisted[target.canonical_name],
                "coverage_percent": _percentage(
                    competition_persisted[target.canonical_name],
                    competition_expected[target.canonical_name],
                ),
                "zero_fixture_reason": (
                    "SOURCE_RETURNED_NO_FIXTURES_IN_HORIZON"
                    if competition_expected[target.canonical_name] == 0
                    else None
                ),
            }
            for target in TARGETS
        ],
        "fixture_coverage": {
            "numerator": persisted_expected,
            "denominator": expected,
            "percent": _percentage(persisted_expected, expected),
            "unresolved": dict(sorted(unresolved.items())),
        },
        "persisted_upcoming_fixtures": persisted,
        "forecast_coverage": {
            "numerator": forecast,
            "denominator": persisted,
            "percent": _percentage(forecast, persisted),
            "unavailable": dict(sorted(forecast_unavailable.items())),
        },
        "team_specific_coverage": {
            "numerator": team_specific,
            "denominator": persisted,
            "percent": _percentage(team_specific, persisted),
        },
        "pooled_coverage": {
            "numerator": pooled,
            "denominator": persisted,
            "percent": _percentage(pooled, persisted),
        },
        "wh_coverage": {
            "numerator": admissible_wh,
            "denominator": persisted,
            "percent": _percentage(admissible_wh, persisted),
            "freshness": dict(sorted(freshness.items())),
        },
        "comparison_coverage": {
            "numerator": comparisons,
            "denominator": persisted,
            "percent": _percentage(comparisons, persisted),
        },
        "decision_coverage": {
            "numerator": decisions,
            "denominator": persisted,
            "percent": _percentage(decisions, persisted),
        },
        "opportunity_fixtures": int(opportunity_count),
        "analysis": {
            "last5_home": last5_home,
            "last5_away": last5_away,
            "last5_both": last5_both,
            "h2h": h2h,
            "schedule": schedule,
            "context": context,
            "xi": xi,
            "denominator": persisted,
            "rich_analysis_percent": _percentage(last5_both, persisted),
        },
        "by_date_competition": [
            {"date": day, "competition": competition, "fixtures": count}
            for (day, competition), count in sorted(by_date_competition.items())
        ],
        "fixtures": fixtures,
    }


def _persist_refresh_run(
    connection: psycopg.Connection[Any],
    *,
    trigger_source: str,
    started_at: datetime,
    ended_at: datetime,
    status: str,
    plan: ProductRefreshPlan,
    items: Sequence[RefreshItem],
    coverage: dict[str, object],
    provider_usage: dict[str, object],
    warnings: Sequence[str],
) -> UUID:
    operations = provider_usage.get("operations", [])
    fixture_requests = sum(
        int(item["records"])
        for item in operations
        if item["provider"] == "highlightly" and item["operation"] == "matches"
    )
    fixture_units = sum(
        int(item["units"])
        for item in operations
        if item["provider"] == "highlightly" and item["operation"] == "matches"
    )
    market_requests = sum(
        int(item["records"]) for item in operations if item["provider"] == "odds_api_io"
    )
    market_units = sum(
        int(item["units"]) for item in operations if item["provider"] == "odds_api_io"
    )
    content = {
        "trigger_source": trigger_source,
        "started_at": started_at.isoformat(),
        "ended_at": ended_at.isoformat(),
        "status": status,
        "policy": PRODUCT_REFRESH_POLICY_VERSION,
        "horizon_end": plan.horizon_end.isoformat(),
        "coverage": coverage,
        "provider_usage": provider_usage,
        "warnings": list(warnings),
    }
    run_id = uuid4()
    connection.execute(
        """INSERT INTO product_refresh_runs
           (id, trigger_source, started_at, ended_at, status, policy_version,
            horizon_start, horizon_end, fixture_requests, fixture_units,
            history_requests, history_units, market_requests, market_units,
            coverage_metrics, provider_usage, warnings, monetary_cost_gbp, content_hash)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,0,%s,%s,%s,%s,%s,0,%s)""",
        (
            run_id,
            trigger_source,
            started_at,
            ended_at,
            status,
            PRODUCT_REFRESH_POLICY_VERSION,
            plan.horizon_start,
            plan.horizon_end,
            fixture_requests,
            fixture_units,
            market_requests,
            market_units,
            Jsonb(_json_safe(coverage)),
            Jsonb(_json_safe(provider_usage)),
            Jsonb(list(warnings)),
            _hash(content),
        ),
    )
    for item in items:
        connection.execute(
            """INSERT INTO product_refresh_items
               (run_id, provider, provider_fixture_id, competition_id, competition_name,
                fixture_id, provider_kickoff_at, source_status, state, reason, identity_evidence)
               VALUES (%s,'highlightly',%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                run_id,
                item.provider_fixture_id,
                item.competition_id,
                item.competition_name,
                item.fixture_id,
                item.kickoff_at,
                item.source_status,
                item.state,
                item.reason,
                Jsonb(item.identity_evidence),
            ),
        )
    return run_id


def execute_product_refresh(
    connection: psycopg.Connection[Any],
    environment: dict[str, str],
    *,
    as_of: datetime,
    trigger_source: str,
) -> dict[str, object]:
    started = _aware(as_of)
    plan = build_product_refresh_plan(connection, as_of=started)
    if not plan.allowed:
        raise RuntimeError("product refresh preflight did not protect free-tier reserves")
    if not environment.get("HIGHLIGHTLY_API_KEY", "").strip():
        raise RuntimeError("HIGHLIGHTLY_API_KEY is not configured")
    if plan.market_fixtures_mappable and not environment.get("ODDS_API_IO_KEY", "").strip():
        raise RuntimeError("ODDS_API_IO_KEY is not configured")
    executor = BootstrapExecutor(connection, environment)
    items, fixture_result, warnings = _refresh_fixture_horizon(connection, executor, plan)
    forecast_result = _materialize_forecasts(
        connection, as_of=started, horizon_end=plan.horizon_end
    )
    market_due = _market_due_rows(connection, started, plan.horizon_end)
    market_fixture_ids = {
        fixture_id
        for fixture_id, competition, _ in market_due
        if competition in ODDS_API_IO_COMPETITION_ALIASES
    }
    market_snapshots = executor._markets(
        market_fixture_ids, plan.horizon_start, PRODUCT_HORIZON_DAYS
    )
    prospective = _capture_due_prospective(connection, as_of=started, trigger_source=trigger_source)
    product_evidence = ShadowService(connection).materialize_product_evidence(
        as_of=started, horizon_days=PRODUCT_HORIZON_DAYS
    )
    coverage = _coverage_metrics(
        connection,
        as_of=started,
        horizon_end=plan.horizon_end,
        items=items,
    )
    provider_usage = _usage_delta(connection, started)
    unresolved = coverage["fixture_coverage"]["unresolved"]  # type: ignore[index]
    status = "PARTIAL" if warnings or unresolved else "COMPLETED"
    ended = datetime.now(UTC)
    run_id = _persist_refresh_run(
        connection,
        trigger_source=trigger_source,
        started_at=started,
        ended_at=ended,
        status=status,
        plan=plan,
        items=items,
        coverage=coverage,
        provider_usage=provider_usage,
        warnings=warnings,
    )
    return {
        "status": status,
        "run_id": str(run_id),
        "policy_version": PRODUCT_REFRESH_POLICY_VERSION,
        "plan": plan.serializable(),
        "fixture_refresh": fixture_result,
        "forecast_materialization": forecast_result,
        "market_snapshots_persisted": market_snapshots,
        "product_evidence": product_evidence,
        "prospective": prospective,
        "coverage": coverage,
        "provider_usage": provider_usage,
        "warnings": warnings,
        "history_requests": 0,
        "history_units": 0,
        "ai_calls": 0,
        "automatic_bets": 0,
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
    parser.add_argument("--trigger-source", choices=("CLI", "VERCEL_CRON", "MANUAL"), default="CLI")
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
            if args.command == "plan":
                result = build_product_refresh_plan(connection, as_of=as_of).serializable()
            else:
                result = execute_product_refresh(
                    connection,
                    environment,
                    as_of=as_of,
                    trigger_source=args.trigger_source,
                )
    except (OSError, RuntimeError, ValueError, psycopg.Error) as error:
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "reason": type(error).__name__,
                    "monetary_cost_gbp": "0.00",
                }
            )
        )
        return 1
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
