"""M11 objective, timestamp-safe match context engine.

The reduced V1 stores objective state and applies only one mechanically owned
model effect: confirmed neutral venue removes the generic home advantage once.
No provider transport, market data, AI, or narrative motivation enters here.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid5

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .features import (
    FeatureObservation,
    FeatureSnapshot,
    FeatureState,
    PredictionStage,
    validate_feature_allowlist,
)
from .goal_model import (
    GoalModelConfiguration,
    GoalModelInput,
    GoalModelVariant,
    ModelInference,
    infer_goal_model,
)

CONTEXT_SCHEMA_VERSION = "context-snapshot-v1.0.0"
CONTEXT_POLICY_VERSION = "context-policy-v1.0.0-reduced"
CONTEXT_EVIDENCE_SCHEMA_VERSION = "context-evidence-v1.0.0"
CONTEXT_ADJUSTMENT_POLICY_VERSION = "context-adjustment-v1.0.0-reduced"
MANAGER_REGIME_SCHEMA_VERSION = "manager-regime-v1.0.0"
WEATHER_SCHEMA_VERSION = "weather-v1.0.0-interface"
M11_FEATURE_SCHEMA_VERSION = "features-v1.2.0-m11"
CONTEXT_NAMESPACE = UUID("9e932219-f2fd-51ca-a57d-73566d45b5c4")
M11_ABLATION_MINIMUM_SAMPLES = 200


class ContextError(ValueError):
    pass


class CompetitionState(StrEnum):
    REGULAR_LEAGUE = "REGULAR_LEAGUE"
    CUP = "CUP"
    KNOCKOUT = "KNOCKOUT"
    FIRST_LEG = "FIRST_LEG"
    SECOND_LEG = "SECOND_LEG"
    QUALIFICATION = "QUALIFICATION"
    FINAL = "FINAL"
    PLAYOFF = "PLAYOFF"
    UNKNOWN = "UNKNOWN"


class AggregateState(StrEnum):
    NOT_APPLICABLE = "NOT_APPLICABLE"
    FIRST_LEG = "FIRST_LEG"
    AVAILABLE = "AVAILABLE"
    INCOMPLETE = "INCOMPLETE"
    UNKNOWN = "UNKNOWN"


class QualificationState(StrEnum):
    HOME_LEADS = "HOME_LEADS"
    AWAY_LEADS = "AWAY_LEADS"
    TIED = "TIED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNKNOWN = "UNKNOWN"


class NeutralVenueState(StrEnum):
    TRUE = "TRUE"
    FALSE = "FALSE"
    UNKNOWN = "UNKNOWN"


class RestContextState(StrEnum):
    REST_ADVANTAGE_HOME = "REST_ADVANTAGE_HOME"
    BALANCED = "BALANCED"
    REST_ADVANTAGE_AWAY = "REST_ADVANTAGE_AWAY"
    UNKNOWN = "UNKNOWN"


class PressureState(StrEnum):
    COMPRESSED = "COMPRESSED"
    DENSE = "DENSE"
    NORMAL = "NORMAL"
    INCOMPLETE = "INCOMPLETE"


class ManagerRegimeState(StrEnum):
    ESTABLISHED = "ESTABLISHED"
    RECENT_CHANGE = "RECENT_CHANGE"
    CONFLICTED = "CONFLICTED"
    UNKNOWN = "UNKNOWN"


class WeatherState(StrEnum):
    AVAILABLE = "AVAILABLE"
    STALE = "STALE"
    CONFLICTED = "CONFLICTED"
    WEATHER_BACKTEST_INELIGIBLE = "WEATHER_BACKTEST_INELIGIBLE"
    UNAVAILABLE = "UNAVAILABLE"


class ContextQualityState(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"
    BLOCKED = "BLOCKED"


class AblationState(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    TIMESTAMP_INELIGIBLE = "TIMESTAMP_INELIGIBLE"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ContextError("context timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode()).hexdigest()


def _identity(kind: str, value: object) -> tuple[UUID, str]:
    digest = _digest(value)
    return uuid5(CONTEXT_NAMESPACE, f"{kind}:{digest}"), digest


@dataclass(frozen=True)
class ContextConfiguration:
    version: str = CONTEXT_POLICY_VERSION
    recent_manager_change_days: int = 60
    compressed_fixture_gap_days: float = 3.0
    dense_fixture_gap_days: float = 5.0
    dense_fixture_count_14d: int = 3
    weather_kickoff_tolerance_hours: float = 3.0
    maximum_absolute_log_adjustment: float = 0.5


@dataclass(frozen=True)
class AggregateContext:
    state: AggregateState
    leg_number: int | None
    home_goals: int | None
    away_goals: int | None
    home_difference: int | None
    away_difference: int | None
    away_goals_rule: bool | None
    qualification_state: QualificationState


@dataclass(frozen=True)
class RestContext:
    state: RestContextState
    home_rest_days: float | None
    away_rest_days: float | None
    rest_asymmetry_days: float | None
    source: str = "M4_SCHEDULE_FEATURES"
    model_delta: float = 0.0


@dataclass(frozen=True)
class TeamPressure:
    state: PressureState
    days_since_previous_official: float | None
    days_until_next_official: float | None
    official_fixture_count_14d: int
    previous_competition_tier: int | None
    next_competition_tier: int | None
    rotation_inferred: bool = False


@dataclass(frozen=True)
class ManagerRegime:
    state: ManagerRegimeState
    manager_key: str | None
    effective_from: datetime | None
    tenure_days: float | None
    evidence_observed_at: datetime | None
    uncertainty_increased: bool
    performance_delta: float = 0.0


@dataclass(frozen=True)
class WeatherContext:
    state: WeatherState
    evidence_observed_at: datetime | None
    forecast_for: datetime | None
    temperature_c: float | None
    precipitation_mm: float | None
    wind_kph: float | None
    severe_weather_flag: bool | None
    model_delta: float = 0.0


@dataclass(frozen=True)
class ContextQuality:
    state: ContextQualityState
    competition_state: str
    aggregate_integrity: str
    neutral_venue_integrity: str
    manager_state: str
    schedule_context: str
    weather_availability: str
    critical_integrity_block: bool


@dataclass(frozen=True)
class ContextSnapshot:
    id: UUID
    fixture_id: UUID
    prediction_timestamp: datetime
    prediction_stage: PredictionStage
    competition_state: CompetitionState
    aggregate: AggregateContext
    neutral_venue_state: NeutralVenueState
    rest: RestContext
    home_pressure: TeamPressure
    away_pressure: TeamPressure
    home_manager: ManagerRegime
    away_manager: ManagerRegime
    weather: WeatherContext
    quality: ContextQuality
    missingness_metadata: dict[str, str]
    provenance: dict[str, Any]
    evidence_cutoff: datetime
    content_hash: str
    context_schema_version: str = CONTEXT_SCHEMA_VERSION
    context_policy_version: str = CONTEXT_POLICY_VERSION
    created_at: datetime | None = None

    def content(self) -> dict[str, Any]:
        return {
            "fixture_id": str(self.fixture_id),
            "prediction_timestamp": self.prediction_timestamp.isoformat(),
            "prediction_stage": self.prediction_stage.value,
            "context_schema_version": self.context_schema_version,
            "context_policy_version": self.context_policy_version,
            "competition_state": self.competition_state.value,
            "aggregate": asdict(self.aggregate),
            "neutral_venue_state": self.neutral_venue_state.value,
            "rest": asdict(self.rest),
            "home_pressure": asdict(self.home_pressure),
            "away_pressure": asdict(self.away_pressure),
            "home_manager": asdict(self.home_manager),
            "away_manager": asdict(self.away_manager),
            "weather": asdict(self.weather),
            "quality": asdict(self.quality),
            "missingness_metadata": self.missingness_metadata,
            "provenance": self.provenance,
            "evidence_cutoff": self.evidence_cutoff.isoformat(),
        }


class ContextEvidenceStore:
    """Read-only M11 evidence boundary with an explicit historical cutoff."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def fixture(self, fixture_id: UUID) -> dict[str, Any]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT fixture.id, fixture.kickoff_at, fixture.home_team_id,
                       fixture.away_team_id, fixture.stage_label, fixture.round_label,
                       competition.id AS competition_id, competition.competition_type,
                       competition.tier, competition.is_official
                FROM fixtures AS fixture
                JOIN competition_seasons AS season
                  ON season.id = fixture.competition_season_id
                JOIN competitions AS competition ON competition.id = season.competition_id
                WHERE fixture.id = %s
                """,
                (fixture_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise ContextError("unknown canonical fixture")
        return row

    def context_observation(self, fixture_id: UUID, cutoff: datetime) -> dict[str, Any] | None:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT * FROM fixture_context_observations
                WHERE fixture_id = %s AND observed_at <= %s
                ORDER BY observed_at DESC, created_at DESC, id DESC LIMIT 1
                """,
                (fixture_id, cutoff),
            )
            return cursor.fetchone()

    def prior_tie_legs(
        self, *, tie_id: str, leg_number: int, kickoff_at: datetime, cutoff: datetime
    ) -> tuple[dict[str, Any], ...]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                WITH cutoff_results AS (
                    SELECT result.* FROM fixture_results AS result
                    WHERE result.result_finality = 'FINAL' AND result.observed_at <= %s
                      AND NOT EXISTS (
                          SELECT 1 FROM fixture_results AS replacement
                          WHERE replacement.supersedes_result_id = result.id
                            AND replacement.observed_at <= %s
                      )
                ), resolved_results AS (
                    SELECT fixture_id FROM cutoff_results
                    GROUP BY fixture_id HAVING count(*) = 1
                ), latest_tie_evidence AS (
                    SELECT DISTINCT ON (evidence.fixture_id)
                           evidence.fixture_id, evidence.leg_number
                    FROM fixture_context_observations AS evidence
                    WHERE evidence.tie_id = %s AND evidence.leg_number < %s
                      AND evidence.observed_at <= %s
                    ORDER BY evidence.fixture_id, evidence.observed_at DESC,
                             evidence.created_at DESC
                )
                SELECT fixture.id, fixture.home_team_id, fixture.away_team_id,
                       result.home_score, result.away_score, result.observed_at,
                       evidence.leg_number
                FROM latest_tie_evidence AS evidence
                JOIN fixtures AS fixture ON fixture.id = evidence.fixture_id
                JOIN resolved_results AS resolved ON resolved.fixture_id = fixture.id
                JOIN cutoff_results AS result ON result.fixture_id = fixture.id
                WHERE fixture.kickoff_at < %s
                ORDER BY evidence.leg_number, fixture.kickoff_at, fixture.id
                """,
                (cutoff, cutoff, tie_id, leg_number, cutoff, kickoff_at),
            )
            return tuple(cursor.fetchall())

    def adjacent(self, team_id: UUID, target: dict[str, Any], cutoff: datetime) -> TeamPressure:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                WITH eligible AS (
                    SELECT fixture.id, fixture.kickoff_at, fixture.fixture_status,
                           competition.tier,
                           EXISTS (
                               SELECT 1 FROM fixture_results AS result
                               WHERE result.fixture_id = fixture.id
                                 AND result.result_finality = 'FINAL'
                                 AND result.observed_at <= %(cutoff)s
                                 AND NOT EXISTS (
                                     SELECT 1 FROM fixture_results AS replacement
                                     WHERE replacement.supersedes_result_id = result.id
                                       AND replacement.observed_at <= %(cutoff)s
                                 )
                           ) AS completed_visible
                    FROM fixtures AS fixture
                    JOIN competition_seasons AS season
                      ON season.id = fixture.competition_season_id
                    JOIN competitions AS competition ON competition.id = season.competition_id
                    WHERE %(team)s IN (fixture.home_team_id, fixture.away_team_id)
                      AND fixture.id <> %(fixture)s AND competition.is_official
                      AND fixture.created_at <= %(cutoff)s
                )
                SELECT
                    (SELECT kickoff_at FROM eligible
                     WHERE kickoff_at < %(kickoff)s AND completed_visible
                     ORDER BY kickoff_at DESC LIMIT 1) AS previous_at,
                    (SELECT tier FROM eligible
                     WHERE kickoff_at < %(kickoff)s AND completed_visible
                     ORDER BY kickoff_at DESC LIMIT 1) AS previous_tier,
                    (SELECT kickoff_at FROM eligible
                     WHERE kickoff_at > %(kickoff)s AND fixture_status = 'SCHEDULED'
                     ORDER BY kickoff_at ASC LIMIT 1) AS next_at,
                    (SELECT tier FROM eligible
                     WHERE kickoff_at > %(kickoff)s AND fixture_status = 'SCHEDULED'
                     ORDER BY kickoff_at ASC LIMIT 1) AS next_tier,
                    (SELECT count(*) FROM eligible
                     WHERE kickoff_at BETWEEN %(kickoff)s - interval '14 days'
                                           AND %(kickoff)s + interval '14 days') AS fixture_count
                """,
                {
                    "team": team_id,
                    "fixture": target["id"],
                    "cutoff": cutoff,
                    "kickoff": target["kickoff_at"],
                },
            )
            row = cursor.fetchone()
        previous_days = (
            (target["kickoff_at"] - row["previous_at"]).total_seconds() / 86400
            if row and row["previous_at"]
            else None
        )
        next_days = (
            (row["next_at"] - target["kickoff_at"]).total_seconds() / 86400
            if row and row["next_at"]
            else None
        )
        count = int(row["fixture_count"] if row else 0)
        return TeamPressure(
            PressureState.INCOMPLETE,
            previous_days,
            next_days,
            count,
            int(row["previous_tier"]) if row and row["previous_tier"] is not None else None,
            int(row["next_tier"]) if row and row["next_tier"] is not None else None,
        )

    def manager(self, team_id: UUID, cutoff: datetime) -> dict[str, Any] | None:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT * FROM manager_regime_observations
                WHERE team_id = %s AND observed_at <= %s AND effective_from <= %s
                  AND (effective_to IS NULL OR effective_to > %s)
                ORDER BY observed_at DESC, effective_from DESC, created_at DESC LIMIT 1
                """,
                (team_id, cutoff, cutoff, cutoff),
            )
            return cursor.fetchone()

    def weather(self, fixture_id: UUID, cutoff: datetime) -> dict[str, Any] | None:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT * FROM fixture_weather_observations
                WHERE fixture_id = %s AND observed_at <= %s
                ORDER BY observed_at DESC, created_at DESC LIMIT 1
                """,
                (fixture_id, cutoff),
            )
            return cursor.fetchone()


class ContextEngine:
    def __init__(
        self,
        connection: psycopg.Connection[Any],
        configuration: ContextConfiguration = ContextConfiguration(),
    ) -> None:
        self.connection = connection
        self.configuration = configuration
        self.evidence = ContextEvidenceStore(connection)

    def build_snapshot(
        self,
        *,
        fixture_id: UUID,
        prediction_timestamp: datetime,
        prediction_stage: PredictionStage = PredictionStage.EARLY,
        m4_snapshot: FeatureSnapshot | None = None,
    ) -> ContextSnapshot:
        cutoff = _utc(prediction_timestamp)
        fixture = self.evidence.fixture(fixture_id)
        if cutoff > fixture["kickoff_at"]:
            raise ContextError("context snapshot cannot be generated after kickoff")
        if m4_snapshot and (
            m4_snapshot.fixture_id != fixture_id
            or m4_snapshot.prediction_timestamp != cutoff
            or m4_snapshot.prediction_stage is not prediction_stage
        ):
            raise ContextError("M4 rest snapshot must share fixture, cutoff and stage")
        observation = self.evidence.context_observation(fixture_id, cutoff)
        competition = self._competition_state(fixture, observation)
        aggregate = self._aggregate(fixture, observation, cutoff)
        neutral = self._neutral(observation)
        rest = self._rest(m4_snapshot)
        home_pressure = self._pressure(
            self.evidence.adjacent(fixture["home_team_id"], fixture, cutoff)
        )
        away_pressure = self._pressure(
            self.evidence.adjacent(fixture["away_team_id"], fixture, cutoff)
        )
        home_manager = self._manager(fixture["home_team_id"], cutoff)
        away_manager = self._manager(fixture["away_team_id"], cutoff)
        weather = self._weather(fixture, cutoff)
        critical_conflict = bool(observation and observation["evidence_state"] == "CONFLICTED")
        quality = self._quality(
            competition,
            aggregate,
            neutral,
            rest,
            home_pressure,
            away_pressure,
            home_manager,
            away_manager,
            weather,
            critical_conflict,
        )
        missingness = {
            "competition_state": "UNKNOWN"
            if competition is CompetitionState.UNKNOWN
            else "AVAILABLE",
            "aggregate_state": aggregate.state.value,
            "neutral_venue": neutral.value,
            "rest_context": rest.state.value,
            "home_manager": home_manager.state.value,
            "away_manager": away_manager.state.value,
            "weather": weather.state.value,
        }
        provenance = {
            "context_evidence_id": str(observation["id"]) if observation else None,
            "m4_feature_snapshot_hash": m4_snapshot.content_hash if m4_snapshot else None,
            "sources": [
                "canonical_fixtures",
                "canonical_fixture_results",
                "fixture_context_observations",
                "manager_regime_observations",
                "fixture_weather_observations",
            ],
            "provider_calls": 0,
            "network_calls": 0,
            "ai_calls": 0,
            "monetary_cost_gbp": 0.0,
        }
        provisional = ContextSnapshot(
            UUID(int=0),
            fixture_id,
            cutoff,
            prediction_stage,
            competition,
            aggregate,
            neutral,
            rest,
            home_pressure,
            away_pressure,
            home_manager,
            away_manager,
            weather,
            quality,
            missingness,
            provenance,
            cutoff,
            "",
        )
        identity, digest = _identity("context-snapshot", provisional.content())
        return replace(provisional, id=identity, content_hash=digest)

    @staticmethod
    def _competition_state(
        fixture: dict[str, Any], observation: dict[str, Any] | None
    ) -> CompetitionState:
        if observation and observation["evidence_state"] == "CONFLICTED":
            return CompetitionState.UNKNOWN
        if observation and observation["competition_state"]:
            return CompetitionState(observation["competition_state"])
        return {
            "DOMESTIC_LEAGUE": CompetitionState.REGULAR_LEAGUE,
            "DOMESTIC_CUP": CompetitionState.CUP,
        }.get(fixture["competition_type"], CompetitionState.UNKNOWN)

    def _aggregate(
        self, fixture: dict[str, Any], observation: dict[str, Any] | None, cutoff: datetime
    ) -> AggregateContext:
        if not observation or observation["leg_number"] is None:
            return AggregateContext(
                AggregateState.NOT_APPLICABLE,
                None,
                None,
                None,
                None,
                None,
                None,
                QualificationState.NOT_APPLICABLE,
            )
        leg = int(observation["leg_number"])
        if leg == 1:
            return AggregateContext(
                AggregateState.FIRST_LEG,
                1,
                None,
                None,
                None,
                None,
                observation["away_goals_rule"],
                QualificationState.NOT_APPLICABLE,
            )
        prior = self.evidence.prior_tie_legs(
            tie_id=observation["tie_id"],
            leg_number=leg,
            kickoff_at=fixture["kickoff_at"],
            cutoff=cutoff,
        )
        if not prior:
            return AggregateContext(
                AggregateState.INCOMPLETE,
                leg,
                None,
                None,
                None,
                None,
                observation["away_goals_rule"],
                QualificationState.UNKNOWN,
            )
        home_goals = away_goals = 0
        for row in prior:
            if fixture["home_team_id"] == row["home_team_id"]:
                home_goals += row["home_score"]
            elif fixture["home_team_id"] == row["away_team_id"]:
                home_goals += row["away_score"]
            else:
                raise ContextError("tie evidence does not contain current home team")
            if fixture["away_team_id"] == row["home_team_id"]:
                away_goals += row["home_score"]
            elif fixture["away_team_id"] == row["away_team_id"]:
                away_goals += row["away_score"]
            else:
                raise ContextError("tie evidence does not contain current away team")
        difference = home_goals - away_goals
        qualification = (
            QualificationState.HOME_LEADS
            if difference > 0
            else QualificationState.AWAY_LEADS
            if difference < 0
            else QualificationState.TIED
        )
        return AggregateContext(
            AggregateState.AVAILABLE,
            leg,
            home_goals,
            away_goals,
            difference,
            -difference,
            observation["away_goals_rule"],
            qualification,
        )

    @staticmethod
    def _neutral(observation: dict[str, Any] | None) -> NeutralVenueState:
        if not observation or observation["evidence_state"] == "CONFLICTED":
            return NeutralVenueState.UNKNOWN
        return NeutralVenueState(observation["neutral_venue_state"])

    @staticmethod
    def _rest(snapshot: FeatureSnapshot | None) -> RestContext:
        if snapshot is None:
            return RestContext(RestContextState.UNKNOWN, None, None, None)
        home = snapshot.features.get("home", {}).get("schedule.rest_days")
        away = snapshot.features.get("away", {}).get("schedule.rest_days")
        usable = (FeatureState.OBSERVED, FeatureState.DERIVED)
        home_value = (
            float(home.value) if home and home.state in usable and home.value is not None else None
        )
        away_value = (
            float(away.value) if away and away.state in usable and away.value is not None else None
        )
        if home_value is None or away_value is None:
            return RestContext(RestContextState.UNKNOWN, home_value, away_value, None)
        asymmetry = home_value - away_value
        state = (
            RestContextState.REST_ADVANTAGE_HOME
            if asymmetry > 0
            else RestContextState.REST_ADVANTAGE_AWAY
            if asymmetry < 0
            else RestContextState.BALANCED
        )
        return RestContext(state, home_value, away_value, asymmetry)

    def _pressure(self, raw: TeamPressure) -> TeamPressure:
        gaps = [
            value
            for value in (
                raw.days_since_previous_official,
                raw.days_until_next_official,
            )
            if value is not None
        ]
        if not gaps:
            state = PressureState.INCOMPLETE
        elif min(gaps) <= self.configuration.compressed_fixture_gap_days:
            state = PressureState.COMPRESSED
        elif (
            min(gaps) <= self.configuration.dense_fixture_gap_days
            or raw.official_fixture_count_14d >= self.configuration.dense_fixture_count_14d
        ):
            state = PressureState.DENSE
        else:
            state = PressureState.NORMAL
        return replace(raw, state=state)

    def _manager(self, team_id: UUID, cutoff: datetime) -> ManagerRegime:
        row = self.evidence.manager(team_id, cutoff)
        if not row:
            return ManagerRegime(ManagerRegimeState.UNKNOWN, None, None, None, None, True)
        if row["evidence_state"] == "CONFLICTED":
            return ManagerRegime(
                ManagerRegimeState.CONFLICTED,
                None,
                None,
                None,
                row["observed_at"],
                True,
            )
        tenure = (cutoff - row["effective_from"]).total_seconds() / 86400
        recent = tenure <= self.configuration.recent_manager_change_days
        return ManagerRegime(
            ManagerRegimeState.RECENT_CHANGE if recent else ManagerRegimeState.ESTABLISHED,
            row["manager_key"],
            row["effective_from"],
            tenure,
            row["observed_at"],
            recent,
        )

    def _weather(self, fixture: dict[str, Any], cutoff: datetime) -> WeatherContext:
        row = self.evidence.weather(fixture["id"], cutoff)
        if not row:
            return WeatherContext(
                WeatherState.WEATHER_BACKTEST_INELIGIBLE,
                None,
                None,
                None,
                None,
                None,
                None,
            )
        if row["evidence_state"] == "CONFLICTED":
            state = WeatherState.CONFLICTED
        elif row["evidence_state"] == "STALE":
            state = WeatherState.STALE
        elif abs((row["forecast_for"] - fixture["kickoff_at"]).total_seconds()) > (
            self.configuration.weather_kickoff_tolerance_hours * 3600
        ):
            state = WeatherState.UNAVAILABLE
        else:
            state = WeatherState.AVAILABLE
        return WeatherContext(
            state,
            row["observed_at"],
            row["forecast_for"],
            float(row["temperature_c"]) if row["temperature_c"] is not None else None,
            float(row["precipitation_mm"]) if row["precipitation_mm"] is not None else None,
            float(row["wind_kph"]) if row["wind_kph"] is not None else None,
            row["severe_weather_flag"],
        )

    @staticmethod
    def _quality(
        competition: CompetitionState,
        aggregate: AggregateContext,
        neutral: NeutralVenueState,
        rest: RestContext,
        home_pressure: TeamPressure,
        away_pressure: TeamPressure,
        home_manager: ManagerRegime,
        away_manager: ManagerRegime,
        weather: WeatherContext,
        critical_conflict: bool,
    ) -> ContextQuality:
        if critical_conflict or ManagerRegimeState.CONFLICTED in {
            home_manager.state,
            away_manager.state,
        }:
            overall = ContextQualityState.BLOCKED
        elif competition is CompetitionState.UNKNOWN and neutral is NeutralVenueState.UNKNOWN:
            overall = ContextQualityState.UNAVAILABLE
        elif any(
            (
                competition is CompetitionState.UNKNOWN,
                aggregate.state in {AggregateState.INCOMPLETE, AggregateState.UNKNOWN},
                neutral is NeutralVenueState.UNKNOWN,
                rest.state is RestContextState.UNKNOWN,
                home_pressure.state is PressureState.INCOMPLETE,
                away_pressure.state is PressureState.INCOMPLETE,
            )
        ):
            overall = ContextQualityState.PARTIAL
        else:
            overall = ContextQualityState.COMPLETE
        return ContextQuality(
            overall,
            "UNKNOWN" if competition is CompetitionState.UNKNOWN else "COMPLETE",
            aggregate.state.value,
            neutral.value,
            f"HOME_{home_manager.state.value}/AWAY_{away_manager.state.value}",
            f"HOME_{home_pressure.state.value}/AWAY_{away_pressure.state.value}",
            weather.state.value,
            critical_conflict,
        )

    def persist(self, snapshot: ContextSnapshot) -> ContextSnapshot:
        self.connection.execute(
            """
            INSERT INTO fixture_context_snapshots (
                id, fixture_id, prediction_timestamp, prediction_stage,
                context_schema_version, context_policy_version, competition_state,
                leg_number, aggregate_state, aggregate_home_goals, aggregate_away_goals,
                aggregate_home_difference, aggregate_away_difference, away_goals_rule,
                qualification_state, neutral_venue_state, rest_context,
                adjacent_fixture_pressure, home_manager_regime, away_manager_regime,
                weather_state, context_quality, missingness_metadata, provenance,
                evidence_cutoff, content_hash
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                snapshot.id,
                snapshot.fixture_id,
                snapshot.prediction_timestamp,
                snapshot.prediction_stage.value,
                snapshot.context_schema_version,
                snapshot.context_policy_version,
                snapshot.competition_state.value,
                snapshot.aggregate.leg_number,
                snapshot.aggregate.state.value,
                snapshot.aggregate.home_goals,
                snapshot.aggregate.away_goals,
                snapshot.aggregate.home_difference,
                snapshot.aggregate.away_difference,
                snapshot.aggregate.away_goals_rule,
                snapshot.aggregate.qualification_state.value,
                snapshot.neutral_venue_state.value,
                Jsonb(asdict(snapshot.rest)),
                Jsonb(
                    {
                        "home": asdict(snapshot.home_pressure),
                        "away": asdict(snapshot.away_pressure),
                    }
                ),
                Jsonb(asdict(snapshot.home_manager)),
                Jsonb(asdict(snapshot.away_manager)),
                Jsonb(asdict(snapshot.weather)),
                Jsonb(asdict(snapshot.quality)),
                Jsonb(snapshot.missingness_metadata),
                Jsonb(snapshot.provenance),
                snapshot.evidence_cutoff,
                snapshot.content_hash,
            ),
        )
        return snapshot


@dataclass(frozen=True)
class ContextAdjustedGoalModelInput:
    baseline_input: GoalModelInput
    adjusted_input: GoalModelInput
    context_snapshot_id: UUID
    neutral_venue_adjustment: float
    aggregate_home_adjustment: float
    aggregate_away_adjustment: float
    schedule_home_adjustment: float
    schedule_away_adjustment: float
    manager_home_adjustment: float
    manager_away_adjustment: float
    weather_home_adjustment: float
    weather_away_adjustment: float
    home_log_intensity_adjustment: float
    away_log_intensity_adjustment: float
    policy_version: str


def apply_context_adjustment(
    baseline: GoalModelInput,
    *,
    context: ContextSnapshot,
    configuration: ContextConfiguration = ContextConfiguration(),
) -> ContextAdjustedGoalModelInput:
    """Apply only M11-owned, validated deltas to an M5 or M10-adjusted input."""
    if context.quality.critical_integrity_block:
        raise ContextError("critical context integrity conflict blocks model adjustment")
    if not math.isfinite(configuration.maximum_absolute_log_adjustment) or (
        configuration.maximum_absolute_log_adjustment <= 0
    ):
        raise ContextError("context adjustment cap must be finite and positive")
    neutral_delta = (
        -baseline.home_advantage_log
        if context.neutral_venue_state is NeutralVenueState.TRUE
        else 0.0
    )
    if abs(neutral_delta) > configuration.maximum_absolute_log_adjustment:
        raise ContextError("neutral-venue adjustment exceeds the versioned guardrail")
    adjusted = replace(
        baseline,
        home_advantage_log=baseline.home_advantage_log + neutral_delta,
    )
    # Aggregate, schedule, manager and weather coefficients are intentionally
    # zero until leakage-safe M6 evidence promotes a versioned residual effect.
    return ContextAdjustedGoalModelInput(
        baseline,
        adjusted,
        context.id,
        neutral_delta,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        neutral_delta,
        0.0,
        CONTEXT_ADJUSTMENT_POLICY_VERSION,
    )


def infer_with_context_adjustment(
    adjusted: ContextAdjustedGoalModelInput,
    *,
    variant: GoalModelVariant = GoalModelVariant.DIXON_COLES,
    configuration: GoalModelConfiguration = GoalModelConfiguration(),
) -> ModelInference:
    return infer_goal_model(adjusted.adjusted_input, variant=variant, configuration=configuration)


def build_m11_feature_snapshot(
    baseline: FeatureSnapshot, *, context: ContextSnapshot
) -> FeatureSnapshot:
    if baseline.fixture_id != context.fixture_id:
        raise ContextError("context and feature snapshot fixture mismatch")
    if (
        baseline.prediction_timestamp != context.prediction_timestamp
        or baseline.prediction_stage is not context.prediction_stage
    ):
        raise ContextError("context and feature snapshot lifecycle mismatch")
    features = {scope: dict(values) for scope, values in baseline.features.items()}
    fixture_features = features.setdefault("fixture", {})
    neutral_value: bool | None = {
        NeutralVenueState.TRUE: True,
        NeutralVenueState.FALSE: False,
        NeutralVenueState.UNKNOWN: None,
    }[context.neutral_venue_state]
    fixture_features["fixture.neutral_venue"] = FeatureObservation(
        neutral_value,
        FeatureState.OBSERVED if neutral_value is not None else FeatureState.MISSING_PROVIDER_GAP,
        "binary",
        "M11_CONTEXT",
        methodology_version=context.context_policy_version,
    )
    for scope, aggregate_diff, pressure, manager in (
        ("home", context.aggregate.home_difference, context.home_pressure, context.home_manager),
        ("away", context.aggregate.away_difference, context.away_pressure, context.away_manager),
    ):
        values = features.setdefault(scope, {})
        context_values: tuple[tuple[str, float | str | None, str], ...] = (
            ("context.competition_state", context.competition_state.value, "category"),
            ("context.aggregate_goal_diff", aggregate_diff, "goals"),
            (
                "context.second_leg",
                1.0
                if context.aggregate.leg_number == 2
                else 0.0
                if context.aggregate.leg_number == 1
                else None,
                "binary",
            ),
            ("context.rest_state", context.rest.state.value, "category"),
            ("context.adjacent_fixture_pressure", pressure.state.value, "category"),
            ("manager_regime.state", manager.state.value, "category"),
            ("manager_regime.tenure_days", manager.tenure_days, "days"),
            ("weather.state", context.weather.state.value, "category"),
            ("weather.temperature_c", context.weather.temperature_c, "celsius"),
            ("weather.precip_mm_or_rate", context.weather.precipitation_mm, "mm"),
            ("weather.wind_kph", context.weather.wind_kph, "kph"),
            (
                "weather.severe_flag",
                1.0
                if context.weather.severe_weather_flag is True
                else 0.0
                if context.weather.severe_weather_flag is False
                else None,
                "binary",
            ),
        )
        for key, value, unit in context_values:
            values[key] = FeatureObservation(
                value,
                FeatureState.DERIVED if value is not None else FeatureState.MISSING_PROVIDER_GAP,
                unit,
                "M11_CONTEXT",
                methodology_version=context.context_policy_version,
            )
    validate_feature_allowlist(features)
    content = baseline.content() | {
        "feature_schema_version": M11_FEATURE_SCHEMA_VERSION,
        "features": {
            scope: {key: observation.serializable() for key, observation in values.items()}
            for scope, values in features.items()
        },
    }
    return replace(
        baseline,
        feature_schema_version=M11_FEATURE_SCHEMA_VERSION,
        features=features,
        content_hash=_digest(content),
        provenance_summary=baseline.provenance_summary
        | {"m11_context_snapshot_id": str(context.id)},
    )


def assess_m11_ablation(
    *, total_samples: int, timestamp_safe_context_samples: int, required_samples: int = 200
) -> dict[str, Any]:
    if min(total_samples, timestamp_safe_context_samples, required_samples) < 0:
        raise ContextError("M11 ablation sample counts cannot be negative")
    if timestamp_safe_context_samples > total_samples:
        raise ContextError("timestamp-safe M11 samples cannot exceed total samples")
    eligible = timestamp_safe_context_samples >= required_samples
    return {
        "status": (
            "ELIGIBLE_FOR_M11_ABLATION" if eligible else "INSUFFICIENT_EVIDENCE_FOR_M11_ABLATION"
        ),
        "comparison": ("baseline", "baseline_plus_m10", "baseline_plus_m10_plus_m11"),
        "total_samples": total_samples,
        "timestamp_safe_context_samples": timestamp_safe_context_samples,
        "required_samples": required_samples,
        "metrics": None,
        "uplift_claimed": False,
    }


class ContextService:
    """Append-only observation and prediction-link persistence operations."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def persist_fixture_observation(
        self,
        *,
        fixture_id: UUID,
        observed_at: datetime,
        evidence_state: str,
        source_tier: str,
        source_provider: str,
        competition_state: CompetitionState | None = None,
        tie_id: str | None = None,
        leg_number: int | None = None,
        away_goals_rule: bool | None = None,
        neutral_venue_state: NeutralVenueState = NeutralVenueState.UNKNOWN,
        source_record_id: str | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> UUID:
        content = {
            "fixture_id": str(fixture_id),
            "observed_at": _utc(observed_at).isoformat(),
            "evidence_state": evidence_state,
            "source_tier": source_tier,
            "source_provider": source_provider,
            "source_record_id": source_record_id,
            "competition_state": competition_state.value if competition_state else None,
            "tie_id": tie_id,
            "leg_number": leg_number,
            "away_goals_rule": away_goals_rule,
            "neutral_venue_state": neutral_venue_state.value,
            "schema": CONTEXT_EVIDENCE_SCHEMA_VERSION,
            "provenance": provenance or {},
        }
        identity, digest = _identity("fixture-context-observation", content)
        self.connection.execute(
            """
            INSERT INTO fixture_context_observations (
                id, fixture_id, observed_at, evidence_state, source_tier,
                source_provider, source_record_id, competition_state, tie_id,
                leg_number, away_goals_rule, neutral_venue_state,
                context_evidence_schema_version, provenance, content_hash
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                identity,
                fixture_id,
                _utc(observed_at),
                evidence_state,
                source_tier,
                source_provider,
                source_record_id,
                competition_state.value if competition_state else None,
                tie_id,
                leg_number,
                away_goals_rule,
                neutral_venue_state.value,
                CONTEXT_EVIDENCE_SCHEMA_VERSION,
                Jsonb(provenance or {}),
                digest,
            ),
        )
        return identity

    def persist_manager_regime(
        self,
        *,
        team_id: UUID,
        manager_key: str,
        effective_from: datetime,
        observed_at: datetime,
        evidence_state: str,
        source_tier: str,
        source_provider: str,
        effective_to: datetime | None = None,
        source_record_id: str | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> UUID:
        content = {
            "team_id": str(team_id),
            "manager_key": manager_key,
            "effective_from": _utc(effective_from).isoformat(),
            "effective_to": _utc(effective_to).isoformat() if effective_to else None,
            "observed_at": _utc(observed_at).isoformat(),
            "evidence_state": evidence_state,
            "source_tier": source_tier,
            "source_provider": source_provider,
            "source_record_id": source_record_id,
            "schema": MANAGER_REGIME_SCHEMA_VERSION,
            "provenance": provenance or {},
        }
        identity, digest = _identity("manager-regime", content)
        self.connection.execute(
            """
            INSERT INTO manager_regime_observations (
                id, team_id, manager_key, effective_from, effective_to, observed_at,
                evidence_state, source_tier, source_provider, source_record_id,
                manager_regime_schema_version, provenance, content_hash
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                identity,
                team_id,
                manager_key,
                _utc(effective_from),
                _utc(effective_to) if effective_to else None,
                _utc(observed_at),
                evidence_state,
                source_tier,
                source_provider,
                source_record_id,
                MANAGER_REGIME_SCHEMA_VERSION,
                Jsonb(provenance or {}),
                digest,
            ),
        )
        return identity

    def persist_weather(
        self,
        *,
        fixture_id: UUID,
        observed_at: datetime,
        forecast_for: datetime,
        evidence_state: str,
        source_tier: str,
        source_provider: str,
        temperature_c: float | None = None,
        precipitation_mm: float | None = None,
        wind_kph: float | None = None,
        severe_weather_flag: bool | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> UUID:
        content = {
            "fixture_id": str(fixture_id),
            "observed_at": _utc(observed_at).isoformat(),
            "forecast_for": _utc(forecast_for).isoformat(),
            "temperature_c": temperature_c,
            "precipitation_mm": precipitation_mm,
            "wind_kph": wind_kph,
            "severe_weather_flag": severe_weather_flag,
            "evidence_state": evidence_state,
            "source_tier": source_tier,
            "source_provider": source_provider,
            "schema": WEATHER_SCHEMA_VERSION,
            "provenance": provenance or {},
        }
        identity, digest = _identity("weather", content)
        self.connection.execute(
            """
            INSERT INTO fixture_weather_observations (
                id, fixture_id, observed_at, forecast_for, temperature_c,
                precipitation_mm, wind_kph, severe_weather_flag, evidence_state,
                source_tier, source_provider, weather_schema_version, provenance,
                content_hash
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                identity,
                fixture_id,
                _utc(observed_at),
                _utc(forecast_for),
                temperature_c,
                precipitation_mm,
                wind_kph,
                severe_weather_flag,
                evidence_state,
                source_tier,
                source_provider,
                WEATHER_SCHEMA_VERSION,
                Jsonb(provenance or {}),
                digest,
            ),
        )
        return identity

    def persist_prediction_link(
        self,
        *,
        prediction_snapshot_id: UUID,
        baseline_prediction_snapshot_id: UUID | None,
        context_snapshot_id: UUID,
        baseline_lambdas: dict[str, float],
        adjusted_lambdas: dict[str, float],
        log_intensity_adjustments: dict[str, float],
        ablation_state: AblationState,
    ) -> UUID:
        content = {
            "prediction_snapshot_id": str(prediction_snapshot_id),
            "baseline_prediction_snapshot_id": str(baseline_prediction_snapshot_id)
            if baseline_prediction_snapshot_id
            else None,
            "context_snapshot_id": str(context_snapshot_id),
            "baseline_lambdas": baseline_lambdas,
            "adjusted_lambdas": adjusted_lambdas,
            "log_intensity_adjustments": log_intensity_adjustments,
            "ablation_state": ablation_state.value,
            "policy": CONTEXT_ADJUSTMENT_POLICY_VERSION,
        }
        identity, digest = _identity("prediction-context", content)
        self.connection.execute(
            """
            INSERT INTO prediction_context_adjustments (
                id, prediction_snapshot_id, baseline_prediction_snapshot_id,
                context_snapshot_id, context_adjustment_policy_version,
                baseline_lambdas, adjusted_lambdas, log_intensity_adjustments,
                ablation_eligibility, content_hash
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                identity,
                prediction_snapshot_id,
                baseline_prediction_snapshot_id,
                context_snapshot_id,
                CONTEXT_ADJUSTMENT_POLICY_VERSION,
                Jsonb(baseline_lambdas),
                Jsonb(adjusted_lambdas),
                Jsonb(log_intensity_adjustments),
                ablation_state.value,
                digest,
            ),
        )
        return identity
