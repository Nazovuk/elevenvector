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
import math
import os
import subprocess
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import combinations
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
    THE_ODDS_API_SPORT_KEYS,
    BootstrapExecutor,
    _active_verified_odds_api_io_fixture_mappings,
    _aware_datetime,
    _exact_odds_api_io_alias,
    _fixture_status,
    _league_name_from_event,
    _name_from_event,
    _provider_id,
    _rows,
    persist_highlightly_fixture,
)
from .competition_universe import REGISTRY_VERSION, registry_report
from .config import load_local_environment
from .context import ContextEngine
from .db_safety import DatabaseEnvironment, require_safe_migration
from .decision import assess_baq
from .discovery_pages import (
    DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS,
    ORPHANED_RETAINED_PAYLOAD,
    RetainedDiscoveryEvidenceMissing,
    load_debt_chunk,
    next_pending_debt,
    record_page_ingestion,
    record_page_ingestion_evidence,
    register_page_debt,
    retained_uningested_page,
)
from .features import FeatureEngine, PredictionStage
from .ingestion import HistoricalIngestionService
from .market import (
    CompletionState,
    EvidenceQualityState,
    FreshnessPolicy,
    FreshnessState,
    WilliamHillEvidenceState,
)
from .market_attempts import persist as persist_market_outcome
from .registry import (
    CalibrationBundle,
    CompatibilityError,
    RegistryRole,
    RegistryService,
    apply_calibrators,
    build_prediction_snapshot,
    infer_with_artifact,
)
from .scheduler_budget import runtime_atomic_section
from .shadow import ShadowService, ShadowStatus, StageSchedulePolicy
from .universe_population import (
    build_fixture_population_plan,
    current_registry_version,
    schedule_refresh_ttl,
)

PRODUCT_REFRESH_POLICY_VERSION = "product-refresh-v1.8.0"
PRODUCT_HORIZON_DAYS = 7
SCHEDULE_REFRESH_TTL = timedelta(hours=6)
MAX_FIXTURE_PAGES_PER_DATE = 10
FIXTURE_REQUESTS_PER_DATE = MAX_FIXTURE_PAGES_PER_DATE
PAGE_LIMIT = 100
HIGHLIGHTLY_ALLOWANCE = 100
HIGHLIGHTLY_RESERVE = 20
ODDS_API_IO_ALLOWANCE = 500
ODDS_API_IO_RESERVE = 100
THE_ODDS_API_ALLOWANCE = 500
THE_ODDS_API_RESERVE = 250
TEAM_SPECIFIC_ROUTE = "DIXON_COLES_TEAM_SPECIFIC_STRICT"
TEAM_SPECIFIC_LABEL = "Dixon–Coles · Team-specific"
POOLED_LABEL = "Independent Poisson · Pooled baseline"
SUCCESS_STATES = {
    AcquisitionStatus.SUCCESS_DATA,
    AcquisitionStatus.SUCCESS_EMPTY,
    AcquisitionStatus.CACHE_HIT,
}
PROCESS_KEYS = ("shots_on_target", "possession", "key_passes")
PROCESS_PRIORS_REQUIRED = 3
M9_MINIMUM_FEQ = 70.0
MARKET_DECISION_VALUE_BATCH_SIZE = 10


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
    the_odds_api_used_today: int
    highlightly_allowance_after: int
    odds_api_io_allowance_after: int
    the_odds_api_allowance_after: int
    allowed: bool
    diagnostics: dict[str, object] = field(default_factory=dict)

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
                "pagination_bound_per_date": MAX_FIXTURE_PAGES_PER_DATE,
                "strategy": "DATE_SCOPED_GLOBAL_FEED_EXACT_REGISTRY_FILTER",
                "population": self.diagnostics.get("fixture_population", {}),
            },
            "history": {
                "requests": self.history_requests,
                "expected_units": self.history_units,
                "policy": "TARGETED_EXISTING_COMPLETED_MATCH_EVIDENCE_ONLY",
                **dict(self.diagnostics.get("history", {})),
            },
            "market": {
                "fixtures_due": self.market_fixtures_due,
                "fixtures_with_governed_alias_scope": self.market_fixtures_mappable,
                "requests_max": self.market_requests_max,
                "expected_units_max": self.market_units_max,
                **dict(self.diagnostics.get("market", {})),
            },
            "forecast_gaps": self.diagnostics.get("forecast_gaps", {}),
            "prediction_synchronization": self.diagnostics.get("prediction_synchronization", {}),
            "comparison": self.diagnostics.get("comparison", {}),
            "decisions": self.diagnostics.get("decisions", {}),
            "prospective_captures": self.diagnostics.get("prospective_captures", {}),
            "decision_evidence": self.diagnostics.get("decision_evidence", {}),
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
                "the_odds_api": {
                    "used_month_to_date": self.the_odds_api_used_today,
                    "allowance": THE_ODDS_API_ALLOWANCE,
                    "reserve": THE_ODDS_API_RESERVE,
                    "allowance_after_max": self.the_odds_api_allowance_after,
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
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _percentage(numerator: int, denominator: int) -> float:
    return round(100 * numerator / denominator, 2) if denominator else 100.0


def _usage_today(connection: psycopg.Connection[Any]) -> dict[str, int]:
    result = {"highlightly": 0, "odds_api_io": 0, "the_odds_api": 0}
    rows = connection.execute(
        """SELECT provider, COALESCE(sum(actual_units), 0)::int
           FROM usage_ledger
           WHERE occurred_at >= CASE WHEN provider='the_odds_api'
                  THEN date_trunc('month', CURRENT_TIMESTAMP)
                  ELSE date_trunc('day', CURRENT_TIMESTAMP) END
           GROUP BY provider"""
    ).fetchall()
    result.update({str(provider): int(units) for provider, units in rows})
    return result


def _recent_product_refresh(
    connection: psycopg.Connection[Any], as_of: datetime, horizon_end: datetime
) -> bool:
    row = connection.execute(
        """SELECT ended_at, horizon_end, coverage_metrics->>'registry_version'
           FROM product_refresh_runs
           WHERE status = 'COMPLETED'
           ORDER BY ended_at DESC LIMIT 1"""
    ).fetchone()
    return bool(
        row
        and row[0] >= as_of - SCHEDULE_REFRESH_TTL
        and row[1] >= horizon_end - SCHEDULE_REFRESH_TTL
        and row[2] == REGISTRY_VERSION
    )


def _market_due_rows(
    connection: psycopg.Connection[Any], as_of: datetime, horizon_end: datetime
) -> list[tuple[UUID, str, str]]:
    rows = connection.execute(
        """SELECT fixture.id, competition.canonical_name, fixture.kickoff_at,
                  market.provider_updated_at, market.retrieved_at,
                  feature.feq_inputs
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           JOIN competitions competition ON competition.id = season.competition_id
           LEFT JOIN LATERAL (
             SELECT provider_updated_at, retrieved_at
             FROM market_snapshots
             WHERE fixture_id = fixture.id AND market = 'MATCH_RESULT_1X2'
             ORDER BY COALESCE(provider_updated_at,retrieved_at) DESC,
                      observed_at DESC, created_at DESC, id DESC LIMIT 1
           ) market ON TRUE
           LEFT JOIN LATERAL (
             SELECT feq_inputs FROM feature_snapshots
             WHERE fixture_id = fixture.id
             ORDER BY prediction_timestamp DESC, created_at DESC, id DESC LIMIT 1
           ) feature ON TRUE
           WHERE competition.canonical_name = ANY(%s)
             AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at > %s AND fixture.kickoff_at <= %s
           ORDER BY fixture.kickoff_at, fixture.id""",
        (list(target.canonical_name for target in TARGETS), as_of, horizon_end),
    ).fetchall()
    policy = FreshnessPolicy()
    due: list[tuple[tuple[object, ...], UUID, str, str]] = []
    for row in rows:
        fixture_id, competition, kickoff, provider_updated_at, retrieved_at = row[:5]
        feq_inputs = row[5] if len(row) > 5 else {}
        feq = ShadowService._product_feq(feq_inputs or {})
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
            has_market = provider_updated_at is not None or retrieved_at is not None
            due.append(
                (
                    _market_decision_value_priority(
                        feq=feq, freshness=freshness, has_market=has_market
                    )
                    + (kickoff, str(fixture_id)),
                    fixture_id,
                    str(competition),
                    freshness.value,
                )
            )
    return [(item[1], item[2], item[3]) for item in sorted(due, key=lambda item: item[0])]


def scheduled_shadow_market_due_rows(
    connection: psycopg.Connection[Any], as_of: datetime, artifact_hash: str
) -> list[tuple[object, ...]]:
    """Shared bounded selector; admission never depends on a decision snapshot."""

    rows = connection.execute(
        """SELECT fixture.id,fixture.kickoff_at,competition.canonical_name,
                  market.provider_updated_at,market.retrieved_at
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id=fixture.competition_season_id
           JOIN competitions competition ON competition.id=season.competition_id
           JOIN canonical_competition_registry governed
             ON governed.competition_id=competition.id
           LEFT JOIN LATERAL (
             SELECT provider_updated_at,retrieved_at FROM market_snapshots
             WHERE fixture_id=fixture.id AND market='MATCH_RESULT_1X2'
             ORDER BY COALESCE(provider_updated_at,retrieved_at) DESC,
                      observed_at DESC,created_at DESC,id DESC LIMIT 1
           ) market ON TRUE
           WHERE fixture.fixture_status='SCHEDULED'
             AND fixture.kickoff_at>%s AND fixture.kickoff_at<=%s
             AND governed.product_enabled AND governed.market_eligible
             AND governed.registry_status='ACTIVE'
             AND governed.registry_version=(
               SELECT registry_version FROM canonical_country_registry
               ORDER BY created_at DESC,registry_version DESC LIMIT 1)
             AND competition.canonical_name=ANY(%s)
             AND EXISTS (
               SELECT 1 FROM prediction_snapshots prediction
               JOIN model_artifacts artifact ON artifact.id=prediction.model_artifact_id
               WHERE prediction.fixture_id=fixture.id
                 AND artifact.artifact_hash=%s
                 AND prediction.registry_role='CHALLENGER'
             )
             AND NOT EXISTS (
               SELECT 1 FROM football_market_attempts attempt
               WHERE attempt.fixture_id=fixture.id AND attempt.attempt_date=%s
             )
             AND NOT EXISTS (
               SELECT 1 FROM football_market_attempt_outcomes retry
               WHERE retry.fixture_id=fixture.id AND
                 (retry.outcome='TERMINAL_PROVIDER_FAILURE' OR
                  (retry.outcome='RETRYABLE_FAILURE' AND retry.retry_after>%s))
                 AND NOT EXISTS (SELECT 1 FROM football_market_attempt_outcomes newer
                   WHERE newer.fixture_id=retry.fixture_id AND
                     (newer.attempt_date,newer.attempt_number)>(retry.attempt_date,retry.attempt_number))
             )
           ORDER BY fixture.kickoff_at,fixture.id LIMIT 24""",
        (
            as_of,
            as_of + StageSchedulePolicy().early_offset,
            list(ODDS_API_IO_COMPETITION_ALIASES),
            artifact_hash,
            as_of.date(),
            as_of,
        ),
    ).fetchall()
    freshness = FreshnessPolicy()
    return [
        row
        for row in rows
        if (row[3] is None and row[4] is None)
        or (
            freshness.classify(
                as_of=as_of, kickoff_at=row[1], provider_updated_at=row[3], retrieved_at=row[4]
            )
            is not FreshnessState.FRESH
        )
    ]


def acquire_scheduled_shadow_markets(
    connection: psycopg.Connection[Any],
    environment: dict[str, str],
    *,
    as_of: datetime,
    artifact_hash: str,
    transport: Any,
    due_rows: list[tuple[object, ...]] | None = None,
) -> dict[str, object]:
    """One bounded, durable opportunity using the existing market acquisition engine."""

    due = (
        scheduled_shadow_market_due_rows(connection, as_of, artifact_hash)
        if due_rows is None
        else due_rows
    )
    selected = due[:2]
    if not selected:
        return {
            "status": "NO_DUE_MARKET",
            "fixtures_attempted": 0,
            "snapshots_persisted": 0,
            "continuation_required": False,
        }
    if not environment.get("ODDS_API_IO_KEY", "").strip():
        return {
            "status": "BLOCKED_MARKET_PROVIDER_NOT_CONFIGURED",
            "service_obligation_satisfied": False,
            "fixtures_attempted": 0,
            "snapshots_persisted": 0,
            "continuation_required": True,
        }
    before = len(transport.calls)
    executor = BootstrapExecutor(connection, environment, transport=transport)
    ids = [row[0] for row in selected]
    outcomes = {}
    # Cache retention, mappings, immutable quotes, outcomes and completion commit together.
    # A refused resource admission or persistence failure leaves no false marker.
    with connection.transaction():
        snapshots = executor._markets(ids, as_of.date(), 2, outcomes=outcomes)
        if set(outcomes) != set(ids):
            raise ValueError("MARKET_OUTCOME_INCOMPLETE")
        persisted_outcomes = [
            persist_market_outcome(connection, fid, as_of, outcomes[fid]) for fid in ids
        ]
    calls = len(transport.calls) - before
    retry_pending = any(item["outcome"] == "RETRYABLE_FAILURE" for item in persisted_outcomes)
    return {
        "status": "MARKET_RETRY_CONTINUATION"
        if retry_pending
        else ("BOUNDED_MARKET_ATTEMPT" if calls else "CACHE_ONLY_MARKET_ATTEMPT"),
        "fixtures_attempted": len(ids),
        "snapshots_persisted": snapshots,
        "provider_calls": calls,
        "outcomes": persisted_outcomes,
        "durable_retry_obligation": retry_pending,
        "continuation_required": retry_pending or len(due) > len(selected),
    }


def _market_decision_value_priority(
    *, feq: float | None, freshness: FreshnessState, has_market: bool
) -> tuple[int, float]:
    """Rank free market acquisition by current decision value, never M9 outcome."""

    quality = float(feq) if feq is not None else -1.0
    if (
        quality >= M9_MINIMUM_FEQ
        and has_market
        and freshness
        in {
            FreshnessState.AGING,
            FreshnessState.STALE,
        }
    ):
        tier = 0
    elif quality >= M9_MINIMUM_FEQ:
        tier = 1
    elif quality >= 40.0:
        tier = 2
    else:
        tier = 3
    return tier, -quality


def _market_provider_route(
    *, competition: str, feq: float | None, freshness: FreshnessState
) -> str:
    """Choose acquisition by objective evidence value, never model edge or EV."""

    if (
        competition == "Ligue 2"
        and feq is not None
        and feq >= M9_MINIMUM_FEQ
        and freshness in {FreshnessState.AGING, FreshnessState.STALE}
    ):
        return "the_odds_api"
    return "odds_api_io"


def _artifact_scope(
    artifacts: Sequence[tuple[Any, ...]],
    *,
    competition_id: UUID,
    home_team_id: UUID,
    away_team_id: UUID,
) -> tuple[bool, list[dict[str, object]]]:
    failures: list[dict[str, object]] = []
    for artifact_id, variant, route_kind, parameters in artifacts:
        values = parameters or {}
        intercepts = values.get("competition_intercepts", {})
        attack = values.get("attack", {})
        defence = values.get("defence", {})
        missing = []
        if str(competition_id) not in intercepts:
            missing.append("competition")
        for label, team_id in (("home_team", home_team_id), ("away_team", away_team_id)):
            if str(team_id) not in attack or str(team_id) not in defence:
                missing.append(label)
        if not missing:
            return True, failures
        failures.append(
            {
                "artifact_id": str(artifact_id),
                "variant": str(variant),
                "route_kind": route_kind,
                "missing": missing,
            }
        )
    return False, failures


def _forecast_gap_diagnostics(
    connection: psycopg.Connection[Any], *, as_of: datetime, horizon_end: datetime
) -> dict[str, object]:
    artifacts = connection.execute(
        """SELECT id, model_variant, fitting_configuration->>'route_kind', fitted_parameters
           FROM model_artifacts
           WHERE status IN ('SHADOW_ELIGIBLE','PRODUCTION_ELIGIBLE')
             AND data_class='MODEL_BASIC' AND prediction_stage='EARLY'
           ORDER BY created_at DESC,id DESC"""
    ).fetchall()
    rows = connection.execute(
        """SELECT fixture.id, fixture.kickoff_at, competition.canonical_name,
                  season.competition_id, fixture.home_team_id, fixture.away_team_id,
                  home.canonical_name, away.canonical_name, feature.data_class,
                  prediction.id,
                  (SELECT count(*)::int FROM fixture_current_results result
                   JOIN fixtures past ON past.id=result.fixture_id
                   WHERE past.kickoff_at < fixture.kickoff_at
                     AND fixture.home_team_id IN (
                         past.home_team_id,past.away_team_id
                     )) home_history,
                  (SELECT count(*)::int FROM fixture_current_results result
                   JOIN fixtures past ON past.id=result.fixture_id
                   WHERE past.kickoff_at < fixture.kickoff_at
                     AND fixture.away_team_id IN (past.home_team_id,past.away_team_id)) away_history
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id=fixture.competition_season_id
           JOIN competitions competition ON competition.id=season.competition_id
           JOIN teams home ON home.id=fixture.home_team_id
           JOIN teams away ON away.id=fixture.away_team_id
           LEFT JOIN LATERAL (
             SELECT data_class FROM feature_snapshots WHERE fixture_id=fixture.id
             ORDER BY prediction_timestamp DESC,created_at DESC,id DESC LIMIT 1
           ) feature ON TRUE
           LEFT JOIN LATERAL (
             SELECT id FROM prediction_snapshots WHERE fixture_id=fixture.id
               AND registry_role='CHALLENGER'
               AND prediction_timestamp >= COALESCE(
                   (SELECT max(latest_feature.prediction_timestamp)
                    FROM feature_snapshots latest_feature
                    WHERE latest_feature.fixture_id=fixture.id),
                   prediction_timestamp
               )
             ORDER BY prediction_timestamp DESC,created_at DESC,id DESC LIMIT 1
           ) prediction ON TRUE
           WHERE competition.canonical_name=ANY(%s)
             AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at>%s AND fixture.kickoff_at<=%s
           ORDER BY fixture.kickoff_at,fixture.id""",
        (list(target.canonical_name for target in TARGETS), as_of, horizon_end),
    ).fetchall()
    details = []
    reasons = Counter()
    result_requests = 0
    for row in rows:
        if row[9] is not None:
            continue
        scope_compatible, scope_failures = _artifact_scope(
            artifacts,
            competition_id=row[3],
            home_team_id=row[4],
            away_team_id=row[5],
        )
        base_reason = (
            "TEAM_HISTORY_UNAVAILABLE"
            if row[8] == "MODEL_DEGRADED"
            else "ARTIFACT_SCOPE_INCOMPATIBLE"
        )
        missing_priors = {
            "home": int(int(row[10]) == 0),
            "away": int(int(row[11]) == 0),
        }
        convertible = bool(scope_compatible and sum(missing_priors.values()) > 0)
        minimum_fix = (
            f"{sum(missing_priors.values())} RESULT_ONLY_TEAM_PRIOR_REQUESTS"
            if convertible
            else "NO_LEGITIMATE_FIX_UNDER_CURRENT_ARTIFACTS"
        )
        result_requests += sum(missing_priors.values()) if convertible else 0
        reasons[base_reason] += 1
        details.append(
            {
                "fixture_id": str(row[0]),
                "fixture": f"{row[6]} v {row[7]}",
                "kickoff": row[1].isoformat(),
                "competition": row[2],
                "reason": base_reason,
                "data_class": row[8],
                "history_counts": {"home": int(row[10]), "away": int(row[11])},
                "minimum_missing_result_priors": missing_priors,
                "artifact_scope_compatible_after_history": scope_compatible,
                "minimum_legitimate_fix": minimum_fix,
                "artifact_scope_failures": scope_failures,
            }
        )
    return {
        "count": len(details),
        "reason_distribution": dict(sorted(reasons.items())),
        "targetable_result_requests": result_requests,
        "details": details,
    }


def _mean_feq_dimension(feq_inputs: dict[str, Any], dimension: str) -> float | None:
    values = [feq_inputs.get(side, {}).get(dimension, {}).get("value") for side in ("home", "away")]
    numeric = [float(value) for value in values if isinstance(value, (int, float))]
    return math.fsum(numeric) / len(numeric) if numeric else None


def _team_process_plan(
    connection: psycopg.Connection[Any],
    *,
    as_of: datetime,
    horizon_end: datetime,
    unit_capacity: int,
) -> dict[str, object]:
    rows = connection.execute(
        """SELECT fixture.id,fixture.kickoff_at,competition.canonical_name,
                  fixture.home_team_id,fixture.away_team_id,
                  home.canonical_name,away.canonical_name,feature.feq_inputs
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id=fixture.competition_season_id
           JOIN competitions competition ON competition.id=season.competition_id
           JOIN teams home ON home.id=fixture.home_team_id
           JOIN teams away ON away.id=fixture.away_team_id
           JOIN LATERAL (
             SELECT feq_inputs FROM feature_snapshots WHERE fixture_id=fixture.id
             ORDER BY prediction_timestamp DESC,created_at DESC,id DESC LIMIT 1
           ) feature ON TRUE
           WHERE competition.canonical_name=ANY(%s)
             AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at>%s AND fixture.kickoff_at<=%s
             AND EXISTS (SELECT 1 FROM prediction_snapshots prediction
                         WHERE prediction.fixture_id=fixture.id
                           AND prediction.registry_role='CHALLENGER')
           ORDER BY fixture.kickoff_at,fixture.id""",
        (list(ODDS_API_IO_COMPETITION_ALIASES), as_of, horizon_end),
    ).fetchall()
    candidates: list[dict[str, object]] = []
    for row in rows:
        history = _mean_feq_dimension(row[7] or {}, "history") or 0.0
        schedule = _mean_feq_dimension(row[7] or {}, "schedule") or 0.0
        projected_feq = round(
            (0.14 * history + 0.16 * 100.0 + 0.08 * schedule) / 0.38,
            6,
        )
        if projected_feq < M9_MINIMUM_FEQ:
            continue
        provider_fixture_ids: set[str] = set()
        team_details = []
        feasible = True
        for team_id, team_name in ((row[3], row[5]), (row[4], row[6])):
            priors = connection.execute(
                """SELECT mapping.provider_entity_id,
                          count(DISTINCT CASE WHEN statistic.canonical_stat_key=ANY(%s)
                                             THEN statistic.canonical_stat_key END)::int
                   FROM fixture_current_results result
                   JOIN fixtures past ON past.id=result.fixture_id
                   JOIN provider_entity_mappings mapping ON mapping.fixture_id=past.id
                     AND mapping.provider='highlightly' AND mapping.entity_type='FIXTURE'
                     AND mapping.valid_to IS NULL
                   LEFT JOIN team_match_statistics statistic ON statistic.fixture_id=past.id
                     AND statistic.team_id=%s
                   WHERE past.kickoff_at<%s AND %s IN (past.home_team_id,past.away_team_id)
                   GROUP BY past.id,past.kickoff_at,mapping.provider_entity_id
                   ORDER BY past.kickoff_at DESC,past.id""",
                (list(PROCESS_KEYS), team_id, row[1], team_id),
            ).fetchall()
            complete = sum(int(item[1]) == len(PROCESS_KEYS) for item in priors)
            needed = max(0, PROCESS_PRIORS_REQUIRED - complete)
            selected = [str(item[0]) for item in priors if int(item[1]) < len(PROCESS_KEYS)][
                :needed
            ]
            feasible = feasible and len(selected) == needed
            provider_fixture_ids.update(selected)
            team_details.append(
                {
                    "team": str(team_name),
                    "complete_process_priors": complete,
                    "additional_statistics_fixtures": needed,
                }
            )
        if feasible and provider_fixture_ids:
            candidates.append(
                {
                    "fixture_id": str(row[0]),
                    "fixture": f"{row[5]} v {row[6]}",
                    "kickoff": row[1].isoformat(),
                    "competition": row[2],
                    "projected_feq": projected_feq,
                    "provider_fixture_ids": sorted(provider_fixture_ids),
                    "teams": team_details,
                }
            )
    selected: list[dict[str, object]] = []
    selected_ids: set[str] = set()
    if candidates and unit_capacity > 0:
        pool = candidates[:18]
        best: tuple[tuple[object, ...], tuple[dict[str, object], ...], set[str]] | None = None
        for size in range(1, len(pool) + 1):
            for subset in combinations(pool, size):
                request_ids = {
                    provider_id
                    for candidate in subset
                    for provider_id in candidate["provider_fixture_ids"]  # type: ignore[union-attr]
                }
                if len(request_ids) > unit_capacity:
                    continue
                key: tuple[object, ...] = (
                    len(subset),
                    -len(request_ids),
                    tuple(sorted(str(candidate["kickoff"]) for candidate in subset)),
                )
                if best is None or key > best[0]:
                    best = (key, subset, request_ids)
        if best is not None:
            selected = list(best[1])
            selected_ids = best[2]
    return {
        "purpose": "EXISTING_FEQ_TEAM_PROCESS_COMPONENT",
        "candidate_fixtures": len(candidates),
        "target_fixtures": selected,
        "target_fixture_count": len(selected),
        "provider_fixture_ids": sorted(selected_ids),
        "requests": len(selected_ids),
        "expected_units": len(selected_ids),
        "expected_decision_ready_gain_max": len(selected),
        "quota_capacity_after_schedule_and_reserve": max(0, unit_capacity),
        "result_only_requests": 0,
        "lineup_requests": 0,
        "player_box_requests": 0,
    }


def _cached_odds_events(
    connection: psycopg.Connection[Any],
) -> tuple[list[dict[str, Any]], datetime | None]:
    row = connection.execute(
        """SELECT payload,observed_at FROM provider_response_cache
           WHERE provider='odds_api_io' AND operation='william_hill_event_discovery'
           ORDER BY observed_at DESC LIMIT 1"""
    ).fetchone()
    return (_rows(row[0]), row[1]) if row else ([], None)


def _wh_root_cause_plan(
    connection: psycopg.Connection[Any], *, as_of: datetime, horizon_end: datetime
) -> dict[str, object]:
    events, cache_observed_at = _cached_odds_events(connection)
    due_rows = _market_due_rows(connection, as_of, horizon_end)
    due = {item[0]: item[2] for item in due_rows}
    selected_due_order = [
        fixture_id
        for fixture_id, competition, _ in due_rows
        if competition in ODDS_API_IO_COMPETITION_ALIASES
    ][:MARKET_DECISION_VALUE_BATCH_SIZE]
    selected_due_ids = set(selected_due_order)
    rows = connection.execute(
        """SELECT fixture.id,fixture.kickoff_at,competition.canonical_name,
                  home.canonical_name,away.canonical_name,
                  market.id,market.provider_event_id,feature.feq_inputs
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id=fixture.competition_season_id
           JOIN competitions competition ON competition.id=season.competition_id
           JOIN teams home ON home.id=fixture.home_team_id
           JOIN teams away ON away.id=fixture.away_team_id
           LEFT JOIN LATERAL (
             SELECT id,provider_event_id FROM market_snapshots
             WHERE fixture_id=fixture.id AND market='MATCH_RESULT_1X2'
             ORDER BY COALESCE(provider_updated_at,retrieved_at) DESC,
                      observed_at DESC,created_at DESC,id DESC LIMIT 1
           ) market ON TRUE
           LEFT JOIN LATERAL (
             SELECT feq_inputs FROM feature_snapshots
             WHERE fixture_id=fixture.id
             ORDER BY prediction_timestamp DESC,created_at DESC,id DESC LIMIT 1
           ) feature ON TRUE
           WHERE competition.canonical_name=ANY(%s)
             AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at>%s AND fixture.kickoff_at<=%s
           ORDER BY fixture.kickoff_at,fixture.id""",
        (list(target.canonical_name for target in TARGETS), as_of, horizon_end),
    ).fetchall()
    distribution = Counter()
    targets = [str(value) for value in selected_due_order]
    details = []
    missing_gain = freshness_gain = 0
    provider_routes: dict[str, list[str]] = {"odds_api_io": [], "the_odds_api": []}
    for fixture_id, kickoff, competition, home, away, market_id, event_id, feq_inputs in rows:
        due_state = due.get(fixture_id)
        if market_id is not None and due_state is None:
            reason = "FRESH_NO_REQUEST"
        elif competition not in ODDS_API_IO_COMPETITION_ALIASES:
            reason = "UNSUPPORTED_FIXTURE_PROVIDER_COVERAGE_GAP"
        elif market_id is not None:
            reason = f"{due_state}_SNAPSHOT_TARGETED_FOR_REFRESH"
        else:
            provider_league = ODDS_API_IO_COMPETITION_ALIASES[competition]
            exact = []
            kickoff_candidates = []
            for event in events:
                if _league_name_from_event(event) != provider_league:
                    continue
                try:
                    event_kickoff = datetime.fromisoformat(
                        str(event.get("date") or event.get("commence_time")).replace("Z", "+00:00")
                    ).astimezone(UTC)
                except (TypeError, ValueError):
                    continue
                if abs(event_kickoff - kickoff.astimezone(UTC)) > timedelta(minutes=10):
                    continue
                kickoff_candidates.append(event)
                if _exact_odds_api_io_alias(
                    canonical_name=home,
                    provider_name=_name_from_event(event, "home"),
                    provider_league_name=provider_league,
                ) and _exact_odds_api_io_alias(
                    canonical_name=away,
                    provider_name=_name_from_event(event, "away"),
                    provider_league_name=provider_league,
                ):
                    exact.append(event)
            if exact:
                reason = "PROVIDER_EVENT_KNOWN_NO_WH_SNAPSHOT"
                event_id = _provider_id(exact[0])
            elif kickoff_candidates:
                reason = "EVENT_MAPPING_MISSING_EXACT_TEAM_ALIAS"
            else:
                reason = "PROVIDER_EVENT_UNAVAILABLE"
        targeted = fixture_id in selected_due_ids
        if fixture_id in due and competition in ODDS_API_IO_COMPETITION_ALIASES and not targeted:
            reason = "DEFERRED_BY_DECISION_VALUE_PRIORITY"
        distribution[reason] += 1
        if targeted:
            freshness_gain += 1
            missing_gain += int(
                market_id is None and reason == "PROVIDER_EVENT_KNOWN_NO_WH_SNAPSHOT"
            )
            feq = ShadowService._product_feq(feq_inputs or {})
            provider_route = _market_provider_route(
                competition=competition,
                feq=feq,
                freshness=FreshnessState(due_state),
            )
            provider_routes[provider_route].append(str(fixture_id))
        else:
            provider_route = None
        details.append(
            {
                "fixture_id": str(fixture_id),
                "fixture": f"{home} v {away}",
                "competition": competition,
                "kickoff": kickoff.isoformat(),
                "reason": reason,
                "targeted": targeted,
                "provider_event_id": event_id,
                "provider_route": provider_route,
            }
        )
    return {
        "missing_reason_distribution": dict(sorted(distribution.items())),
        "fixtures_targeted": len(targets),
        "fixture_ids": targets,
        "provider_routes": provider_routes,
        "expected_wh_fixture_gain_max": missing_gain,
        "expected_freshness_gain_max": freshness_gain,
        "priority_policy": "HIGH_FEQ_STALE_AGING_THEN_HIGH_FEQ_MISSING_THEN_FEQ_DESC",
        "batch_size": MARKET_DECISION_VALUE_BATCH_SIZE,
        "eligible_supported_due": sum(
            competition in THE_ODDS_API_SPORT_KEYS for _, competition, _ in due_rows
        ),
        "deferred_by_priority": max(
            0,
            sum(competition in ODDS_API_IO_COMPETITION_ALIASES for _, competition, _ in due_rows)
            - len(selected_due_ids),
        ),
        "event_cache_observed_at": cache_observed_at.isoformat() if cache_observed_at else None,
        "details": details,
    }


def _prediction_synchronization_plan(
    connection: psycopg.Connection[Any],
    *,
    as_of: datetime,
    horizon_end: datetime,
    planned_market_fixture_ids: Sequence[UUID] = (),
    football_evidence_fixture_ids: Sequence[UUID] = (),
) -> dict[str, object]:
    """Plan local append-only forecasts needed for one coherent current chain."""

    now = _aware(as_of)
    planned_market = set(planned_market_fixture_ids)
    football_evidence = set(football_evidence_fixture_ids)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT fixture.id, fixture.kickoff_at,
                      competition.canonical_name AS competition,
                      home.canonical_name AS home_team, away.canonical_name AS away_team,
                      feature.id AS feature_id,
                      feature.prediction_timestamp AS feature_cutoff,
                      prediction.id AS prediction_id,
                      prediction.prediction_timestamp AS prediction_cutoff,
                      market.id AS market_id, market.provider_updated_at,
                      market.observed_at AS market_observed_at, market.retrieved_at,
                      market.created_at AS market_created_at,
                      EXISTS (
                        SELECT 1 FROM prospective_observations observation
                        WHERE observation.fixture_id=fixture.id
                          AND observation.stage='EARLY'
                          AND observation.prospective_valid
                      ) AS prospective_early_captured
               FROM fixtures fixture
               JOIN competition_seasons season ON season.id=fixture.competition_season_id
               JOIN competitions competition ON competition.id=season.competition_id
               JOIN teams home ON home.id=fixture.home_team_id
               JOIN teams away ON away.id=fixture.away_team_id
               LEFT JOIN LATERAL (
                 SELECT id,prediction_timestamp FROM feature_snapshots
                 WHERE fixture_id=fixture.id
                 ORDER BY prediction_timestamp DESC,created_at DESC,id DESC LIMIT 1
               ) feature ON TRUE
               LEFT JOIN LATERAL (
                 SELECT value.id,value.prediction_timestamp
                 FROM prediction_snapshots value
                 JOIN model_artifacts artifact ON artifact.id=value.model_artifact_id
                 WHERE value.fixture_id=fixture.id AND value.registry_role='CHALLENGER'
                 ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind'=%s
                                   THEN 1 ELSE 0 END DESC,
                          value.prediction_timestamp DESC,value.created_at DESC,value.id DESC
                 LIMIT 1
               ) prediction ON TRUE
               LEFT JOIN LATERAL (
                 SELECT id,provider_updated_at,observed_at,retrieved_at,created_at
                 FROM market_snapshots
                 WHERE fixture_id=fixture.id AND market='MATCH_RESULT_1X2'
                 ORDER BY COALESCE(provider_updated_at,retrieved_at) DESC,
                          observed_at DESC,retrieved_at DESC,created_at DESC,id DESC LIMIT 1
               ) market ON TRUE
               WHERE competition.canonical_name=ANY(%s)
                 AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
                 AND fixture.kickoff_at>%s AND fixture.kickoff_at<=%s
               ORDER BY fixture.kickoff_at,fixture.id""",
            (
                TEAM_SPECIFIC_ROUTE,
                list(target.canonical_name for target in TARGETS),
                now,
                horizon_end,
            ),
        )
        rows = [dict(row) for row in cursor.fetchall()]
    policy = StageSchedulePolicy()
    due_ids: list[str] = []
    reasons = Counter()
    details = []
    comparison_fixtures = 0
    prospective_due = 0
    for row in rows:
        fixture_id = row["id"]
        stage_open = policy.due(PredictionStage.EARLY, row["kickoff_at"], now)
        stage_start, stage_end = policy.window(PredictionStage.EARLY, row["kickoff_at"])
        market_times = [
            row[key]
            for key in (
                "provider_updated_at",
                "market_observed_at",
                "retrieved_at",
                "market_created_at",
            )
            if row[key] is not None
        ]
        market_available_at = max(market_times) if market_times else None
        due_reason = None
        if not stage_open:
            due_reason = (
                "EARLY_WINDOW_NOT_OPEN" if now < stage_start else "EARLY_SAFETY_CUTOFF_REACHED"
            )
        elif fixture_id in football_evidence:
            due_reason = "FOOTBALL_EVIDENCE_REFRESH_PLANNED"
        elif fixture_id in planned_market:
            due_reason = "MARKET_REFRESH_PLANNED"
        elif (
            row["prediction_id"] is not None
            and market_available_at is not None
            and (market_available_at > row["prediction_cutoff"])
        ):
            due_reason = "MARKET_AFTER_LATEST_PREDICTION"
        elif row["prediction_id"] is None and row["feature_id"] is None:
            due_reason = "CURRENT_FORECAST_MISSING"
        elif (
            row["prediction_id"] is None
            and market_available_at is not None
            and (row["feature_cutoff"] is None or market_available_at > row["feature_cutoff"])
        ):
            due_reason = "MARKET_AFTER_LATEST_FORECAST_ATTEMPT"
        elif row["prediction_id"] is None:
            due_reason = "CURRENT_FORECAST_UNAVAILABLE_NO_NEW_EVIDENCE"
        else:
            due_reason = "CURRENT_CHAIN_SYNCHRONIZED"
        synchronization_due = bool(
            stage_open
            and due_reason
            in {
                "FOOTBALL_EVIDENCE_REFRESH_PLANNED",
                "MARKET_REFRESH_PLANNED",
                "MARKET_AFTER_LATEST_PREDICTION",
                "CURRENT_FORECAST_MISSING",
                "MARKET_AFTER_LATEST_FORECAST_ATTEMPT",
            }
        )
        if synchronization_due:
            due_ids.append(str(fixture_id))
        reasons[due_reason] += 1
        has_market_after_plan = row["market_id"] is not None or fixture_id in planned_market
        has_forecast_after_plan = row["prediction_id"] is not None or synchronization_due
        comparison_fixtures += int(has_market_after_plan and has_forecast_after_plan)
        prospective_due += int(stage_open and not row["prospective_early_captured"])
        details.append(
            {
                "fixture_id": str(fixture_id),
                "fixture": f"{row['home_team']} v {row['away_team']}",
                "competition": row["competition"],
                "kickoff": row["kickoff_at"].isoformat(),
                "prediction_id": str(row["prediction_id"]) if row["prediction_id"] else None,
                "prediction_cutoff": (
                    row["prediction_cutoff"].isoformat() if row["prediction_cutoff"] else None
                ),
                "market_id": str(row["market_id"]) if row["market_id"] else None,
                "market_available_at": (
                    market_available_at.isoformat() if market_available_at else None
                ),
                "stage": PredictionStage.EARLY.value,
                "stage_window_end": stage_end.isoformat(),
                "reason": due_reason,
                "synchronization_due": synchronization_due,
            }
        )
    return {
        "fixtures_considered": len(rows),
        "fixtures_requiring_new_feature_prediction": len(due_ids),
        "fixture_ids": due_ids,
        "reason_distribution": dict(sorted(reasons.items())),
        "comparison_fixtures_to_materialize": comparison_fixtures,
        "decision_fixtures_to_rerun": len(rows),
        "decision_outcomes_to_rerun": len(rows) * 3,
        "prospective_captures_due": prospective_due,
        "model_market_inputs": 0,
        "provider_calls": 0,
        "details": details,
    }


def build_product_refresh_plan(
    connection: psycopg.Connection[Any], *, as_of: datetime
) -> ProductRefreshPlan:
    now = _aware(as_of)
    london = ZoneInfo("Europe/London")
    horizon_start = now.astimezone(london).date()
    horizon_end = datetime.combine(
        horizon_start + timedelta(days=PRODUCT_HORIZON_DAYS + 1),
        datetime.min.time(),
        tzinfo=london,
    ).astimezone(UTC)
    usage = _usage_today(connection)
    fixture_population = build_fixture_population_plan(
        connection,
        as_of=now,
        used_today=usage["highlightly"],
        catalogue_units=0,
    )
    dates_due = len(fixture_population.work)
    fixture_units = fixture_population.requests_max
    market_due = _market_due_rows(connection, now, horizon_end)
    mappable = sum(competition in THE_ODDS_API_SPORT_KEYS for _, competition, _ in market_due)
    forecast_gaps = _forecast_gap_diagnostics(connection, as_of=now, horizon_end=horizon_end)
    history_capacity = max(
        0,
        HIGHLIGHTLY_ALLOWANCE - usage["highlightly"] - fixture_units - HIGHLIGHTLY_RESERVE,
    )
    history = _team_process_plan(
        connection,
        as_of=now,
        horizon_end=horizon_end,
        unit_capacity=history_capacity,
    )
    history_units = int(history["expected_units"])
    wh_plan = _wh_root_cause_plan(connection, as_of=now, horizon_end=horizon_end)
    provider_routes = dict(wh_plan.get("provider_routes", {}))
    oio_targets = list(provider_routes.get("odds_api_io", []))
    toa_targets = list(provider_routes.get("the_odds_api", []))
    market_targets = len(oio_targets) + len(toa_targets)
    if not market_targets and mappable:
        oio_targets = [
            str(fixture_id)
            for fixture_id, competition, _ in market_due
            if competition in ODDS_API_IO_COMPETITION_ALIASES
        ][:MARKET_DECISION_VALUE_BATCH_SIZE]
        provider_routes["odds_api_io"] = oio_targets
        wh_plan["provider_routes"] = provider_routes
        market_targets = len(oio_targets)
    oio_fixture_ids = [UUID(value) for value in oio_targets]
    durable_oio_mappings = _active_verified_odds_api_io_fixture_mappings(
        connection, oio_fixture_ids
    )
    oio_discovery_requests = int(
        bool(oio_fixture_ids)
        and any(fixture_id not in durable_oio_mappings for fixture_id in oio_fixture_ids)
    )
    oio_requests = oio_discovery_requests + min(MAX_ODDS_BATCHES, ceil(len(oio_targets) / 10))
    wh_plan["odds_api_io_mapping_reuse"] = {
        "targets": len(oio_fixture_ids),
        "verified_durable_mappings": len(durable_oio_mappings),
        "discovery_requests": oio_discovery_requests,
        "policy": "DIRECT_EVENT_REFRESH_AFTER_UNAMBIGUOUS_VERIFIED_MAPPING",
    }
    toa_competitions = {
        detail["competition"]
        for detail in wh_plan.get("details", [])
        if detail.get("fixture_id") in toa_targets
    }
    toa_requests = len(toa_competitions)
    market_requests = oio_requests + toa_requests
    planned_market_ids = [UUID(value) for value in (*oio_targets, *toa_targets)]
    planned_history_ids = [
        UUID(str(item["fixture_id"]))
        for item in history.get("target_fixtures", [])
        if isinstance(item, dict) and item.get("fixture_id")
    ]
    synchronization = _prediction_synchronization_plan(
        connection,
        as_of=now,
        horizon_end=horizon_end,
        planned_market_fixture_ids=planned_market_ids,
        football_evidence_fixture_ids=planned_history_ids,
    )
    highlightly_after = HIGHLIGHTLY_ALLOWANCE - usage["highlightly"] - fixture_units - history_units
    toa_after = THE_ODDS_API_ALLOWANCE - usage["the_odds_api"] - toa_requests
    return ProductRefreshPlan(
        now,
        horizon_start,
        horizon_end,
        dates_due,
        fixture_units,
        fixture_units,
        history_units,
        history_units,
        len(market_due),
        mappable,
        market_requests,
        market_requests,
        usage["highlightly"],
        usage["odds_api_io"],
        usage["the_odds_api"],
        highlightly_after,
        ODDS_API_IO_ALLOWANCE - usage["odds_api_io"] - oio_requests,
        toa_after,
        highlightly_after >= HIGHLIGHTLY_RESERVE
        and ODDS_API_IO_ALLOWANCE - usage["odds_api_io"] - oio_requests >= ODDS_API_IO_RESERVE
        and toa_after >= THE_ODDS_API_RESERVE,
        {
            "forecast_gaps": forecast_gaps,
            "fixture_population": fixture_population.serializable(),
            "history": history,
            "market": wh_plan,
            "prediction_synchronization": synchronization,
            "comparison": {
                "fixtures_to_materialize": synchronization["comparison_fixtures_to_materialize"],
                "provider_calls": 0,
            },
            "decisions": {
                "fixtures_to_rerun": synchronization["decision_fixtures_to_rerun"],
                "outcomes_to_rerun": synchronization["decision_outcomes_to_rerun"],
                "provider_calls": 0,
            },
            "prospective_captures": {
                "legitimately_due": synchronization["prospective_captures_due"],
                "provider_calls": 0,
            },
            "decision_evidence": {
                "existing_m9_minimum_feq": M9_MINIMUM_FEQ,
                "threshold_changes": 0,
                "expected_decision_ready_gain_max": history["expected_decision_ready_gain_max"],
            },
            "canonical_registry": registry_report(),
        },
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


def _checkpoint_fixture_page(
    connection: psycopg.Connection[Any],
    *,
    day: date,
    mode: str,
    next_offset: int,
    total_count: int | None,
    state: str,
    observed_at: datetime | None,
    refresh_after: datetime | None,
    fingerprint: str | None,
    registry_version: str | None = None,
    evidence_response_hash: str | None = None,
) -> None:
    registry_version = registry_version or current_registry_version(connection)
    response_hash = evidence_response_hash
    if fingerprint and response_hash is None:
        row = connection.execute(
            "SELECT response_hash FROM provider_response_cache WHERE request_fingerprint=%s",
            (fingerprint,),
        ).fetchone()
        response_hash = str(row[0]) if row else None
    if state in {"COMPLETE", "PARTIAL_RESUMABLE"}:
        receipt = connection.execute(
            """SELECT 1 FROM fixture_discovery_page_ingestions
               WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s
                 AND query_date=%s LIMIT 1""",
            (fingerprint, response_hash, registry_version, day),
        ).fetchone()
        if receipt is None:
            raise ValueError("discovery checkpoint requires committed page ingestion")
    connection.execute(
        """INSERT INTO fixture_discovery_checkpoints
           (provider,registry_version,discovery_date,operation_mode,next_offset,
            total_count,state,last_successful_at,refresh_after,
            last_cache_fingerprint,last_response_hash)
           VALUES ('highlightly',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (provider,registry_version,discovery_date) DO UPDATE SET
             operation_mode=EXCLUDED.operation_mode,next_offset=EXCLUDED.next_offset,
             total_count=EXCLUDED.total_count,state=EXCLUDED.state,
             last_successful_at=COALESCE(EXCLUDED.last_successful_at,
                                         fixture_discovery_checkpoints.last_successful_at),
             refresh_after=EXCLUDED.refresh_after,
             last_cache_fingerprint=COALESCE(EXCLUDED.last_cache_fingerprint,
                                              fixture_discovery_checkpoints.last_cache_fingerprint),
             last_response_hash=COALESCE(EXCLUDED.last_response_hash,
                                          fixture_discovery_checkpoints.last_response_hash),
             updated_at=CURRENT_TIMESTAMP""",
        (
            registry_version,
            day,
            mode,
            next_offset,
            total_count,
            state,
            observed_at,
            refresh_after,
            fingerprint,
            response_hash,
        ),
    )


def ingest_next_discovery_debt(
    connection: psycopg.Connection[Any],
    *,
    debt=None,
    week_bounds=None,
) -> dict[str, object]:
    """Commit one bounded retained-page chunk, optionally owned by a weekly bulletin."""
    debt = debt if debt is not None else next_pending_debt(connection)
    if debt is None:
        return {"state": "NO_WORK", "rows_processed": 0, "remaining_pages": 0}
    # Legacy background reconciliation may resume an owned weekly page too.
    # Honor its London membership and never create independent date checkpoints.
    if (
        week_bounds is None
        and connection.execute(
            "SELECT to_regclass('weekly_fixture_bulletin_pages') IS NOT NULL LIMIT 1"
        ).fetchone()[0]
    ):
        owner = connection.execute(
            """SELECT week_start FROM weekly_fixture_bulletin_pages
               WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s
               ORDER BY week_start DESC LIMIT 1""",
            (debt.fingerprint, debt.response_hash, debt.registry_version),
        ).fetchone()
        if owner:
            london = ZoneInfo("Europe/London")
            week_bounds = (
                datetime.combine(owner[0], datetime.min.time(), london),
                datetime.combine(owner[0] + timedelta(days=7), datetime.min.time(), london),
            )
    active_leagues = {
        str(row[0])
        for row in connection.execute(
            "SELECT provider_competition_id FROM canonical_competition_registry "
            "WHERE registry_version=%s AND provider='highlightly' AND product_enabled "
            "AND fixture_discovery_enabled AND registry_status='ACTIVE' LIMIT 501",
            (debt.registry_version,),
        ).fetchall()
    }
    if len(active_leagues) >= 501:
        raise RuntimeError("discovery registry bound exceeded")
    # The retained payload is immutable. Read and bound it before deciding whether
    # enough scheduler time remains to open the canonical write transaction.
    try:
        chunk = load_debt_chunk(connection, debt)
    except RetainedDiscoveryEvidenceMissing:
        changed = connection.execute(
            """UPDATE fixture_discovery_ingestion_debts SET
                 state=%s,quarantine_reason='EXACT_RESPONSE_VERSION_MISSING',
                 quarantined_at=CURRENT_TIMESTAMP,updated_at=CURRENT_TIMESTAMP
               WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s
                 AND state='PENDING' RETURNING 1""",
            (
                ORPHANED_RETAINED_PAYLOAD,
                debt.fingerprint,
                debt.response_hash,
                debt.registry_version,
            ),
        ).fetchone()
        if changed is None:
            raise RuntimeError("discovery debt state changed during quarantine")
        remaining = connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_debts WHERE state='PENDING' LIMIT 1"
        ).fetchone()[0]
        return {
            "state": ORPHANED_RETAINED_PAYLOAD,
            "reason": "EXACT_RESPONSE_VERSION_MISSING",
            "date": str(debt.query_date),
            "offset": debt.page_offset,
            "rows_processed": 0,
            "next_row_index": debt.next_row_index,
            "provider_rows": debt.provider_rows,
            "remaining_pages": int(remaining),
            "provider_calls": 0,
        }
    history = HistoricalIngestionService(connection)
    counts = Counter()
    items: list[dict[str, object]] = []
    with (
        runtime_atomic_section(connection, DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS),
        connection.transaction(),
    ):
        locked = connection.execute(
            """SELECT next_row_index,state FROM fixture_discovery_ingestion_debts
               WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s
               FOR UPDATE""",
            (debt.fingerprint, debt.response_hash, debt.registry_version),
        ).fetchone()
        if locked != (debt.next_row_index, "PENDING"):
            raise RuntimeError("discovery debt cursor changed during processing")
        for relative_index, match in enumerate(chunk):
            row_index = debt.next_row_index + relative_index
            provider_fixture_id = str(match.get("id", "")).strip() or None
            outcome = "EXCLUDED"
            reason = "MISSING_LEAGUE"
            fixture_id = None
            league = match.get("league")
            league_id = _provider_id(league) if isinstance(league, dict) else ""
            target = TARGET_BY_LEAGUE.get(league_id)
            outside_week = False
            if week_bounds is not None:
                kickoff = _aware_datetime(match.get("date"))
                outside_week = not week_bounds[0] <= kickoff < week_bounds[1]
            if outside_week:
                reason = "OUTSIDE_LONDON_WEEK"
            elif league_id not in active_leagues:
                reason = "OUTSIDE_ACTIVE_REGISTRY"
            elif target is None:
                outcome, reason = "UNRESOLVED", "ACTIVE_REGISTRY_TARGET_MISSING"
            elif str(league.get("name")) != target.expected_provider_name:
                outcome, reason = "UNRESOLVED", "ACTIVE_REGISTRY_NAME_CONFLICT"
            else:
                try:
                    with connection.transaction():
                        kickoff = _aware_datetime(match.get("date"))
                        source_status = _fixture_status(match)
                        if kickoff.date() != debt.query_date:
                            raise ValueError("provider fixture outside requested UTC date")
                        if source_status == "COMPLETED" and kickoff > datetime.now(UTC):
                            raise ValueError("completed provider fixture has future kickoff")
                        fixture_id = persist_highlightly_fixture(connection, match)
                        if fixture_id is None:
                            raise ValueError("governed fixture insertion failed")
                        final_exists = connection.execute(
                            "SELECT 1 FROM fixture_current_results "
                            "WHERE fixture_id=%s AND result_finality='FINAL' LIMIT 1",
                            (fixture_id,),
                        ).fetchone()
                        if source_status == "COMPLETED" and not final_exists:
                            history.ingest_completed_result(
                                fixture_id=fixture_id,
                                provider="highlightly",
                                match=match,
                                observed_at=debt.observed_at,
                            )
                    outcome, reason = "CANONICALIZED", "EXACT_PROVIDER_IDENTITY"
                    if (
                        week_bounds is not None
                        and connection.execute(
                            """SELECT 1 FROM weekly_fixture_bulletin_pages page
                           JOIN fixture_discovery_ingestion_row_outcomes prior
                             ON prior.request_fingerprint=page.request_fingerprint
                            AND prior.response_hash=page.response_hash
                            AND prior.registry_version=page.registry_version
                           WHERE page.week_start=%s AND prior.provider_fixture_id=%s
                             AND prior.outcome='CANONICALIZED' LIMIT 1""",
                            (week_bounds[0].date(), provider_fixture_id),
                        ).fetchone()
                    ):
                        # Preserve row evidence and any schedule update, but one
                        # provider identity contributes only one weekly admission.
                        outcome, reason = "EXCLUDED", "DUPLICATE_WEEKLY_PROVIDER_ID"
                        fixture_id = None
                    if outcome == "CANONICALIZED":
                        items.append(
                            {
                                "provider_fixture_id": provider_fixture_id,
                                "fixture_id": str(fixture_id),
                                "status": source_status,
                            }
                        )
                except (KeyError, TypeError, ValueError, psycopg.Error) as error:
                    outcome = "UNRESOLVED"
                    reason = "CANONICALIZATION_" + type(error).__name__.upper()
                    fixture_id = None
            connection.execute(
                """INSERT INTO fixture_discovery_ingestion_row_outcomes
                   (request_fingerprint,response_hash,registry_version,row_index,
                    provider_fixture_id,outcome,reason,canonical_fixture_id,source_observed_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    debt.fingerprint,
                    debt.response_hash,
                    debt.registry_version,
                    row_index,
                    provider_fixture_id,
                    outcome,
                    reason,
                    fixture_id,
                    debt.observed_at,
                ),
            )
            counts[outcome] += 1
        next_index = debt.next_row_index + len(chunk)
        terminal = next_index == debt.provider_rows
        connection.execute(
            """UPDATE fixture_discovery_ingestion_debts SET
                 next_row_index=%s,
                 canonicalized_rows=canonicalized_rows+%s,
                 excluded_rows=excluded_rows+%s,
                 unresolved_rows=unresolved_rows+%s,
                 state=%s,completed_at=CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END,
                 updated_at=CURRENT_TIMESTAMP
               WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s""",
            (
                next_index,
                counts["CANONICALIZED"],
                counts["EXCLUDED"],
                counts["UNRESOLVED"],
                "TERMINAL" if terminal else "PENDING",
                terminal,
                debt.fingerprint,
                debt.response_hash,
                debt.registry_version,
            ),
        )
        if terminal:
            record_page_ingestion_evidence(connection, debt)
            if week_bounds is None:
                complete = (
                    debt.provider_rows == 0
                    or debt.page_offset + debt.provider_rows >= debt.total_count
                )
                existing = connection.execute(
                    """SELECT operation_mode FROM fixture_discovery_checkpoints
                       WHERE provider='highlightly' AND registry_version=%s
                         AND discovery_date=%s LIMIT 1""",
                    (debt.registry_version, debt.query_date),
                ).fetchone()
                mode = str(existing[0]) if existing else "BOOTSTRAP"
                today = datetime.now(ZoneInfo("Europe/London")).date()
                refresh_after = (
                    debt.observed_at + schedule_refresh_ttl(max(0, (debt.query_date - today).days))
                    if complete
                    else None
                )
                _checkpoint_fixture_page(
                    connection,
                    day=debt.query_date,
                    mode=mode,
                    next_offset=debt.page_offset + debt.page_limit,
                    total_count=debt.total_count,
                    state="COMPLETE" if complete else "PARTIAL_RESUMABLE",
                    observed_at=debt.observed_at,
                    refresh_after=refresh_after,
                    fingerprint=debt.fingerprint,
                    registry_version=debt.registry_version,
                    evidence_response_hash=debt.response_hash,
                )
    remaining = connection.execute(
        """SELECT count(*) FROM fixture_discovery_ingestion_debts
           WHERE state='PENDING' LIMIT 1""",
    ).fetchone()[0]
    return {
        "state": "PAGE_TERMINAL" if terminal else "CHUNK_COMMITTED",
        "date": str(debt.query_date),
        "offset": debt.page_offset,
        "rows_processed": len(chunk),
        "next_row_index": next_index,
        "provider_rows": debt.provider_rows,
        "canonicalized": counts["CANONICALIZED"],
        "excluded": counts["EXCLUDED"],
        "unresolved": counts["UNRESOLVED"],
        "remaining_pages": int(remaining),
        "items": items,
    }


def _refresh_fixture_horizon(
    connection: psycopg.Connection[Any],
    executor: BootstrapExecutor,
    plan: ProductRefreshPlan,
) -> tuple[list[RefreshItem], dict[str, object], list[str]]:
    items: dict[str, RefreshItem] = {}
    warnings: list[str] = []
    source_counts = Counter()
    page_count = cache_hits = units = 0
    debt_registered = False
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
    registry_version = current_registry_version(connection)
    active_leagues = {
        row[0]
        for row in connection.execute(
            "SELECT provider_competition_id FROM canonical_competition_registry "
            "WHERE registry_version=%s AND provider='highlightly' AND product_enabled "
            "AND fixture_discovery_enabled AND registry_status='ACTIVE' LIMIT 501",
            (registry_version,),
        ).fetchall()
    }
    if len(active_leagues) >= 501:
        raise RuntimeError("discovery registry bound exceeded")
    population = dict(plan.diagnostics.get("fixture_population", {}))
    work = list(population.get("work", []))
    for entry in work:
        if not isinstance(entry, dict):
            continue
        day = date.fromisoformat(str(entry["date"]))
        day_offset = (day - plan.horizon_start).days
        mode = str(entry["mode"])
        offset = int(entry["next_offset"])
        page_bound = min(MAX_FIXTURE_PAGES_PER_DATE, int(entry["requests_max"]))
        pages_for_date = 0
        total = 0
        while pages_for_date < page_bound:
            result = retained_uningested_page(connection, day, offset, registry_version)
            if result is None:
                result = executor.highlightly.matches(
                    limit=PAGE_LIMIT,
                    offset=offset,
                    date=day.isoformat(),
                    mode=AcquisitionMode.FREE_ONLY,
                )
            page_count += 1
            pages_for_date += 1
            cache_hits += int(result.cache_state is CacheState.HIT)
            units += result.request_units
            if result.status not in SUCCESS_STATES:
                warnings.append(f"FIXTURE_SOURCE_{day.isoformat()}:{result.status.value}")
                _checkpoint_fixture_page(
                    connection,
                    day=day,
                    mode=mode,
                    next_offset=offset,
                    total_count=total or None,
                    state=(
                        "BLOCKED_DEVELOPMENT_QUOTA"
                        if result.status is AcquisitionStatus.QUOTA_BLOCKED
                        else "FAILED_RETRYABLE"
                    ),
                    observed_at=None,
                    refresh_after=None,
                    fingerprint=None,
                )
                break
            if getattr(connection, "football_budget", None) is not None:
                debt_registered = register_page_debt(
                    connection,
                    result,
                    day=day,
                    offset=offset,
                    registry_version=registry_version,
                )
                break
            page_rows = _rows(result.payload)
            if len(page_rows) > PAGE_LIMIT:
                raise ValueError("discovery page bound exceeded")
            total = _pagination_total(result.payload, len(page_rows), offset)
            with connection.transaction():
                for match in page_rows:
                    league = match.get("league")
                    if not isinstance(league, dict):
                        continue
                    matched_target = TARGET_BY_LEAGUE.get(_provider_id(league))
                    if _provider_id(league) not in active_leagues:
                        continue
                    if matched_target is None:
                        raise ValueError("active registry fixture has no canonical target")
                    if str(league.get("name")) != matched_target.expected_provider_name:
                        raise ValueError("active registry provider name conflict")
                    provider_fixture_id = _provider_id(match)
                    kickoff = _aware_datetime(match.get("date"))
                    source_status = _fixture_status(match)
                    source_counts[matched_target.canonical_name] += 1
                    if kickoff.date() != day:
                        raise ValueError("provider fixture outside requested UTC date")
                    if source_status == "COMPLETED" and kickoff > datetime.now(UTC):
                        raise ValueError("completed provider fixture has future kickoff")
                    if source_status not in {"SCHEDULED", "POSTPONED"}:
                        fixture_id = persist_highlightly_fixture(connection, match)
                        if fixture_id is None:
                            raise ValueError("governed terminal fixture insertion failed")
                        final_exists = connection.execute(
                            "SELECT 1 FROM fixture_current_results "
                            "WHERE fixture_id=%s AND result_finality='FINAL' LIMIT 1",
                            (fixture_id,),
                        ).fetchone()
                        if source_status == "COMPLETED" and not final_exists:
                            history.ingest_completed_result(
                                fixture_id=fixture_id,
                                provider="highlightly",
                                match=match,
                                observed_at=datetime.now(UTC),
                            )
                        items[provider_fixture_id] = RefreshItem(
                            provider_fixture_id,
                            matched_target.canonical_name,
                            _competition_id(connection, matched_target.canonical_name),
                            fixture_id,
                            kickoff,
                            source_status,
                            "SOURCE_STATUS_EXCLUDED",
                            f"SOURCE_STATUS_{source_status}",
                            {"league_id": matched_target.highlightly_league_id},
                        )
                        continue
                    fixture_id = persist_highlightly_fixture(connection, match)
                    if fixture_id is None:
                        raise ValueError("governed fixture insertion failed")
                    items[provider_fixture_id] = RefreshItem(
                        provider_fixture_id,
                        matched_target.canonical_name,
                        _competition_id(connection, matched_target.canonical_name),
                        fixture_id,
                        kickoff,
                        source_status,
                        "PERSISTED",
                        "EXACT_PROVIDER_LEAGUE_TEAM_ORIENTATION_KICKOFF",
                        {"league_id": matched_target.highlightly_league_id},
                    )
                complete = not page_rows or offset + len(page_rows) >= total
                next_offset = offset + PAGE_LIMIT
                record_page_ingestion(
                    connection,
                    result,
                    day=day,
                    offset=offset,
                    registry_version=registry_version,
                )
                _checkpoint_fixture_page(
                    connection,
                    day=day,
                    mode=mode,
                    next_offset=next_offset,
                    total_count=total,
                    state="COMPLETE" if complete else "PARTIAL_RESUMABLE",
                    observed_at=result.observed_at,
                    refresh_after=(
                        result.observed_at + schedule_refresh_ttl(day_offset) if complete else None
                    ),
                    fingerprint=result.fingerprint,
                )
            if complete:
                break
            offset = next_offset
        if pages_for_date == page_bound and offset + PAGE_LIMIT < total:
            warnings.append(f"FIXTURE_DATE_PAGINATION_BOUND_EXCEEDED:{day.isoformat()}")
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
            "debt_registered": debt_registered,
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


def _refresh_team_process_evidence(
    connection: psycopg.Connection[Any],
    executor: BootstrapExecutor,
    plan: ProductRefreshPlan,
) -> dict[str, object]:
    history = dict(plan.diagnostics.get("history", {}))
    provider_ids = [str(value) for value in history.get("provider_fixture_ids", [])]
    ingestion = HistoricalIngestionService(connection)
    outcomes = []
    for provider_fixture_id in provider_ids:
        row = connection.execute(
            """SELECT fixture.id FROM provider_entity_mappings mapping
               JOIN fixtures fixture ON fixture.id=mapping.fixture_id
               WHERE mapping.provider='highlightly' AND mapping.entity_type='FIXTURE'
                 AND mapping.provider_entity_id=%s AND mapping.valid_to IS NULL
                 AND fixture.fixture_status='COMPLETED'""",
            (provider_fixture_id,),
        ).fetchone()
        if row is None:
            outcomes.append(
                {
                    "provider_fixture_id": provider_fixture_id,
                    "state": "SKIPPED",
                    "reason": "CANONICAL_COMPLETED_FIXTURE_MAPPING_MISSING",
                }
            )
            continue
        result = executor.highlightly.statistics(
            provider_fixture_id, mode=AcquisitionMode.FREE_ONLY
        )
        outcome = {
            "provider_fixture_id": provider_fixture_id,
            "fixture_id": str(row[0]),
            "state": result.status.value,
            "cache": result.cache_state.value,
            "units": result.request_units,
            "observations_added": 0,
        }
        if result.status in SUCCESS_STATES:
            outcome["observations_added"] = ingestion.ingest_completed_statistics(
                fixture_id=row[0],
                provider="highlightly",
                provider_fixture_id=provider_fixture_id,
                statistics_payload=result.payload,
                observed_at=result.observed_at,
            )
        outcomes.append(outcome)
    return {
        "planned_requests": len(provider_ids),
        "executed_records": len(outcomes),
        "units": sum(int(item.get("units", 0)) for item in outcomes),
        "cache_hits": sum(item.get("cache") == CacheState.HIT.value for item in outcomes),
        "observations_added": sum(int(item.get("observations_added", 0)) for item in outcomes),
        "outcomes": outcomes,
        "result_only_requests": 0,
        "lineup_requests": 0,
        "player_box_requests": 0,
    }


def _materialize_forecasts(
    connection: psycopg.Connection[Any],
    *,
    as_of: datetime,
    horizon_end: datetime,
    fixture_ids: Sequence[UUID] | None = None,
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
        """SELECT fixture.id, fixture.kickoff_at, season.competition_id,
                  fixture.home_team_id, fixture.away_team_id
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           JOIN competitions competition ON competition.id = season.competition_id
           WHERE competition.canonical_name = ANY(%s)
             AND fixture.fixture_status IN ('SCHEDULED','POSTPONED')
             AND fixture.kickoff_at > %s AND fixture.kickoff_at <= %s
             AND (%s::uuid[] IS NULL OR fixture.id=ANY(%s))
           ORDER BY fixture.kickoff_at, fixture.id""",
        (
            list(target.canonical_name for target in TARGETS),
            as_of,
            horizon_end,
            list(fixture_ids) if fixture_ids is not None else None,
            list(fixture_ids) if fixture_ids is not None else None,
        ),
    ).fetchall()
    routes = Counter()
    unavailable = Counter()
    details = []
    commit = _code_commit()
    policy = StageSchedulePolicy()
    for fixture_id, kickoff, competition_id, home_team_id, away_team_id in fixture_rows:
        if not policy.due(PredictionStage.EARLY, kickoff, as_of):
            unavailable["EARLY_STAGE_INCOMPATIBLE"] += 1
            details.append(
                {
                    "fixture_id": str(fixture_id),
                    "state": "RETAINED",
                    "reason": "EARLY_STAGE_INCOMPATIBLE",
                }
            )
            continue
        try:
            feature = feature_engine.build_snapshot(
                fixture_id=fixture_id,
                prediction_timestamp=as_of,
                prediction_stage=PredictionStage.EARLY,
            )
        except (ValueError, psycopg.Error) as error:
            reason = f"FEATURE_BUILD_{type(error).__name__.upper()}"
            unavailable[reason] += 1
            details.append(
                {"fixture_id": str(fixture_id), "state": "UNAVAILABLE", "reason": reason}
            )
            continue
        # Materialize evidence even when no artifact can forecast this fixture.
        from .forecast_readiness import persist_readiness

        persist_readiness(connection, feature.content(), feature.content_hash)
        selected = None
        result = None
        compatibility_reasons = []
        for artifact in artifacts:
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
        feature = feature_engine.persist(feature)
        context_engine.persist(
            context_engine.build_snapshot(
                fixture_id=fixture_id,
                prediction_timestamp=as_of,
                prediction_stage=PredictionStage.EARLY,
                m4_snapshot=feature,
            )
        )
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
                "prediction_cutoff": as_of.isoformat(),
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
                      prediction.prediction_timestamp AS prediction_cutoff,
                      prediction.feq_snapshot,
                      COALESCE(artifact.fitting_configuration->>'route_label',
                        CASE WHEN artifact.model_variant = 'DIXON_COLES' THEN %s
                             WHEN artifact.model_variant = 'INDEPENDENT_POISSON' THEN %s END
                      ) AS route_label,
                      market.id AS market_id, market.evidence_state,
                      market.completion_state,
                      market.evidence_quality_state, market.overround_state,
                      market.provider_updated_at, market.observed_at AS market_observed_at,
                      market.retrieved_at, market.created_at AS market_created_at,
                      EXISTS (SELECT 1 FROM market_intelligence_snapshots intelligence
                              WHERE intelligence.fixture_id = fixture.id
                                AND intelligence.comparison_scope = 'SHADOW'
                                AND intelligence.comparison_state = 'COMPARISON_AVAILABLE'
                                AND intelligence.prediction_snapshot_id=prediction.id
                                AND intelligence.market_snapshot_id=market.id
                                AND intelligence.created_at >= %s) AS compared,
                      EXISTS (SELECT 1 FROM decision_snapshots decision
                              WHERE decision.fixture_id = fixture.id AND decision.mode = 'SHADOW'
                                AND decision.decided_at >= %s) AS decided,
                      decision.state AS decision_state,
                      decision.reason_codes AS decision_reason_codes,
                      decision.feq AS decision_feq,
                      decision.baq AS decision_baq,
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
                              WHERE xi.fixture_id = fixture.id) AS xi_available,
                      EXISTS (SELECT 1 FROM provider_entity_mappings mapping
                              WHERE mapping.provider='highlightly' AND mapping.entity_type='TEAM'
                                AND mapping.team_id=fixture.home_team_id
                                AND mapping.valid_to IS NULL) AS home_identity_mapped,
                      EXISTS (SELECT 1 FROM provider_entity_mappings mapping
                              WHERE mapping.provider='highlightly' AND mapping.entity_type='TEAM'
                                AND mapping.team_id=fixture.away_team_id
                                AND mapping.valid_to IS NULL) AS away_identity_mapped
               FROM fixtures fixture
               JOIN competition_seasons season ON season.id = fixture.competition_season_id
               JOIN competitions competition ON competition.id = season.competition_id
               JOIN teams home ON home.id = fixture.home_team_id
               JOIN teams away ON away.id = fixture.away_team_id
               LEFT JOIN LATERAL (
                 SELECT value.id, value.model_artifact_id, value.prediction_timestamp,
                        value.feq_snapshot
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
                 ORDER BY COALESCE(provider_updated_at,retrieved_at) DESC,
                          observed_at DESC, created_at DESC LIMIT 1
               ) market ON TRUE
               LEFT JOIN LATERAL (
                 SELECT id FROM feature_snapshots WHERE fixture_id = fixture.id
                 ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
               ) feature ON TRUE
               LEFT JOIN LATERAL (
                 SELECT id FROM fixture_context_snapshots WHERE fixture_id = fixture.id
                 ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
               ) context ON TRUE
               LEFT JOIN LATERAL (
                 SELECT state,reason_codes,feq,baq FROM decision_snapshots
                 WHERE fixture_id=fixture.id AND mode='SHADOW' AND decided_at >= %s
                 ORDER BY decided_at DESC,created_at DESC,id DESC LIMIT 1
               ) decision ON TRUE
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
                as_of,
                list(target.canonical_name for target in TARGETS),
                as_of,
                horizon_end,
            ),
        )
        fixtures = [dict(row) for row in cursor.fetchall()]
    freshness = Counter()
    feq_blockers = Counter()
    baq_blockers = Counter()
    decision_states = Counter()
    decision_reasons = Counter()
    last5_root_causes = Counter()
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
        feq = (
            ShadowService._product_feq(fixture["feq_snapshot"] or {})
            if fixture["prediction_id"]
            else None
        )
        feq_components = {
            dimension: _mean_feq_dimension(fixture["feq_snapshot"] or {}, dimension)
            for dimension in ("history", "team_process", "advanced", "schedule")
        }
        for dimension in ("history", "team_process", "schedule"):
            value = feq_components[dimension]
            if value is None or value < 100:
                feq_blockers[dimension] += 1
        baq = assess_baq(
            evidence_state=(
                WilliamHillEvidenceState(fixture["evidence_state"])
                if fixture["market_id"]
                else WilliamHillEvidenceState.UNAVAILABLE
            ),
            freshness_state=state,
            completion_state=(
                CompletionState(fixture["completion_state"])
                if fixture["market_id"]
                else CompletionState.INCOMPLETE
            ),
            identity_valid=bool(fixture["market_id"]),
            consistency_state=(
                EvidenceQualityState(fixture["evidence_quality_state"])
                if fixture["market_id"]
                else EvidenceQualityState.INCOMPLETE
            ),
            timestamp_integrity=bool(
                not fixture["market_id"]
                or (
                    fixture["prediction_cutoff"] is not None
                    and (
                        fixture["provider_updated_at"] is None
                        or fixture["provider_updated_at"] <= fixture["prediction_cutoff"]
                    )
                    and fixture["market_observed_at"] <= fixture["prediction_cutoff"]
                    and fixture["retrieved_at"] <= fixture["prediction_cutoff"]
                    and fixture["market_created_at"] <= fixture["prediction_cutoff"]
                )
            ),
            overround_valid=fixture["overround_state"] == "NORMAL",
        )
        baq_blockers.update(item.value for item in baq.blockers)
        admissible = bool(not baq.blockers and baq.score >= 70)
        fixture["wh_admissible"] = admissible
        fixture["feq"] = feq
        fixture["feq_components"] = feq_components
        fixture["baq"] = baq.score
        fixture["baq_components"] = baq.components
        fixture["baq_blockers"] = [item.value for item in baq.blockers]
        fixture["decision_ready"] = bool(
            fixture["prediction_id"]
            and feq is not None
            and feq >= M9_MINIMUM_FEQ
            and admissible
            and fixture["compared"]
        )
        if fixture["decision_state"]:
            decision_states[str(fixture["decision_state"])] += 1
        decision_reasons.update(str(item) for item in (fixture["decision_reason_codes"] or []))
        for side in ("home", "away"):
            if int(fixture[f"{side}_history"]) >= 5:
                continue
            cause = (
                "IDENTITY_MAPPING_MISSING"
                if not fixture[f"{side}_identity_mapped"]
                else "CANONICAL_HISTORY_DEPTH_LT5"
            )
            last5_root_causes[cause] += 1
            fixture[f"{side}_last5_gap_reason"] = cause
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
    useful_history = sum(
        bool(item["prediction_id"])
        and int(item["home_history"]) >= 5
        and int(item["away_history"]) >= 5
        for item in fixtures
    )
    forecast_wh = sum(
        bool(item["prediction_id"]) and bool(item["wh_admissible"]) for item in fixtures
    )
    forecast_wh_comparison = sum(
        bool(item["prediction_id"]) and bool(item["wh_admissible"]) and bool(item["compared"])
        for item in fixtures
    )
    decision_ready = sum(bool(item["decision_ready"]) for item in fixtures)
    unresolved = Counter(item.reason for item in expected_items if item.fixture_id is None)
    forecast_diagnostics = _forecast_gap_diagnostics(
        connection, as_of=as_of, horizon_end=horizon_end
    )
    forecast_reason_by_fixture = {
        item["fixture_id"]: item["reason"]
        for item in forecast_diagnostics["details"]  # type: ignore[index]
    }
    forecast_unavailable = Counter()
    for item in fixtures:
        if item["prediction_id"] is None:
            reason = forecast_reason_by_fixture.get(str(item["id"]), "FORECAST_NOT_MATERIALIZED")
            item["forecast_unavailable_reason"] = reason
            forecast_unavailable[reason] += 1
    wh_diagnostics = _wh_root_cause_plan(connection, as_of=as_of, horizon_end=horizon_end)
    wh_reason_by_fixture = {
        item["fixture_id"]: item["reason"]
        for item in wh_diagnostics["details"]  # type: ignore[index]
    }
    for item in fixtures:
        item["wh_reason"] = wh_reason_by_fixture.get(str(item["id"]), "UNCLASSIFIED")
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
        "registry_version": current_registry_version(connection),
        "canonical_universe": registry_report(),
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
            "diagnostics": forecast_diagnostics,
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
            "diagnostics": wh_diagnostics,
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
        "decision_states": dict(sorted(decision_states.items())),
        "decision_reason_distribution": dict(sorted(decision_reasons.items())),
        "decision_ready_coverage": {
            "numerator": decision_ready,
            "denominator": persisted,
            "percent": _percentage(decision_ready, persisted),
            "definition": "FORECAST_AND_FEQ_GTE_70_AND_ADMISSIBLE_BAQ_AND_COMPARISON",
        },
        "decision_package_funnel": {
            "A_fixture": persisted,
            "B_fixture_forecast": forecast,
            "C_forecast_useful_history": useful_history,
            "D_forecast_admissible_wh": forecast_wh,
            "E_forecast_wh_comparison": forecast_wh_comparison,
            "F_currently_achievable_full_package": decision_ready,
            "xi_optional_under_current_policy": True,
        },
        "feq_component_blockers": dict(sorted(feq_blockers.items())),
        "baq_component_blockers": dict(sorted(baq_blockers.items())),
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
            "last5_root_causes": dict(sorted(last5_root_causes.items())),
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
    history_requests = sum(
        int(item["records"])
        for item in operations
        if item["provider"] == "highlightly" and item["operation"] == "statistics"
    )
    history_units = sum(
        int(item["units"])
        for item in operations
        if item["provider"] == "highlightly" and item["operation"] == "statistics"
    )
    market_requests = sum(
        int(item["records"])
        for item in operations
        if item["provider"] in {"odds_api_io", "the_odds_api"}
    )
    market_units = sum(
        int(item["units"])
        for item in operations
        if item["provider"] in {"odds_api_io", "the_odds_api"}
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
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,%s)""",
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
            history_requests,
            history_units,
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
    market_plan = dict(plan.diagnostics.get("market", {}))
    provider_routes = dict(market_plan.get("provider_routes", {}))
    odds_api_io_ids = [UUID(value) for value in provider_routes.get("odds_api_io", [])]
    the_odds_api_ids = [UUID(value) for value in provider_routes.get("the_odds_api", [])]
    if odds_api_io_ids and not environment.get("ODDS_API_IO_KEY", "").strip():
        raise RuntimeError("ODDS_API_IO_KEY is not configured")
    if the_odds_api_ids and not environment.get("THE_ODDS_API_KEY", "").strip():
        raise RuntimeError("THE_ODDS_API_KEY is not configured")
    executor = BootstrapExecutor(connection, environment)
    items, fixture_result, warnings = _refresh_fixture_horizon(connection, executor, plan)
    history_result = _refresh_team_process_evidence(connection, executor, plan)
    market_snapshots = executor._markets(
        odds_api_io_ids, plan.horizon_start, PRODUCT_HORIZON_DAYS
    ) + executor._the_odds_api_markets(the_odds_api_ids)
    synchronization_cutoff = datetime.now(UTC)
    history_fixture_ids = (
        [
            UUID(str(item["fixture_id"]))
            for item in plan.diagnostics.get("history", {}).get("target_fixtures", [])  # type: ignore[union-attr]
            if isinstance(item, dict) and item.get("fixture_id")
        ]
        if int(history_result.get("observations_added", 0))
        else []
    )
    synchronization = _prediction_synchronization_plan(
        connection,
        as_of=synchronization_cutoff,
        horizon_end=plan.horizon_end,
        football_evidence_fixture_ids=history_fixture_ids,
    )
    forecast_result = _materialize_forecasts(
        connection,
        as_of=synchronization_cutoff,
        horizon_end=plan.horizon_end,
        fixture_ids=[UUID(value) for value in synchronization["fixture_ids"]],  # type: ignore[index]
    )
    product_evidence = ShadowService(connection).materialize_product_evidence(
        as_of=synchronization_cutoff, horizon_days=PRODUCT_HORIZON_DAYS
    )
    prospective = _capture_due_prospective(
        connection, as_of=synchronization_cutoff, trigger_source=trigger_source
    )
    coverage = _coverage_metrics(
        connection,
        as_of=synchronization_cutoff,
        horizon_end=plan.horizon_end,
        items=items,
    )
    coverage["market_provider_routing"] = market_plan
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
        "targeted_history": history_result,
        "forecast_materialization": forecast_result,
        "prediction_synchronization": synchronization,
        "synchronization_cutoff": synchronization_cutoff.isoformat(),
        "market_snapshots_persisted": market_snapshots,
        "product_evidence": product_evidence,
        "prospective": prospective,
        "coverage": coverage,
        "provider_usage": provider_usage,
        "warnings": warnings,
        "history_requests": history_result["executed_records"],
        "history_units": history_result["units"],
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
            values = {**load_local_environment(production), **values}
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
