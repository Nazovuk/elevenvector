"""M4 local-only, cutoff-safe canonical feature snapshots.

This module deliberately has no dependency on acquisition/adapters.  It reads
only canonical PostgreSQL evidence and returns feature observations with
explicit missingness; it does not perform score-model inference.
"""
# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

FEATURE_SCHEMA_VERSION = "features-v1.1.0"
DATA_CONTRACT_VERSION = "data-v1.1.0-historical-availability"
FEATURE_CONFIGURATION_VERSION = "feature-config-v1.1.0"
HISTORICAL_AVAILABILITY_POLICY_VERSION = "historical-availability-v1.0.0"


class PredictionStage(StrEnum):
    EARLY = "EARLY"
    PRE_XI = "PRE_XI"
    CONFIRMED_XI = "CONFIRMED_XI"
    FINAL_PRE_KICKOFF = "FINAL_PRE_KICKOFF"


class FeatureState(StrEnum):
    OBSERVED = "OBSERVED"
    DERIVED = "DERIVED"
    MISSING_PROVIDER_GAP = "MISSING_PROVIDER_GAP"
    MISSING_NOT_YET_AVAILABLE = "MISSING_NOT_YET_AVAILABLE"
    INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    CONFLICTED = "CONFLICTED"
    UNRESOLVED_IDENTITY = "UNRESOLVED_IDENTITY"


class DataClass(StrEnum):
    MODEL_RICH = "MODEL_RICH"
    MODEL_BROAD = "MODEL_BROAD"
    MODEL_BASIC = "MODEL_BASIC"
    MODEL_DEGRADED = "MODEL_DEGRADED"


FEATURE_ALLOWLIST = frozenset(
    {
        "fixture.home_indicator",
        "fixture.neutral_venue",
        "fixture.days_to_kickoff_from_prediction",
        "fixture.competition_type",
        "fixture.stage",
        "team.elo_state",
        "team.elo_uncertainty",
        "team.attack_state",
        "team.defence_state",
        "team.attack_uncertainty",
        "team.defence_uncertainty",
        "competition.goal_rate_home",
        "competition.goal_rate_away",
        "competition.home_advantage_log",
        "competition.draw_base_rate",
        "competition.strength_translation",
        "form.result_residual_short",
        "form.result_residual_medium",
        "form.goal_residual_for_short",
        "form.goal_residual_against_short",
        "form.xg_residual_for_short",
        "form.xg_residual_against_short",
        "form.chance_proxy_for_short",
        "form.chance_proxy_against_short",
        "form.effective_sample_size",
        "split.home_attack_delta",
        "split.home_defence_delta",
        "split.away_attack_delta",
        "split.away_defence_delta",
        "process.shots_for",
        "process.shots_against",
        "process.shots_on_target_for",
        "process.shots_on_target_against",
        "process.big_chances_for",
        "process.big_chances_against",
        "process.possession_share",
        "process.key_passes_for",
        "process.key_passes_against",
        "process.final_third_entries_for",
        "process.final_third_entries_against",
        "process.pass_completion",
        "process.tackles_successful",
        "process.interceptions",
        "advanced.xg_for",
        "advanced.xg_against",
        "advanced.xa_for",
        "advanced.xa_against",
        "advanced.finishing_residual",
        "advanced.gk_prevention",
        "schedule.rest_days",
        "schedule.next_match_days",
        "schedule.rest_asymmetry",
        "schedule.fixture_count_14d",
        "xi.delta_attack",
        "xi.delta_defence",
        "xi.delta_gk",
        "xi.expected_starter_changes",
        "xi.continuity",
        "xi.expected_minutes_retained",
        "xi.lineup_entropy",
        "context.competition_state",
        "context.aggregate_goal_diff",
        "context.second_leg",
        "context.rest_state",
        "context.adjacent_fixture_pressure",
        "manager_regime.state",
        "manager_regime.tenure_days",
        "weather.state",
        "weather.temperature_c",
        "weather.precip_mm_or_rate",
        "weather.wind_kph",
        "weather.severe_flag",
    }
)


@dataclass(frozen=True)
class FeatureConfiguration:
    """Frozen M4 defaults; M6 owns hyperparameter search and promotion."""

    version: str = FEATURE_CONFIGURATION_VERSION
    result_short_half_life_days: float = 60.0
    result_medium_half_life_days: float = 180.0
    process_half_life_days: float = 90.0
    state_prior_matches: float = 5.0
    split_prior_matches: float = 8.0
    minimum_effective_sample_size: float = 2.0
    rich_minimum_matches: int = 3
    broad_minimum_matches: int = 3
    elo_initial_rating: float = 1500.0
    elo_k_factor: float = 20.0
    elo_home_advantage_points: float = 65.0
    baseline_goals_per_team_match: float = 1.35


@dataclass(frozen=True)
class FeatureObservation:
    value: float | str | None
    state: FeatureState
    unit: str
    owner: str
    sample_count: int = 0
    effective_sample_size: float | None = None
    methodology_version: str | None = None

    def serializable(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "value": self.value,
            "state": self.state.value,
            "unit": self.unit,
            "owner": self.owner,
            "sample_count": self.sample_count,
        }
        if self.effective_sample_size is not None:
            result["effective_sample_size"] = round(self.effective_sample_size, 12)
        if self.methodology_version is not None:
            result["methodology_version"] = self.methodology_version
        return result


@dataclass(frozen=True)
class FeatureSnapshot:
    fixture_id: UUID
    prediction_timestamp: datetime
    prediction_stage: PredictionStage
    feature_schema_version: str
    data_contract_version: str
    feature_configuration_version: str
    data_class: DataClass
    features: dict[str, dict[str, FeatureObservation]]
    missingness_metadata: dict[str, Any]
    provenance_summary: dict[str, Any]
    feq_inputs: dict[str, dict[str, Any]]
    content_hash: str
    created_at: datetime | None = None

    def content(self) -> dict[str, Any]:
        return {
            "fixture_id": str(self.fixture_id),
            "prediction_timestamp": self.prediction_timestamp.isoformat(),
            "prediction_stage": self.prediction_stage.value,
            "feature_schema_version": self.feature_schema_version,
            "data_contract_version": self.data_contract_version,
            "feature_configuration_version": self.feature_configuration_version,
            "data_class": self.data_class.value,
            "features": {
                scope: {key: observation.serializable() for key, observation in values.items()}
                for scope, values in self.features.items()
            },
            "missingness_metadata": self.missingness_metadata,
            "provenance_summary": self.provenance_summary,
            "feq_inputs": self.feq_inputs,
        }


@dataclass(frozen=True)
class FixtureEvidence:
    fixture_id: UUID
    kickoff_at: datetime
    competition_id: UUID
    competition_season_id: UUID
    competition_type: str
    stage_label: str | None
    home_team_id: UUID
    away_team_id: UUID
    home_score: int
    away_score: int
    observed_at: datetime
    model_available_at: datetime
    availability_basis: str


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("prediction timestamp must be timezone-aware")
    return value.astimezone(UTC)


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def _content_hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def recency_weight(age_days: float, half_life_days: float) -> float:
    if age_days < 0:
        raise ValueError("recency evidence cannot be from the future")
    if half_life_days <= 0:
        raise ValueError("half_life_days must be positive")
    return math.exp(-math.log(2) * age_days / half_life_days)


def effective_sample_size(weights: list[float]) -> float:
    if not weights or sum(weight * weight for weight in weights) == 0:
        return 0.0
    return sum(weights) ** 2 / sum(weight * weight for weight in weights)


def validate_feature_allowlist(features: dict[str, dict[str, FeatureObservation]]) -> None:
    invalid = sorted(
        key for scope in features.values() for key in scope if key not in FEATURE_ALLOWLIST
    )
    if invalid:
        raise ValueError(f"undeclared V1 feature key(s): {', '.join(invalid)}")


class CutoffSafeEvidenceStore:
    """The only M4 evidence reader; all historical visibility flows through it."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def fixture(self, fixture_id: UUID) -> dict[str, Any]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT fixture.id, fixture.kickoff_at, fixture.competition_season_id,
                       fixture.home_team_id, fixture.away_team_id, fixture.stage_label,
                       competition.id AS competition_id, competition.competition_type
                FROM fixtures AS fixture
                JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
                JOIN competitions AS competition ON competition.id = season.competition_id
                WHERE fixture.id = %s
                """,
                (fixture_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise ValueError("unknown canonical fixture")
        return row

    def completed_matches(self, cutoff: datetime) -> tuple[FixtureEvidence, ...]:
        """Return resolved final results known at cutoff, without same-cutoff leakage."""

        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                WITH cutoff_results AS (
                    SELECT result.*
                    FROM fixture_results AS result
                    LEFT JOIN historical_evidence_availability AS availability
                      ON availability.source_domain = 'RESULT' AND availability.source_record_id = result.id
                    WHERE result.result_finality = 'FINAL'
                      AND COALESCE(availability.model_available_at, result.observed_at) <= %s
                      AND NOT EXISTS (
                          SELECT 1 FROM fixture_results AS replacement
                          LEFT JOIN historical_evidence_availability AS replacement_availability
                            ON replacement_availability.source_domain = 'RESULT'
                           AND replacement_availability.source_record_id = replacement.id
                          WHERE replacement.supersedes_result_id = result.id
                            AND COALESCE(replacement_availability.model_available_at, replacement.observed_at) <= %s
                      )
                ), resolved_fixtures AS (
                    SELECT fixture_id
                    FROM cutoff_results
                    GROUP BY fixture_id
                    HAVING count(*) = 1
                )
                SELECT fixture.id AS fixture_id, fixture.kickoff_at, competition.id AS competition_id,
                       fixture.competition_season_id, competition.competition_type, fixture.stage_label,
                       fixture.home_team_id, fixture.away_team_id, result.home_score, result.away_score,
                       result.observed_at,
                       COALESCE(availability.model_available_at, result.observed_at) AS model_available_at,
                       COALESCE(availability.availability_basis, 'OBSERVED_AT_FALLBACK') AS availability_basis
                FROM fixtures AS fixture
                JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
                JOIN competitions AS competition ON competition.id = season.competition_id
                JOIN resolved_fixtures AS resolved ON resolved.fixture_id = fixture.id
                JOIN cutoff_results AS result ON result.fixture_id = fixture.id
                LEFT JOIN historical_evidence_availability AS availability
                  ON availability.source_domain = 'RESULT' AND availability.source_record_id = result.id
                WHERE fixture.fixture_status = 'COMPLETED' AND competition.is_official
                  AND fixture.kickoff_at < %s
                ORDER BY fixture.kickoff_at ASC, fixture.id ASC
                """,
                (cutoff, cutoff, cutoff),
            )
            rows = cursor.fetchall()
        return tuple(
            FixtureEvidence(
                fixture_id=row["fixture_id"],
                kickoff_at=row["kickoff_at"],
                competition_id=row["competition_id"],
                competition_season_id=row["competition_season_id"],
                competition_type=row["competition_type"],
                stage_label=row["stage_label"],
                home_team_id=row["home_team_id"],
                away_team_id=row["away_team_id"],
                home_score=row["home_score"],
                away_score=row["away_score"],
                observed_at=row["observed_at"],
                model_available_at=row["model_available_at"],
                availability_basis=row["availability_basis"],
            )
            for row in rows
        )

    def statistic_values(
        self, fixture_ids: tuple[UUID, ...], cutoff: datetime
    ) -> dict[tuple[UUID, UUID, str], tuple[float, str]]:
        """Resolve one compatible method per match/team/key or keep it unavailable."""

        if not fixture_ids:
            return {}
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                WITH eligible AS (
                    SELECT statistic.*,
                           COALESCE(availability.model_available_at, statistic.observed_at)
                               AS model_available_at
                    FROM team_match_statistics AS statistic
                    LEFT JOIN historical_evidence_availability AS availability
                      ON availability.source_domain = 'TEAM_STATS'
                     AND availability.source_record_id = statistic.id
                    LEFT JOIN process_statistics_observations AS publication
                      ON publication.statistic_id = statistic.id
                    WHERE (publication.statistic_id IS NULL OR availability.id IS NOT NULL)
                      AND statistic.fixture_id = ANY(%s)
                      AND COALESCE(availability.model_available_at, statistic.observed_at) <= %s
                      AND canonical_stat_key IS NOT NULL AND numeric_value IS NOT NULL
                ), latest_provider_name AS (
                    SELECT DISTINCT ON (
                               fixture_id, team_id, provider, provider_stat_name
                           ) *
                    FROM eligible
                    ORDER BY fixture_id, team_id, provider, provider_stat_name,
                             created_at DESC, model_available_at DESC, id DESC
                )
                SELECT fixture_id, team_id, canonical_stat_key, numeric_value,
                       methodology_version, observed_at, id
                FROM latest_provider_name
                ORDER BY fixture_id, team_id, canonical_stat_key,
                         model_available_at DESC, id DESC
                """,
                (list(fixture_ids), cutoff),
            )
            rows = cursor.fetchall()
        grouped: dict[tuple[UUID, UUID, str], list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            grouped[(row["fixture_id"], row["team_id"], row["canonical_stat_key"])].append(row)
        resolved: dict[tuple[UUID, UUID, str], tuple[float, str]] = {}
        for key, candidates in grouped.items():
            methods = {candidate["methodology_version"] for candidate in candidates}
            if len(methods) != 1:
                continue
            latest = candidates[0]
            resolved[key] = (float(latest["numeric_value"]), latest["methodology_version"])
        return resolved

    def fixture_coverage(self, fixture_id: UUID, cutoff: datetime) -> str | None:
        row = self.connection.execute(
            """
            SELECT coverage_class FROM fixture_coverage_observations
            WHERE fixture_id = %s AND observed_at <= %s
            ORDER BY observed_at DESC, id DESC LIMIT 1
            """,
            (fixture_id, cutoff),
        ).fetchone()
        return str(row[0]) if row else None

    def schedule(
        self, team_id: UUID, fixture_id: UUID, kickoff_at: datetime, cutoff: datetime
    ) -> datetime | None:
        row = self.connection.execute(
            """
            SELECT
                min(fixture.kickoff_at) FILTER (
                    WHERE fixture.fixture_status = 'SCHEDULED' AND fixture.kickoff_at > %s
                      AND fixture.created_at <= %s AND fixture.id <> %s
                ) AS next_kickoff
            FROM fixtures AS fixture
            JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
            JOIN competitions AS competition ON competition.id = season.competition_id
            WHERE %s IN (fixture.home_team_id, fixture.away_team_id) AND competition.is_official
            """,
            (kickoff_at, cutoff, fixture_id, team_id),
        ).fetchone()
        return row[0]


class FeatureEngine:
    def __init__(
        self,
        connection: psycopg.Connection[Any],
        configuration: FeatureConfiguration = FeatureConfiguration(),
    ) -> None:
        self.connection = connection
        self.configuration = configuration
        self.evidence = CutoffSafeEvidenceStore(connection)

    def build_snapshot(
        self,
        *,
        fixture_id: UUID,
        prediction_timestamp: datetime,
        prediction_stage: PredictionStage = PredictionStage.EARLY,
    ) -> FeatureSnapshot:
        cutoff = _aware(prediction_timestamp)
        fixture = self.evidence.fixture(fixture_id)
        if cutoff > fixture["kickoff_at"]:
            raise ValueError("feature snapshots cannot be generated after target kickoff")
        history = self.evidence.completed_matches(cutoff)
        stats = self.evidence.statistic_values(tuple(match.fixture_id for match in history), cutoff)
        replay = self._replay(history, stats, cutoff)
        environment = self._competition_environment(history, fixture["competition_id"])
        features: dict[str, dict[str, FeatureObservation]] = {
            "fixture": self._fixture_features(fixture, cutoff),
            "competition": environment,
            "home": self._team_features(
                fixture["home_team_id"], fixture, history, stats, replay, environment, cutoff
            ),
            "away": self._team_features(
                fixture["away_team_id"], fixture, history, stats, replay, environment, cutoff
            ),
        }
        home_rest = features["home"]["schedule.rest_days"]
        away_rest = features["away"]["schedule.rest_days"]
        if isinstance(home_rest.value, float) and isinstance(away_rest.value, float):
            asymmetry = FeatureObservation(
                home_rest.value - away_rest.value,
                FeatureState.DERIVED,
                "days",
                "schedule",
                min(home_rest.sample_count, away_rest.sample_count),
            )
            features["home"]["schedule.rest_asymmetry"] = asymmetry
            features["away"]["schedule.rest_asymmetry"] = asymmetry
        validate_feature_allowlist(features)
        data_class = self._data_class(features)
        feq = self._feq(features, replay["conflicted_fixture_count"])
        missingness = {
            scope: {
                key: observation.state.value
                for key, observation in values.items()
                if observation.value is None
            }
            for scope, values in features.items()
        }
        provenance = {
            "cutoff": cutoff.isoformat(),
            "history_fixture_count": len(history),
            "latest_result_observed_at": max(
                (match.observed_at.isoformat() for match in history), default=None
            ),
            "latest_result_model_available_at": max(
                (match.model_available_at.isoformat() for match in history), default=None
            ),
            "historical_availability_policy_version": HISTORICAL_AVAILABILITY_POLICY_VERSION,
            "historical_availability_bases": sorted(
                {match.availability_basis for match in history}
            ),
            "latest_statistics_observed_at": cutoff.isoformat() if stats else None,
            "sources": [
                "canonical_fixture_results",
                "canonical_team_match_statistics",
                "canonical_fixtures",
            ],
            "provider_calls": 0,
            "network_calls": 0,
        }
        provisional = FeatureSnapshot(
            fixture_id=fixture_id,
            prediction_timestamp=cutoff,
            prediction_stage=prediction_stage,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            data_contract_version=DATA_CONTRACT_VERSION,
            feature_configuration_version=self.configuration.version,
            data_class=data_class,
            features=features,
            missingness_metadata=missingness,
            provenance_summary=provenance,
            feq_inputs=feq,
            content_hash="",
        )
        return replace(provisional, content_hash=_content_hash(provisional.content()))

    def persist(self, snapshot: FeatureSnapshot) -> FeatureSnapshot:
        content = snapshot.content()
        with self.connection.transaction():
            row = self.connection.execute(
                """
                SELECT id, created_at FROM feature_snapshots
                WHERE fixture_id = %s AND prediction_timestamp = %s AND prediction_stage = %s AND content_hash = %s
                """,
                (
                    snapshot.fixture_id,
                    snapshot.prediction_timestamp,
                    snapshot.prediction_stage.value,
                    snapshot.content_hash,
                ),
            ).fetchone()
            if row is None:
                row = self.connection.execute(
                    """
                    INSERT INTO feature_snapshots (
                        fixture_id, prediction_timestamp, prediction_stage, feature_schema_version,
                        data_contract_version, feature_configuration_version, data_class, feature_payload,
                        missingness_metadata, provenance_summary, feq_inputs, content_hash
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s)
                    RETURNING id, created_at
                    """,
                    (
                        snapshot.fixture_id,
                        snapshot.prediction_timestamp,
                        snapshot.prediction_stage.value,
                        snapshot.feature_schema_version,
                        snapshot.data_contract_version,
                        snapshot.feature_configuration_version,
                        snapshot.data_class.value,
                        _canonical_json(content["features"]),
                        _canonical_json(snapshot.missingness_metadata),
                        _canonical_json(snapshot.provenance_summary),
                        _canonical_json(snapshot.feq_inputs),
                        snapshot.content_hash,
                    ),
                ).fetchone()
            # Persist readiness in the same transaction as immutable feature evidence.
            from .forecast_readiness import persist_readiness

            persist_readiness(self.connection, content, snapshot.content_hash)
        return replace(snapshot, created_at=row[1])

    def _fixture_features(
        self, fixture: dict[str, Any], cutoff: datetime
    ) -> dict[str, FeatureObservation]:
        days_to_kickoff = (fixture["kickoff_at"] - cutoff).total_seconds() / 86400
        return {
            "fixture.home_indicator": FeatureObservation(
                1.0, FeatureState.DERIVED, "binary", "fixture"
            ),
            "fixture.neutral_venue": FeatureObservation(
                None, FeatureState.NOT_APPLICABLE, "binary", "fixture"
            ),
            "fixture.days_to_kickoff_from_prediction": FeatureObservation(
                days_to_kickoff, FeatureState.DERIVED, "days", "fixture"
            ),
            "fixture.competition_type": FeatureObservation(
                fixture["competition_type"], FeatureState.OBSERVED, "category", "fixture"
            ),
            "fixture.stage": FeatureObservation(
                fixture["stage_label"],
                FeatureState.OBSERVED
                if fixture["stage_label"]
                else FeatureState.MISSING_PROVIDER_GAP,
                "category",
                "fixture",
            ),
        }

    def _competition_environment(
        self, history: tuple[FixtureEvidence, ...], competition_id: UUID
    ) -> dict[str, FeatureObservation]:
        matches = [match for match in history if match.competition_id == competition_id]
        count = len(matches)
        if count == 0:
            missing = FeatureObservation(
                None, FeatureState.INSUFFICIENT_SAMPLE, "per_match", "competition", 0
            )
            return {
                "competition.goal_rate_home": missing,
                "competition.goal_rate_away": missing,
                "competition.home_advantage_log": FeatureObservation(
                    None, FeatureState.INSUFFICIENT_SAMPLE, "log_intensity", "competition", 0
                ),
                "competition.draw_base_rate": FeatureObservation(
                    None, FeatureState.INSUFFICIENT_SAMPLE, "proportion", "competition", 0
                ),
                "competition.strength_translation": FeatureObservation(
                    None, FeatureState.NOT_APPLICABLE, "prior", "competition", 0
                ),
            }
        home_rate = sum(match.home_score for match in matches) / count
        away_rate = sum(match.away_score for match in matches) / count
        return {
            "competition.goal_rate_home": FeatureObservation(
                home_rate, FeatureState.DERIVED, "goals_per_match", "competition", count
            ),
            "competition.goal_rate_away": FeatureObservation(
                away_rate, FeatureState.DERIVED, "goals_per_match", "competition", count
            ),
            "competition.home_advantage_log": FeatureObservation(
                math.log((home_rate + 1e-9) / (away_rate + 1e-9)),
                FeatureState.DERIVED,
                "log_intensity",
                "competition",
                count,
            ),
            "competition.draw_base_rate": FeatureObservation(
                sum(match.home_score == match.away_score for match in matches) / count,
                FeatureState.DERIVED,
                "proportion",
                "competition",
                count,
            ),
            "competition.strength_translation": FeatureObservation(
                None, FeatureState.NOT_APPLICABLE, "prior", "competition", count
            ),
        }

    def _replay(
        self,
        history: tuple[FixtureEvidence, ...],
        stats: dict[tuple[UUID, UUID, str], tuple[float, str]],
        cutoff: datetime,
    ) -> dict[str, Any]:
        config = self.configuration
        ratings: dict[UUID, float] = defaultdict(lambda: config.elo_initial_rating)
        scored: dict[UUID, list[dict[str, Any]]] = defaultdict(list)
        running_goals_for: dict[UUID, list[int]] = defaultdict(list)
        running_goals_against: dict[UUID, list[int]] = defaultdict(list)
        running_stats: dict[tuple[UUID, str], list[float]] = defaultdict(list)
        conflicted_fixture_count = 0
        by_kickoff: dict[datetime, list[FixtureEvidence]] = defaultdict(list)
        for match in history:
            by_kickoff[match.kickoff_at].append(match)
        for kickoff in sorted(by_kickoff):
            batch = by_kickoff[kickoff]
            updates: list[tuple[UUID, UUID, float, float, FixtureEvidence]] = []
            for match in batch:
                home_rating = ratings[match.home_team_id]
                away_rating = ratings[match.away_team_id]
                expected_home = 1 / (
                    1
                    + 10 ** (-(home_rating - away_rating + config.elo_home_advantage_points) / 400)
                )
                actual_home = (
                    1.0
                    if match.home_score > match.away_score
                    else 0.5
                    if match.home_score == match.away_score
                    else 0.0
                )
                actual_away = 1.0 - actual_home
                home_goal_expected = (
                    sum(running_goals_against[match.away_team_id])
                    / len(running_goals_against[match.away_team_id])
                    if running_goals_against[match.away_team_id]
                    else config.baseline_goals_per_team_match
                )
                away_goal_expected = (
                    sum(running_goals_against[match.home_team_id])
                    / len(running_goals_against[match.home_team_id])
                    if running_goals_against[match.home_team_id]
                    else config.baseline_goals_per_team_match
                )
                home_xg_expected = self._running_stat(
                    running_stats, match.away_team_id, "expected_goals"
                )
                away_xg_expected = self._running_stat(
                    running_stats, match.home_team_id, "expected_goals"
                )
                scored[match.home_team_id].append(
                    self._match_record(
                        match, True, expected_home, home_goal_expected, home_xg_expected, stats
                    )
                )
                scored[match.away_team_id].append(
                    self._match_record(
                        match, False, 1 - expected_home, away_goal_expected, away_xg_expected, stats
                    )
                )
                updates.append(
                    (match.home_team_id, match.away_team_id, actual_home, actual_away, match)
                )
            for home_id, away_id, actual_home, actual_away, match in updates:
                expected_home = 1 / (
                    1
                    + 10
                    ** (
                        -(ratings[home_id] - ratings[away_id] + config.elo_home_advantage_points)
                        / 400
                    )
                )
                ratings[home_id] += config.elo_k_factor * (actual_home - expected_home)
                ratings[away_id] += config.elo_k_factor * (actual_away - (1 - expected_home))
                running_goals_for[home_id].append(match.home_score)
                running_goals_against[home_id].append(match.away_score)
                running_goals_for[away_id].append(match.away_score)
                running_goals_against[away_id].append(match.home_score)
                for team_id in (home_id, away_id):
                    for key in ("expected_goals", "expected_assists"):
                        value = stats.get((match.fixture_id, team_id, key))
                        if value is not None:
                            running_stats[(team_id, key)].append(value[0])
        return {
            "ratings": ratings,
            "records": scored,
            "conflicted_fixture_count": conflicted_fixture_count,
        }

    @staticmethod
    def _running_stat(
        values: dict[tuple[UUID, str], list[float]], team_id: UUID, key: str
    ) -> float | None:
        known = values[(team_id, key)]
        return sum(known) / len(known) if known else None

    @staticmethod
    def _match_record(
        match: FixtureEvidence,
        is_home: bool,
        expected_result: float,
        expected_goals: float,
        expected_xg: float | None,
        stats: dict[tuple[UUID, UUID, str], tuple[float, str]],
    ) -> dict[str, Any]:
        team_id = match.home_team_id if is_home else match.away_team_id
        opponent_id = match.away_team_id if is_home else match.home_team_id
        goals_for = match.home_score if is_home else match.away_score
        goals_against = match.away_score if is_home else match.home_score
        actual_result = (
            1.0 if goals_for > goals_against else 0.5 if goals_for == goals_against else 0.0
        )
        row: dict[str, Any] = {
            "fixture": match,
            "team_id": team_id,
            "opponent_id": opponent_id,
            "is_home": is_home,
            "goals_for": goals_for,
            "goals_against": goals_against,
            "result_residual": actual_result - expected_result,
            "goal_residual_for": goals_for - expected_goals,
            "goal_residual_against": goals_against - expected_goals,
        }
        for key in (
            "expected_goals",
            "expected_assists",
            "shots_on_target",
            "shots_off_target",
            "blocked_shots",
            "big_chances_created",
            "possession",
            "key_passes",
            "passes_into_final_third",
            "passes_total",
            "passes_successful",
            "passes_failed",
            "tackles_successful",
            "tackles_total",
            "interceptions",
        ):
            value = stats.get((match.fixture_id, team_id, key))
            if value is not None:
                row[key] = value
            opponent_value = stats.get((match.fixture_id, opponent_id, key))
            if opponent_value is not None:
                row[f"{key}_against"] = opponent_value
        shot_parts = ("shots_on_target", "shots_off_target", "blocked_shots")
        if all(key in row for key in shot_parts):
            row["shots"] = (sum(row[key][0] for key in shot_parts), row[shot_parts[0]][1])
        against_parts = tuple(f"{key}_against" for key in shot_parts)
        if all(key in row for key in against_parts):
            row["shots_against"] = (
                sum(row[key][0] for key in against_parts),
                row[against_parts[0]][1],
            )
        pass_parts = ("passes_total", "passes_successful", "passes_failed")
        if all(key in row for key in pass_parts):
            total, successful, failed = (row[key][0] for key in pass_parts)
            methods = {row[key][1] for key in pass_parts}
            if total > 0 and total == successful + failed and len(methods) == 1:
                row["pass_completion"] = (successful / total, methods.pop())
        xg = row.get("expected_goals")
        if xg is not None and expected_xg is not None:
            row["xg_residual_for"] = xg[0] - expected_xg
        xg_against = row.get("expected_goals_against")
        if xg_against is not None and expected_xg is not None:
            row["xg_residual_against"] = xg_against[0] - expected_xg
        return row

    def _team_features(
        self,
        team_id: UUID,
        fixture: dict[str, Any],
        history: tuple[FixtureEvidence, ...],
        stats: dict[tuple[UUID, UUID, str], tuple[float, str]],
        replay: dict[str, Any],
        environment: dict[str, FeatureObservation],
        cutoff: datetime,
    ) -> dict[str, FeatureObservation]:
        records = replay["records"].get(team_id, [])
        is_home = team_id == fixture["home_team_id"]
        result_aggregate = self._aggregate(
            records, "result_residual", cutoff, self.configuration.result_short_half_life_days
        )
        medium_aggregate = self._aggregate(
            records, "result_residual", cutoff, self.configuration.result_medium_half_life_days
        )
        goals_for = self._aggregate(
            records, "goal_residual_for", cutoff, self.configuration.result_short_half_life_days
        )
        goals_against = self._aggregate(
            records, "goal_residual_against", cutoff, self.configuration.result_short_half_life_days
        )
        generic_goals_for = self._aggregate(
            records, "goals_for", cutoff, self.configuration.process_half_life_days
        )
        generic_goals_against = self._aggregate(
            records, "goals_against", cutoff, self.configuration.process_half_life_days
        )
        features = {
            "team.elo_state": self._elo_observation(team_id, replay, len(records)),
            "team.elo_uncertainty": self._uncertainty_observation(len(records), "elo"),
            "team.attack_state": self._attack_state(generic_goals_for, environment),
            "team.defence_state": self._defence_state(generic_goals_against, environment),
            "team.attack_uncertainty": self._uncertainty_observation(
                len(records), "attack_defence"
            ),
            "team.defence_uncertainty": self._uncertainty_observation(
                len(records), "attack_defence"
            ),
            "form.result_residual_short": result_aggregate,
            "form.result_residual_medium": medium_aggregate,
            "form.goal_residual_for_short": goals_for,
            "form.goal_residual_against_short": goals_against,
            "form.xg_residual_for_short": self._aggregate(
                records, "xg_residual_for", cutoff, self.configuration.result_short_half_life_days
            ),
            "form.xg_residual_against_short": self._aggregate(
                records,
                "xg_residual_against",
                cutoff,
                self.configuration.result_short_half_life_days,
            ),
            "form.chance_proxy_for_short": FeatureObservation(
                None, FeatureState.NOT_APPLICABLE, "proxy", "form"
            ),
            "form.chance_proxy_against_short": FeatureObservation(
                None, FeatureState.NOT_APPLICABLE, "proxy", "form"
            ),
            "form.effective_sample_size": FeatureObservation(
                result_aggregate.effective_sample_size,
                result_aggregate.state,
                "effective_matches",
                "form",
                result_aggregate.sample_count,
                result_aggregate.effective_sample_size,
            ),
        }
        features.update(self._split_features(records, cutoff, is_home, environment))
        features.update(self._process_features(records, cutoff))
        features.update(self._advanced_features(records, cutoff))
        features.update(self._schedule_features(team_id, fixture, cutoff, history))
        return features

    def _aggregate(
        self, records: list[dict[str, Any]], key: str, cutoff: datetime, half_life: float
    ) -> FeatureObservation:
        values: list[float] = []
        weights: list[float] = []
        methods: set[str] = set()
        for record in records:
            value = record.get(key)
            if isinstance(value, tuple):
                value, method = value
                methods.add(method)
            if not isinstance(value, (float, int)):
                continue
            age = (cutoff - record["fixture"].kickoff_at).total_seconds() / 86400
            weights.append(recency_weight(age, half_life))
            values.append(float(value))
        ess = effective_sample_size(weights)
        if not values:
            return FeatureObservation(None, FeatureState.MISSING_PROVIDER_GAP, "per_match", "form")
        if len(methods) > 1:
            return FeatureObservation(
                None, FeatureState.CONFLICTED, "per_match", "form", len(values), ess
            )
        if ess < self.configuration.minimum_effective_sample_size:
            return FeatureObservation(
                None, FeatureState.INSUFFICIENT_SAMPLE, "per_match", "form", len(values), ess
            )
        return FeatureObservation(
            sum(weight * value for weight, value in zip(weights, values, strict=True))
            / sum(weights),
            FeatureState.DERIVED,
            "per_match",
            "form",
            len(values),
            ess,
            next(iter(methods), None),
        )

    def _elo_observation(
        self, team_id: UUID, replay: dict[str, Any], matches: int
    ) -> FeatureObservation:
        if matches == 0:
            return FeatureObservation(
                None, FeatureState.INSUFFICIENT_SAMPLE, "elo_points", "result_strength"
            )
        return FeatureObservation(
            replay["ratings"][team_id],
            FeatureState.DERIVED,
            "elo_points",
            "result_strength",
            matches,
        )

    def _uncertainty_observation(self, matches: int, owner: str) -> FeatureObservation:
        if matches == 0:
            return FeatureObservation(None, FeatureState.INSUFFICIENT_SAMPLE, "model_scale", owner)
        return FeatureObservation(
            1 / math.sqrt(matches), FeatureState.DERIVED, "model_scale", owner, matches
        )

    def _attack_state(
        self, aggregate: FeatureObservation, environment: dict[str, FeatureObservation]
    ) -> FeatureObservation:
        baseline = environment["competition.goal_rate_home"].value
        if aggregate.value is None or not isinstance(baseline, float):
            return FeatureObservation(None, aggregate.state, "log_intensity", "attack_defence")
        shrunk = (
            aggregate.value * aggregate.sample_count
            + self.configuration.state_prior_matches * baseline
        ) / (aggregate.sample_count + self.configuration.state_prior_matches)
        return FeatureObservation(
            math.log((shrunk + 1e-9) / (baseline + 1e-9)),
            FeatureState.DERIVED,
            "log_intensity",
            "attack_defence",
            aggregate.sample_count,
            aggregate.effective_sample_size,
        )

    def _defence_state(
        self, aggregate: FeatureObservation, environment: dict[str, FeatureObservation]
    ) -> FeatureObservation:
        baseline = environment["competition.goal_rate_away"].value
        if aggregate.value is None or not isinstance(baseline, float):
            return FeatureObservation(None, aggregate.state, "log_suppression", "attack_defence")
        shrunk = (
            aggregate.value * aggregate.sample_count
            + self.configuration.state_prior_matches * baseline
        ) / (aggregate.sample_count + self.configuration.state_prior_matches)
        return FeatureObservation(
            math.log((baseline + 1e-9) / (shrunk + 1e-9)),
            FeatureState.DERIVED,
            "log_suppression",
            "attack_defence",
            aggregate.sample_count,
            aggregate.effective_sample_size,
        )

    def _split_features(
        self,
        records: list[dict[str, Any]],
        cutoff: datetime,
        is_home: bool,
        environment: dict[str, FeatureObservation],
    ) -> dict[str, FeatureObservation]:
        home_records = [record for record in records if record["is_home"]]
        away_records = [record for record in records if not record["is_home"]]
        generic_for = self._aggregate(
            records, "goals_for", cutoff, self.configuration.process_half_life_days
        )
        generic_against = self._aggregate(
            records, "goals_against", cutoff, self.configuration.process_half_life_days
        )

        def delta(
            scoped: list[dict[str, Any]], key: str, generic: FeatureObservation
        ) -> FeatureObservation:
            scoped_value = self._aggregate(
                scoped, key, cutoff, self.configuration.process_half_life_days
            )
            if scoped_value.value is None or generic.value is None:
                return FeatureObservation(
                    None, scoped_value.state, "log_intensity", "home_away_split"
                )
            shrink = scoped_value.sample_count / (
                scoped_value.sample_count + self.configuration.split_prior_matches
            )
            return FeatureObservation(
                shrink * (scoped_value.value - generic.value),
                FeatureState.DERIVED,
                "log_intensity",
                "home_away_split",
                scoped_value.sample_count,
                scoped_value.effective_sample_size,
            )

        return {
            "split.home_attack_delta": delta(home_records, "goals_for", generic_for),
            "split.home_defence_delta": delta(home_records, "goals_against", generic_against),
            "split.away_attack_delta": delta(away_records, "goals_for", generic_for),
            "split.away_defence_delta": delta(away_records, "goals_against", generic_against),
        }

    def _process_features(
        self, records: list[dict[str, Any]], cutoff: datetime
    ) -> dict[str, FeatureObservation]:
        mapping = {
            "process.shots_for": ("shots", "per_match"),
            "process.shots_against": ("shots_against", "per_match"),
            "process.shots_on_target_for": ("shots_on_target", "per_match"),
            "process.shots_on_target_against": ("shots_on_target_against", "per_match"),
            "process.big_chances_for": ("big_chances_created", "per_match"),
            "process.big_chances_against": ("big_chances_created_against", "per_match"),
            "process.possession_share": ("possession", "proportion"),
            "process.key_passes_for": ("key_passes", "per_match"),
            "process.key_passes_against": ("key_passes_against", "per_match"),
            "process.final_third_entries_for": ("passes_into_final_third", "per_match"),
            "process.final_third_entries_against": ("passes_into_final_third_against", "per_match"),
            "process.tackles_successful": ("tackles_successful", "per_match"),
            "process.interceptions": ("interceptions", "per_match"),
        }
        output: dict[str, FeatureObservation] = {}
        for feature_key, (stat_key, unit) in mapping.items():
            aggregated = self._aggregate(
                records, stat_key, cutoff, self.configuration.process_half_life_days
            )
            value = aggregated.value
            if stat_key == "possession" and isinstance(value, float):
                value = value / 100 if value > 1 else value
            output[feature_key] = FeatureObservation(
                value,
                aggregated.state,
                unit,
                "team_process",
                aggregated.sample_count,
                aggregated.effective_sample_size,
                aggregated.methodology_version,
            )
        pass_completion = self._aggregate(
            records, "pass_completion", cutoff, self.configuration.process_half_life_days
        )
        output["process.pass_completion"] = FeatureObservation(
            pass_completion.value,
            pass_completion.state,
            "proportion",
            "team_process",
            pass_completion.sample_count,
            pass_completion.effective_sample_size,
            pass_completion.methodology_version,
        )
        return output

    def _advanced_features(
        self, records: list[dict[str, Any]], cutoff: datetime
    ) -> dict[str, FeatureObservation]:
        output: dict[str, FeatureObservation] = {}
        for feature_key, stat_key in (
            ("advanced.xg_for", "expected_goals"),
            ("advanced.xa_for", "expected_assists"),
        ):
            aggregate = self._aggregate(
                records, stat_key, cutoff, self.configuration.process_half_life_days
            )
            output[feature_key] = FeatureObservation(
                aggregate.value,
                aggregate.state,
                "per_match",
                "advanced",
                aggregate.sample_count,
                aggregate.effective_sample_size,
                aggregate.methodology_version,
            )
        output.update(
            {
                "advanced.xg_against": self._aggregate(
                    records,
                    "expected_goals_against",
                    cutoff,
                    self.configuration.process_half_life_days,
                ),
                "advanced.xa_against": self._aggregate(
                    records,
                    "expected_assists_against",
                    cutoff,
                    self.configuration.process_half_life_days,
                ),
                "advanced.finishing_residual": FeatureObservation(
                    None, FeatureState.NOT_APPLICABLE, "per_match", "advanced"
                ),
                "advanced.gk_prevention": FeatureObservation(
                    None, FeatureState.NOT_APPLICABLE, "per_match", "advanced"
                ),
            }
        )
        return output

    def _schedule_features(
        self,
        team_id: UUID,
        fixture: dict[str, Any],
        cutoff: datetime,
        history: tuple[FixtureEvidence, ...],
    ) -> dict[str, FeatureObservation]:
        previous_matches = [
            match
            for match in history
            if team_id in (match.home_team_id, match.away_team_id)
            and match.kickoff_at < fixture["kickoff_at"]
        ]
        previous = max((match.kickoff_at for match in previous_matches), default=None)
        count = sum(
            match.kickoff_at >= fixture["kickoff_at"] - timedelta(days=14)
            for match in previous_matches
        )
        next_fixture = self.evidence.schedule(team_id, fixture["id"], fixture["kickoff_at"], cutoff)
        rest = (fixture["kickoff_at"] - previous).total_seconds() / 86400 if previous else None
        next_days = (
            (next_fixture - fixture["kickoff_at"]).total_seconds() / 86400 if next_fixture else None
        )
        state = FeatureState.DERIVED if previous else FeatureState.MISSING_PROVIDER_GAP
        return {
            "schedule.rest_days": FeatureObservation(
                rest, state, "days", "schedule", int(previous is not None)
            ),
            "schedule.next_match_days": FeatureObservation(
                next_days,
                FeatureState.DERIVED if next_fixture else FeatureState.MISSING_PROVIDER_GAP,
                "days",
                "schedule",
                int(next_fixture is not None),
            ),
            "schedule.rest_asymmetry": FeatureObservation(
                None, FeatureState.NOT_APPLICABLE, "days", "schedule"
            ),
            "schedule.fixture_count_14d": FeatureObservation(
                float(count), FeatureState.DERIVED, "fixtures", "schedule", count
            ),
        }

    def _data_class(self, features: dict[str, dict[str, FeatureObservation]]) -> DataClass:
        core_ready = all(
            features[side]["team.elo_state"].value is not None for side in ("home", "away")
        )
        if not core_ready:
            return DataClass.MODEL_DEGRADED
        advanced_ready = all(
            features[side]["advanced.xg_for"].value is not None for side in ("home", "away")
        )
        process_ready = all(
            features[side]["process.shots_on_target_for"].value is not None
            for side in ("home", "away")
        )
        if advanced_ready and process_ready:
            return DataClass.MODEL_RICH
        if process_ready:
            return DataClass.MODEL_BROAD
        return DataClass.MODEL_BASIC

    @staticmethod
    def _feq(
        features: dict[str, dict[str, FeatureObservation]], conflicted_fixture_count: int
    ) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for side in ("home", "away"):
            values = features[side]
            ess = values["form.effective_sample_size"].value
            history = min(100.0, 100 * float(ess) / 8) if isinstance(ess, float) else None
            process_keys = (
                "process.shots_on_target_for",
                "process.possession_share",
                "process.key_passes_for",
            )
            process = (
                100 * sum(values[key].value is not None for key in process_keys) / len(process_keys)
            )
            advanced_keys = ("advanced.xg_for", "advanced.xa_for")
            advanced = (
                100
                * sum(values[key].value is not None for key in advanced_keys)
                / len(advanced_keys)
            )
            schedule = (
                100
                * sum(
                    values[key].value is not None
                    for key in ("schedule.rest_days", "schedule.next_match_days")
                )
                / 2
            )
            result[side] = {
                "history": {
                    "value": history,
                    "state": "DERIVED" if history is not None else "INSUFFICIENT_SAMPLE",
                },
                "team_process": {"value": process, "state": "DERIVED"},
                "advanced": {"value": advanced, "state": "DERIVED"},
                "schedule": {"value": schedule, "state": "DERIVED"},
                "identity": {
                    "value": 0 if conflicted_fixture_count else None,
                    "state": "CONFLICTED" if conflicted_fixture_count else "NOT_APPLICABLE",
                },
                "lineup": {"value": None, "state": "NOT_APPLICABLE"},
                "availability": {"value": None, "state": "NOT_APPLICABLE"},
                "market": {"value": None, "state": "NOT_APPLICABLE"},
            }
        return result
