"""M3 provider-normalisation and immutable historical-ingestion primitives.

This module deliberately accepts already-acquired provider payloads.  It has no
HTTP client and therefore cannot bypass M2's cache, quota, or cost policy.
"""
# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

import psycopg

from .statistics_contract import MAX_UNPUBLISHED_STATISTICS_ROWS

HIGHLIGHTLY_NORMALIZER_VERSION = "highlightly-normalizer-v1.1.0"
PLAYER_MAPPING_VERSION = "provider-player-mapping-v1.0.0"
HISTORICAL_AVAILABILITY_POLICY_VERSION = "historical-availability-v1.0.0"
HISTORICAL_SETTLEMENT_DELAY = timedelta(hours=8)


class FixtureState(StrEnum):
    SCHEDULED = "SCHEDULED"
    POSTPONED = "POSTPONED"
    CANCELLED = "CANCELLED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    ABANDONED = "ABANDONED"
    UNKNOWN = "UNKNOWN"


class IngestionDomain(StrEnum):
    RESULT = "RESULT"
    LINEUP = "LINEUP"
    TEAM_STATS = "TEAM_STATS"
    PLAYER_BOX = "PLAYER_BOX"


class IngestionState(StrEnum):
    COMPLETE = "COMPLETE"
    UNAVAILABLE = "UNAVAILABLE"
    PARTIAL = "PARTIAL"
    RETRY_ELIGIBLE = "RETRY_ELIGIBLE"
    NOT_REQUIRED = "NOT_REQUIRED"


class CoverageClass(StrEnum):
    A_RICH = "A_RICH"
    B_BROAD = "B_BROAD"
    C_BASIC = "C_BASIC"
    D_DEGRADED = "D_DEGRADED"
    U_UNKNOWN = "U_UNKNOWN"


_STATE_MAP = {
    "finished": FixtureState.COMPLETED,
    "completed": FixtureState.COMPLETED,
    "not started": FixtureState.SCHEDULED,
    "scheduled": FixtureState.SCHEDULED,
    "postponed": FixtureState.POSTPONED,
    "cancelled": FixtureState.CANCELLED,
    "canceled": FixtureState.CANCELLED,
    "in progress": FixtureState.IN_PROGRESS,
    "live": FixtureState.IN_PROGRESS,
    "abandoned": FixtureState.ABANDONED,
}

_STAT_KEYS = {
    "possession": "possession",
    "shotsontarget": "shots_on_target",
    "shotsofftarget": "shots_off_target",
    "blockedshots": "blocked_shots",
    "corners": "corners",
    "offsides": "offsides",
    "fouls": "fouls",
    "yellowcards": "yellow_cards",
    "redcards": "red_cards",
    "expectedgoals": "expected_goals",
    "xg": "expected_goals",
    "expectedassists": "expected_assists",
    "xa": "expected_assists",
    "bigchancescreated": "big_chances_created",
    "keypasses": "key_passes",
    "passesintofinalthird": "passes_into_final_third",
    "totalpasses": "passes_total",
    "successfulpasses": "passes_successful",
    "failedpasses": "passes_failed",
    "successfultackles": "tackles_successful",
    "tackles": "tackles_total",
    "interceptions": "interceptions",
    "goalkeepersaves": "goalkeeper_saves",
}


@dataclass(frozen=True)
class NormalizedResult:
    provider_fixture_id: str
    state: FixtureState
    home_score: int | None
    away_score: int | None
    provider_observed_at: datetime | None


@dataclass(frozen=True)
class NormalizedTeamStatistic:
    provider_team_id: str
    provider_stat_name: str
    canonical_stat_key: str | None
    numeric_value: float | None
    raw_display_value: str | None


@dataclass(frozen=True)
class NormalizedLineupPlayer:
    provider_player_id: str
    name: str
    role: str | None
    shirt_number: int | None
    is_starter: bool
    tactical_row: int | None
    tactical_order: int | None


@dataclass(frozen=True)
class NormalizedLineup:
    provider_team_id: str
    formation: str | None
    status: IngestionState
    players: tuple[NormalizedLineupPlayer, ...]


@dataclass(frozen=True)
class NormalizedPlayerStatistic:
    provider_team_id: str
    provider_player_id: str
    name: str
    minutes_played: int | None
    position: str | None
    is_starter: bool | None
    is_substitute: bool | None
    rating: float | None
    metrics: dict[str, float | None]


@dataclass(frozen=True)
class HistoricalFixture:
    fixture_id: UUID
    kickoff_at: datetime
    competition_name: str
    opponent_id: UUID
    opponent_name: str
    venue: str
    goals_for: int | None
    goals_against: int | None


@dataclass(frozen=True)
class HistoricalProviderPayload:
    """Already-acquired data passed from an M2 adapter into M3 persistence."""

    match: dict[str, Any]
    statistics: object
    lineups: dict[str, Any]
    box_score: object


def _canonical_text(value: object) -> str:
    return "".join(character for character in str(value).casefold() if character.isalnum())


def _hash(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _as_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("observed_at must be timezone-aware")
    return value.astimezone(UTC)


def _identifier(value: object) -> str | None:
    if isinstance(value, dict):
        value = value.get("id")
    return str(value) if value is not None and str(value) else None


def _name(value: object) -> str | None:
    if not isinstance(value, dict):
        return None
    for key in ("fullName", "name", "displayName"):
        named = value.get(key)
        if isinstance(named, str) and named.strip():
            return named.strip()
    return None


def _score(value: object) -> int | None:
    if isinstance(value, dict):
        for key in ("current", "display", "value", "score"):
            candidate = _score(value.get(key))
            if candidate is not None:
                return candidate
        return None
    if isinstance(value, bool) or value is None:
        return None
    try:
        score = int(str(value))
    except ValueError:
        return None
    return score if score >= 0 else None


def parse_numeric(value: object) -> float | None:
    """Parse provider display numbers without turning absence into zero."""

    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    candidate = value.strip().replace(",", "")
    if not candidate or candidate.casefold() in {"n/a", "na", "-", "null", "none"}:
        return None
    if candidate.endswith("%"):
        candidate = candidate[:-1].strip()
    try:
        return float(candidate)
    except ValueError:
        return None


def map_highlightly_fixture_state(value: object) -> FixtureState:
    if isinstance(value, dict):
        value = value.get("description") or value.get("name") or value.get("state")
    return _STATE_MAP.get(str(value).strip().casefold(), FixtureState.UNKNOWN)


def normalize_highlightly_result(payload: dict[str, Any]) -> NormalizedResult:
    provider_fixture_id = _identifier(payload.get("id"))
    if provider_fixture_id is None:
        raise ValueError("Highlightly match payload has no fixture id")
    state = map_highlightly_fixture_state(payload.get("state") or payload.get("status"))
    home = payload.get("homeTeam") if isinstance(payload.get("homeTeam"), dict) else {}
    away = payload.get("awayTeam") if isinstance(payload.get("awayTeam"), dict) else {}
    home_score = _score(payload.get("homeScore", home.get("score")))
    away_score = _score(payload.get("awayScore", away.get("score")))
    state_payload = payload.get("state")
    if (
        (home_score is None or away_score is None)
        and isinstance(state_payload, dict)
        and isinstance(state_payload.get("score"), dict)
    ):
        current = state_payload["score"].get("current")
        if isinstance(current, str) and "-" in current:
            home_text, away_text = current.split("-", 1)
            home_score, away_score = _score(home_text.strip()), _score(away_text.strip())
    return NormalizedResult(
        provider_fixture_id=provider_fixture_id,
        state=state,
        home_score=home_score,
        away_score=away_score,
        provider_observed_at=_as_datetime(payload.get("updatedAt") or payload.get("lastUpdated")),
    )


def normalize_highlightly_statistics(payload: object) -> tuple[NormalizedTeamStatistic, ...]:
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return ()
    normalized: list[NormalizedTeamStatistic] = []
    for team_row in rows:
        if not isinstance(team_row, dict):
            continue
        team_id = _identifier(team_row.get("team"))
        statistics = team_row.get("statistics")
        if team_id is None or not isinstance(statistics, list):
            continue
        for statistic in statistics:
            if not isinstance(statistic, dict):
                continue
            label = statistic.get("displayName") or statistic.get("name")
            if not isinstance(label, str) or not label.strip():
                continue
            raw = statistic.get("value")
            normalized.append(
                NormalizedTeamStatistic(
                    provider_team_id=team_id,
                    provider_stat_name=label.strip(),
                    canonical_stat_key=_STAT_KEYS.get(_canonical_text(label)),
                    numeric_value=parse_numeric(raw),
                    raw_display_value=None if raw is None else str(raw),
                )
            )
    return tuple(normalized)


def _players_in_row(row: object) -> Iterable[dict[str, Any]]:
    if isinstance(row, list):
        return (entry for entry in row if isinstance(entry, dict))
    if isinstance(row, dict):
        nested = row.get("players") or row.get("lineup") or row.get("members")
        if isinstance(nested, list):
            return (entry for entry in nested if isinstance(entry, dict))
        return (row,)
    return ()


def _lineup_player(
    payload: dict[str, Any],
    *,
    is_starter: bool,
    tactical_row: int | None,
    tactical_order: int | None,
) -> NormalizedLineupPlayer | None:
    player = payload.get("player") if isinstance(payload.get("player"), dict) else payload
    provider_player_id = _identifier(player)
    name = _name(player)
    if provider_player_id is None or name is None:
        return None
    shirt = parse_numeric(payload.get("shirtNumber") or player.get("shirtNumber"))
    return NormalizedLineupPlayer(
        provider_player_id=provider_player_id,
        name=name,
        role=payload.get("position") or player.get("position"),
        shirt_number=int(shirt) if shirt is not None and shirt > 0 else None,
        is_starter=is_starter,
        tactical_row=tactical_row,
        tactical_order=tactical_order,
    )


def normalize_highlightly_lineups(payload: dict[str, Any]) -> tuple[NormalizedLineup, ...]:
    normalized: list[NormalizedLineup] = []
    for side in ("homeTeam", "awayTeam"):
        team = payload.get(side)
        if not isinstance(team, dict):
            continue
        team_id = _identifier(team)
        if team_id is None:
            continue
        players: list[NormalizedLineupPlayer] = []
        rows = team.get("initialLineup")
        if isinstance(rows, list):
            for row_index, row in enumerate(rows):
                for player_index, player in enumerate(_players_in_row(row)):
                    result = _lineup_player(
                        player, is_starter=True, tactical_row=row_index, tactical_order=player_index
                    )
                    if result:
                        players.append(result)
        substitutes = team.get("substitutes")
        if isinstance(substitutes, list):
            for player_index, player in enumerate(substitutes):
                if not isinstance(player, dict):
                    continue
                result = _lineup_player(
                    player, is_starter=False, tactical_row=None, tactical_order=player_index
                )
                if result:
                    players.append(result)
        starters = sum(player.is_starter for player in players)
        status = IngestionState.COMPLETE if starters == 11 else IngestionState.PARTIAL
        normalized.append(
            NormalizedLineup(
                provider_team_id=team_id,
                formation=team.get("formation") if isinstance(team.get("formation"), str) else None,
                status=status,
                players=tuple(players),
            )
        )
    return tuple(normalized)


def normalize_highlightly_box_score(payload: object) -> tuple[NormalizedPlayerStatistic, ...]:
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return ()
    normalized: list[NormalizedPlayerStatistic] = []
    for team_row in rows:
        if not isinstance(team_row, dict):
            continue
        team_id = _identifier(team_row.get("team"))
        players = team_row.get("players")
        if team_id is None or not isinstance(players, list):
            continue
        for row in players:
            if not isinstance(row, dict):
                continue
            player = row.get("player") if isinstance(row.get("player"), dict) else row
            provider_player_id, name = _identifier(player), _name(player)
            if provider_player_id is None or name is None:
                continue
            metrics_source = (
                row.get("statistics") if isinstance(row.get("statistics"), dict) else {}
            )
            metrics = {
                str(key): parse_numeric(value)
                for key, value in metrics_source.items()
                if parse_numeric(value) is not None
            }
            normalized.append(
                NormalizedPlayerStatistic(
                    provider_team_id=team_id,
                    provider_player_id=provider_player_id,
                    name=name,
                    minutes_played=_score(row.get("minutesPlayed") or row.get("minutes")),
                    position=row.get("position") or player.get("position"),
                    is_starter=(not bool(row["isSubstitute"])) if "isSubstitute" in row else None,
                    is_substitute=bool(row["isSubstitute"]) if "isSubstitute" in row else None,
                    rating=parse_numeric(row.get("matchRating") or row.get("rating")),
                    metrics=metrics,
                )
            )
    return tuple(normalized)


def classify_coverage(
    statistics: tuple[NormalizedTeamStatistic, ...],
    lineups: tuple[NormalizedLineup, ...],
    player_box: tuple[NormalizedPlayerStatistic, ...],
) -> CoverageClass:
    keys = {stat.canonical_stat_key for stat in statistics if stat.canonical_stat_key}
    starters = sum(player.is_starter for lineup in lineups for player in lineup.players)
    basic = {"possession", "shots_on_target", "corners", "fouls"}
    advanced = {"expected_goals", "expected_assists", "big_chances_created", "key_passes"}
    if starters >= 22 and player_box and advanced <= keys:
        return CoverageClass.A_RICH
    if starters >= 22 and player_box and len(keys & basic) >= 3:
        return CoverageClass.B_BROAD
    if starters >= 22 and len(keys & basic) >= 2:
        return CoverageClass.C_BASIC
    if statistics or lineups:
        return CoverageClass.D_DEGRADED
    return CoverageClass.U_UNKNOWN


class HistoricalIngestionService:
    """Persist M3 historical evidence after M2 has acquired it.

    A fixture must already have a safe provider mapping.  This keeps provider
    orientation/IDs separate from canonical identity and avoids an ingestion
    job creating a guessed fixture from a name match.
    """

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def ingest_completed_result(
        self,
        *,
        fixture_id: UUID,
        provider: str,
        match: dict[str, Any],
        observed_at: datetime,
    ) -> bool:
        """Persist the highest-value completed-fixture domain without faking rich absence.

        Result discovery payloads already contain the official final score.  Persisting
        that evidence must not mark statistics, lineup or player-box domains unavailable;
        those domains remain absent and therefore explicitly eligible for later selective
        enrichment.
        """

        observed_at = _require_aware(observed_at)
        result = normalize_highlightly_result(match)
        if result.state is not FixtureState.COMPLETED:
            raise ValueError("historical ingestion requires a completed provider fixture")
        if result.home_score is None or result.away_score is None:
            raise ValueError("completed provider fixture has no final score")
        with self.connection.transaction():
            self._require_fixture_mapping(fixture_id, provider, result.provider_fixture_id)
            existed = self.connection.execute(
                "SELECT 1 FROM fixture_results WHERE fixture_id = %s AND provider = %s "
                "AND result_finality = 'FINAL' LIMIT 1",
                (fixture_id, provider),
            ).fetchone()
            self.connection.execute(
                "UPDATE fixtures SET fixture_status = 'COMPLETED', updated_at = CURRENT_TIMESTAMP "
                "WHERE id = %s",
                (fixture_id,),
            )
            self._persist_result(fixture_id, provider, result, observed_at)
            self._write_state(
                fixture_id,
                provider,
                result.provider_fixture_id,
                IngestionDomain.RESULT,
                IngestionState.COMPLETE,
                {"finality": "FINAL", "acquisition_scope": "RESULT_ONLY"},
                observed_at,
            )
        return existed is None

    def ingest_completed_fixture(
        self,
        *,
        fixture_id: UUID,
        provider: str,
        match: dict[str, Any],
        statistics_payload: object,
        lineups_payload: dict[str, Any],
        box_score_payload: object,
        observed_at: datetime,
    ) -> CoverageClass:
        observed_at = _require_aware(observed_at)
        result = normalize_highlightly_result(match)
        if result.state is not FixtureState.COMPLETED:
            raise ValueError("historical ingestion requires a completed provider fixture")
        if result.home_score is None or result.away_score is None:
            raise ValueError("completed provider fixture has no final score")
        statistics = normalize_highlightly_statistics(statistics_payload)
        lineups = normalize_highlightly_lineups(lineups_payload)
        player_box = normalize_highlightly_box_score(box_score_payload)
        coverage = classify_coverage(statistics, lineups, player_box)
        with self.connection.transaction():
            self._require_fixture_mapping(fixture_id, provider, result.provider_fixture_id)
            teams = self._fixture_team_mappings(fixture_id, provider)
            self.connection.execute(
                "UPDATE fixtures SET fixture_status = 'COMPLETED', updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                (fixture_id,),
            )
            self._persist_result(fixture_id, provider, result, observed_at)
            self._persist_statistics(
                fixture_id, provider, result.provider_fixture_id, statistics, teams, observed_at
            )
            self._persist_lineups(
                fixture_id, provider, result.provider_fixture_id, lineups, teams, observed_at
            )
            self._persist_player_box(
                fixture_id, provider, result.provider_fixture_id, player_box, teams, observed_at
            )
            self._write_state(
                fixture_id,
                provider,
                result.provider_fixture_id,
                IngestionDomain.RESULT,
                IngestionState.COMPLETE,
                {"finality": "FINAL"},
                observed_at,
            )
            self._write_state(
                fixture_id,
                provider,
                result.provider_fixture_id,
                IngestionDomain.TEAM_STATS,
                (
                    IngestionState.COMPLETE
                    if statistics and all(stat.provider_team_id in teams for stat in statistics)
                    else (IngestionState.PARTIAL if statistics else IngestionState.UNAVAILABLE)
                ),
                {
                    "stat_count": len(statistics),
                    "unmapped_team_count": len(
                        {
                            stat.provider_team_id
                            for stat in statistics
                            if stat.provider_team_id not in teams
                        }
                    ),
                },
                observed_at,
            )
            mapped_lineups = tuple(lineup for lineup in lineups if lineup.provider_team_id in teams)
            starter_count = sum(
                player.is_starter for lineup in mapped_lineups for player in lineup.players
            )
            self._write_state(
                fixture_id,
                provider,
                result.provider_fixture_id,
                IngestionDomain.LINEUP,
                IngestionState.COMPLETE
                if starter_count >= 22
                else (IngestionState.PARTIAL if lineups else IngestionState.UNAVAILABLE),
                {"starter_count": starter_count},
                observed_at,
            )
            self._write_state(
                fixture_id,
                provider,
                result.provider_fixture_id,
                IngestionDomain.PLAYER_BOX,
                (
                    IngestionState.COMPLETE
                    if player_box and all(player.provider_team_id in teams for player in player_box)
                    else (IngestionState.PARTIAL if player_box else IngestionState.UNAVAILABLE)
                ),
                {
                    "player_count": len(player_box),
                    "unmapped_team_count": len(
                        {
                            player.provider_team_id
                            for player in player_box
                            if player.provider_team_id not in teams
                        }
                    ),
                },
                observed_at,
            )
            rationale = {
                "statistics": len(statistics),
                "starters": starter_count,
                "player_box": len(player_box),
            }
            self.connection.execute(
                """
                INSERT INTO fixture_coverage_observations (
                    fixture_id, provider, coverage_class, rationale, observed_at, content_hash
                ) VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                ON CONFLICT (fixture_id, provider, content_hash) DO NOTHING
                """,
                (
                    fixture_id,
                    provider,
                    coverage.value,
                    json.dumps(rationale, sort_keys=True),
                    observed_at,
                    _hash({"coverage": coverage.value, "rationale": rationale}),
                ),
            )
        return coverage

    def ingest_completed_statistics(
        self,
        *,
        fixture_id: UUID,
        provider: str,
        provider_fixture_id: str,
        statistics_payload: object,
        observed_at: datetime,
        durable_availability: bool = False,
    ) -> int:
        """Append real team statistics for an already reconciled completed fixture.

        This narrow path deliberately does not rewrite the result or manufacture
        lineup/player evidence.  It is used when current FEQ can materially
        improve from existing completed-match process evidence alone.
        """

        observed_at = _require_aware(observed_at)
        statistics = normalize_highlightly_statistics(statistics_payload)
        with self.connection.transaction():
            self._require_fixture_mapping(fixture_id, provider, provider_fixture_id)
            status = self.connection.execute(
                "SELECT fixture_status FROM fixtures WHERE id = %s LIMIT 1", (fixture_id,)
            ).fetchone()
            if status is None or status[0] != "COMPLETED":
                raise ValueError("team-statistics enrichment requires a completed fixture")
            teams = self._fixture_team_mappings(fixture_id, provider)
            before = self.connection.execute(
                "SELECT count(*) FROM team_match_statistics WHERE fixture_id = %s LIMIT 1",
                (fixture_id,),
            ).fetchone()[0]
            self._persist_statistics(
                fixture_id,
                provider,
                provider_fixture_id,
                statistics,
                teams,
                observed_at,
                durable_availability=durable_availability,
            )
            after = self.connection.execute(
                "SELECT count(*) FROM team_match_statistics WHERE fixture_id = %s LIMIT 1",
                (fixture_id,),
            ).fetchone()[0]
            self._write_state(
                fixture_id,
                provider,
                provider_fixture_id,
                IngestionDomain.TEAM_STATS,
                (
                    IngestionState.COMPLETE
                    if statistics and all(stat.provider_team_id in teams for stat in statistics)
                    else (IngestionState.PARTIAL if statistics else IngestionState.UNAVAILABLE)
                ),
                {
                    "stat_count": len(statistics),
                    "unmapped_team_count": len(
                        {
                            stat.provider_team_id
                            for stat in statistics
                            if stat.provider_team_id not in teams
                        }
                    ),
                    "acquisition_scope": "TEAM_STATS_ONLY",
                },
                observed_at,
            )
        return int(after - before)

    def _require_fixture_mapping(
        self, fixture_id: UUID, provider: str, provider_fixture_id: str
    ) -> None:
        row = self.connection.execute(
            """
            SELECT fixture_id, mapping_state FROM provider_entity_mappings
            WHERE provider = %s AND entity_type = 'FIXTURE' AND provider_entity_id = %s AND valid_to IS NULL
            LIMIT 1
            """,
            (provider, provider_fixture_id),
        ).fetchone()
        if (
            row is None
            or row[0] != fixture_id
            or row[1] not in {"VERIFIED", "AUTO_HIGH_CONFIDENCE", "AUTO_PROVISIONAL"}
        ):
            raise ValueError(
                "provider fixture identity is not safely mapped to the supplied canonical fixture"
            )

    def _fixture_team_mappings(self, fixture_id: UUID, provider: str) -> dict[str, UUID]:
        rows = self.connection.execute(
            """
            SELECT mapping.provider_entity_id, mapping.team_id
            FROM provider_entity_mappings AS mapping
            JOIN fixtures AS fixture ON mapping.team_id IN (fixture.home_team_id, fixture.away_team_id)
            WHERE fixture.id = %s AND mapping.provider = %s AND mapping.entity_type = 'TEAM'
              AND mapping.valid_to IS NULL
              AND mapping.mapping_state IN ('VERIFIED', 'AUTO_HIGH_CONFIDENCE', 'AUTO_PROVISIONAL')
            ORDER BY mapping.provider_entity_id LIMIT 129
            """,
            (fixture_id, provider),
        ).fetchall()
        if len(rows) > 128:
            from .scheduler_budget import SchedulerYield

            raise SchedulerYield("APPLICATION_BUDGET_CONTINUATION")
        return {str(provider_id): team_id for provider_id, team_id in rows}

    def _persist_result(
        self, fixture_id: UUID, provider: str, result: NormalizedResult, observed_at: datetime
    ) -> None:
        content = {
            "home_score": result.home_score,
            "away_score": result.away_score,
            "finality": "FINAL",
            "provider_fixture_id": result.provider_fixture_id,
            "provider_observed_at": result.provider_observed_at,
        }
        content_hash = _hash(content)
        existing = self.connection.execute(
            "SELECT id FROM fixture_results WHERE fixture_id = %s AND provider = %s AND content_hash = %s",
            (fixture_id, provider, content_hash),
        ).fetchone()
        if existing:
            return
        predecessor = self.connection.execute(
            """
            SELECT current.id FROM fixture_current_results AS current
            WHERE current.fixture_id = %s AND current.provider = %s
            ORDER BY current.observed_at DESC LIMIT 1
            """,
            (fixture_id, provider),
        ).fetchone()
        row = self.connection.execute(
            """
            INSERT INTO fixture_results (
                fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
                provider_observed_at, observed_at, normalizer_version, content_hash, supersedes_result_id
            ) VALUES (%s, %s, %s, 'FINAL', %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                fixture_id,
                result.home_score,
                result.away_score,
                provider,
                result.provider_fixture_id,
                result.provider_observed_at,
                observed_at,
                HIGHLIGHTLY_NORMALIZER_VERSION,
                content_hash,
                predecessor[0] if predecessor else None,
            ),
        ).fetchone()
        self._persist_historical_availability(
            source_domain="RESULT",
            source_record_id=row[0],
            fixture_id=fixture_id,
            ingested_at=observed_at,
            source_observed_at=result.provider_observed_at,
            correction=predecessor is not None,
            recorded_at=datetime.now(UTC),
        )

    def _persist_historical_availability(
        self,
        *,
        source_domain: str,
        source_record_id: UUID,
        fixture_id: UUID,
        ingested_at: datetime,
        source_observed_at: datetime | None,
        correction: bool,
        recorded_at: datetime | None = None,
        durable_availability: bool = False,
        first_available_at: datetime | None = None,
    ) -> None:
        kickoff = self.connection.execute(
            "SELECT kickoff_at FROM fixtures WHERE id = %s LIMIT 1", (fixture_id,)
        ).fetchone()[0]
        settlement_at = kickoff + HISTORICAL_SETTLEMENT_DELAY
        if durable_availability:
            if first_available_at is None:
                raise ValueError("POST_COMMIT_AVAILABILITY_REQUIRED")
            effective_at = first_available_at
            basis = "DURABLE_STATISTICS_ACQUISITION"
            detail = {"derivation": "post_commit_durable_observation", "exact": True}
        elif correction:
            effective_at = source_observed_at or ingested_at
            basis = (
                "SOURCE_OBSERVED_CORRECTION"
                if source_observed_at
                else "INGESTED_CORRECTION_FALLBACK"
            )
            detail = {
                "source_fixture_id": str(fixture_id),
                "derivation": "correction_source_or_ingestion_time",
                "exact": source_observed_at is not None,
            }
        else:
            effective_at = settlement_at
            basis = "DERIVED_COMPLETED_FIXTURE_SETTLEMENT"
            detail = {
                "source_fixture_id": str(fixture_id),
                "derivation": "completed_fixture_settlement_plus_8h",
                "exact": False,
            }
        model_available_at = max(effective_at, source_observed_at or effective_at)
        self.connection.execute(
            """
            INSERT INTO historical_evidence_availability (
                source_domain, source_record_id, fixture_id, ingested_at, source_observed_at,
                event_effective_at, model_available_at, availability_basis, temporal_policy_version,
                derivation_detail
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            ON CONFLICT (source_domain, source_record_id) DO NOTHING
            """,
            (
                source_domain,
                source_record_id,
                fixture_id,
                recorded_at or ingested_at,
                source_observed_at,
                effective_at,
                model_available_at,
                basis,
                "process-statistics-availability-v1"
                if durable_availability
                else HISTORICAL_AVAILABILITY_POLICY_VERSION,
                json.dumps(detail, sort_keys=True),
            ),
        )

    def _persist_statistics(
        self,
        fixture_id: UUID,
        provider: str,
        provider_fixture_id: str,
        statistics: tuple[NormalizedTeamStatistic, ...],
        teams: dict[str, UUID],
        observed_at: datetime,
        *,
        durable_availability: bool = False,
    ) -> None:
        for stat in statistics:
            team_id = teams.get(stat.provider_team_id)
            if team_id is None:
                continue
            predecessor = self.connection.execute(
                """SELECT 1 FROM team_match_statistics
                   WHERE fixture_id=%s AND team_id=%s AND provider=%s
                     AND provider_stat_name=%s LIMIT 1""",
                (fixture_id, team_id, provider, stat.provider_stat_name),
            ).fetchone()
            content_hash = _hash(
                {
                    "key": stat.canonical_stat_key,
                    "name": stat.provider_stat_name,
                    "value": stat.numeric_value,
                    "raw": stat.raw_display_value,
                }
            )
            row = self.connection.execute(
                """
                INSERT INTO team_match_statistics (
                    fixture_id, team_id, canonical_stat_key, provider_stat_name, numeric_value, raw_display_value,
                    provider, provider_fixture_id, observed_at, methodology_version, content_hash
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (fixture_id, team_id, provider, provider_stat_name, content_hash) DO NOTHING
                RETURNING id
                """,
                (
                    fixture_id,
                    team_id,
                    stat.canonical_stat_key,
                    stat.provider_stat_name,
                    stat.numeric_value,
                    stat.raw_display_value,
                    provider,
                    provider_fixture_id,
                    observed_at,
                    HIGHLIGHTLY_NORMALIZER_VERSION,
                    content_hash,
                ),
            ).fetchone()
            if row is not None and durable_availability:
                self.connection.execute(
                    "INSERT INTO process_statistics_observations(statistic_id) VALUES(%s)",
                    (row[0],),
                )
            elif row is not None:
                self._persist_historical_availability(
                    source_domain="TEAM_STATS",
                    source_record_id=row[0],
                    fixture_id=fixture_id,
                    ingested_at=observed_at,
                    source_observed_at=None,
                    correction=predecessor is not None,
                )

    def publish_completed_statistics(self, fixture_id: UUID) -> datetime | None:
        """Publish only AFTER canonical observation commit; never backdate a cutoff."""
        if self.connection.info.transaction_status.value != 0:
            raise ValueError("STATISTICS_PUBLICATION_REQUIRES_COMMITTED_OBSERVATIONS")
        available_at = self.connection.execute("SELECT clock_timestamp() LIMIT 1").fetchone()[0]
        with self.connection.transaction():
            rows = self.connection.execute(
                "SELECT t.id,t.observed_at FROM process_statistics_observations p "
                "JOIN team_match_statistics t ON t.id=p.statistic_id "
                "WHERE t.fixture_id=%s AND NOT EXISTS(SELECT 1 "
                "FROM historical_evidence_availability a WHERE a.source_domain='TEAM_STATS' "
                "AND a.source_record_id=t.id) ORDER BY t.id LIMIT %s",
                (fixture_id, MAX_UNPUBLISHED_STATISTICS_ROWS + 1),
            ).fetchall()
            if not rows:
                return self.connection.execute(
                    "SELECT min(a.model_available_at) FROM historical_evidence_availability a "
                    "WHERE a.fixture_id=%s AND a.source_domain='TEAM_STATS' LIMIT 1",
                    (fixture_id,),
                ).fetchone()[0]
            if len(rows) > MAX_UNPUBLISHED_STATISTICS_ROWS:
                raise ValueError("STATISTICS_PUBLICATION_BOUND_EXCEEDED")
            # One bounded fixture transaction, not two network round trips per row.
            # Missing immutable availability rows are the durable publication cursor.
            self.connection.execute(
                "INSERT INTO historical_evidence_availability ("
                "source_domain,source_record_id,fixture_id,ingested_at,source_observed_at,"
                "event_effective_at,model_available_at,availability_basis,"
                "temporal_policy_version,derivation_detail) "
                "SELECT 'TEAM_STATS',t.id,t.fixture_id,t.observed_at,NULL,%s,%s,"
                "'DURABLE_STATISTICS_ACQUISITION','process-statistics-availability-v1',"
                '\'{"derivation":"post_commit_durable_observation","exact":true}\'::jsonb '
                "FROM team_match_statistics t WHERE t.id=ANY(%s) "
                "ORDER BY t.id LIMIT %s "
                "ON CONFLICT (source_domain,source_record_id) DO NOTHING",
                (
                    available_at,
                    available_at,
                    [row[0] for row in rows],
                    MAX_UNPUBLISHED_STATISTICS_ROWS,
                ),
            )
        return available_at

    def _resolve_player(self, provider: str, provider_player_id: str, name: str) -> UUID | None:
        row = self.connection.execute(
            """
            SELECT player_id, mapping_state FROM provider_player_mappings
            WHERE provider = %s AND provider_player_id = %s AND valid_to IS NULL FOR UPDATE
            """,
            (provider, provider_player_id),
        ).fetchone()
        if row:
            return (
                row[0]
                if row[1] in {"VERIFIED", "AUTO_HIGH_CONFIDENCE", "AUTO_PROVISIONAL"}
                else None
            )
        player_id = self.connection.execute(
            "INSERT INTO players (canonical_name) VALUES (%s) RETURNING id", (name,)
        ).fetchone()[0]
        self.connection.execute(
            """
            INSERT INTO provider_player_mappings (
                provider, provider_player_id, player_id, mapping_state, confidence, mapping_version, evidence
            ) VALUES (%s, %s, %s, 'AUTO_PROVISIONAL', 0.8, %s, %s::jsonb)
            """,
            (
                provider,
                provider_player_id,
                player_id,
                PLAYER_MAPPING_VERSION,
                json.dumps({"source": "historical_lineup_or_box", "name": name}, sort_keys=True),
            ),
        )
        return player_id

    def _persist_lineups(
        self,
        fixture_id: UUID,
        provider: str,
        provider_fixture_id: str,
        lineups: tuple[NormalizedLineup, ...],
        teams: dict[str, UUID],
        observed_at: datetime,
    ) -> None:
        for lineup in lineups:
            team_id = teams.get(lineup.provider_team_id)
            if team_id is None:
                continue
            content = {
                "formation": lineup.formation,
                "status": lineup.status.value,
                "players": [player.__dict__ for player in lineup.players],
            }
            content_hash = _hash(content)
            row = self.connection.execute(
                """
                INSERT INTO fixture_lineups (
                    fixture_id, team_id, formation, lineup_status, provider, provider_fixture_id, observed_at, content_hash
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (fixture_id, team_id, provider, content_hash) DO NOTHING
                RETURNING id
                """,
                (
                    fixture_id,
                    team_id,
                    lineup.formation,
                    "CONFIRMED" if lineup.status is IngestionState.COMPLETE else "PARTIAL",
                    provider,
                    provider_fixture_id,
                    observed_at,
                    content_hash,
                ),
            ).fetchone()
            if row is None:
                continue
            lineup_id = row[0]
            for player in lineup.players:
                player_id = self._resolve_player(provider, player.provider_player_id, player.name)
                self.connection.execute(
                    """
                    INSERT INTO fixture_lineup_players (
                        lineup_id, player_id, provider_player_id, role, shirt_number, is_starter, tactical_row, tactical_order
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        lineup_id,
                        player_id,
                        player.provider_player_id,
                        player.role,
                        player.shirt_number,
                        player.is_starter,
                        player.tactical_row,
                        player.tactical_order,
                    ),
                )

    def _persist_player_box(
        self,
        fixture_id: UUID,
        provider: str,
        provider_fixture_id: str,
        player_box: tuple[NormalizedPlayerStatistic, ...],
        teams: dict[str, UUID],
        observed_at: datetime,
    ) -> None:
        for player in player_box:
            team_id = teams.get(player.provider_team_id)
            if team_id is None:
                continue
            player_id = self._resolve_player(provider, player.provider_player_id, player.name)
            content_hash = _hash(
                {
                    "minutes": player.minutes_played,
                    "position": player.position,
                    "starter": player.is_starter,
                    "substitute": player.is_substitute,
                    "rating": player.rating,
                    "metrics": player.metrics,
                }
            )
            row = self.connection.execute(
                """
                INSERT INTO player_match_statistics (
                    fixture_id, team_id, player_id, provider_player_id, minutes_played, position, is_starter,
                    is_substitute, rating, metrics, provider, provider_fixture_id, observed_at,
                    methodology_version, content_hash
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)
                ON CONFLICT (fixture_id, team_id, provider, provider_player_id, content_hash) DO NOTHING
                RETURNING id
                """,
                (
                    fixture_id,
                    team_id,
                    player_id,
                    player.provider_player_id,
                    player.minutes_played,
                    player.position,
                    player.is_starter,
                    player.is_substitute,
                    player.rating,
                    json.dumps(player.metrics, sort_keys=True),
                    provider,
                    provider_fixture_id,
                    observed_at,
                    HIGHLIGHTLY_NORMALIZER_VERSION,
                    content_hash,
                ),
            ).fetchone()
            if row is not None:
                self._persist_historical_availability(
                    source_domain="PLAYER_BOX",
                    source_record_id=row[0],
                    fixture_id=fixture_id,
                    ingested_at=observed_at,
                    source_observed_at=None,
                    correction=False,
                )

    def _write_state(
        self,
        fixture_id: UUID,
        provider: str,
        provider_fixture_id: str,
        domain: IngestionDomain,
        state: IngestionState,
        detail: dict[str, Any],
        observed_at: datetime,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO fixture_ingestion_states (
                fixture_id, provider, provider_fixture_id, domain, state, detail, observed_at
            ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (fixture_id, provider, domain) DO UPDATE SET
                provider_fixture_id = EXCLUDED.provider_fixture_id, state = EXCLUDED.state,
                detail = EXCLUDED.detail, observed_at = EXCLUDED.observed_at, updated_at = CURRENT_TIMESTAMP
            """,
            (
                fixture_id,
                provider,
                provider_fixture_id,
                domain.value,
                state.value,
                json.dumps(detail, sort_keys=True),
                observed_at,
            ),
        )


def completed_fixture_acquisition_domains(
    connection: psycopg.Connection[Any], *, fixture_id: UUID, provider: str
) -> tuple[IngestionDomain, ...]:
    """Return only missing/retryable completed-fixture domains.

    `PARTIAL` and `UNAVAILABLE` are durable, explicit coverage facts.  They do
    not create a normal page-view retry loop; only absent state or an explicit
    `RETRY_ELIGIBLE` state authorises another M2 acquisition attempt.
    """

    rows = connection.execute(
        """
        SELECT domain, state FROM fixture_ingestion_states
        WHERE fixture_id = %s AND provider = %s
        """,
        (fixture_id, provider),
    ).fetchall()
    state_by_domain = {IngestionDomain(domain): IngestionState(state) for domain, state in rows}
    return tuple(
        domain
        for domain in IngestionDomain
        if state_by_domain.get(domain) in {None, IngestionState.RETRY_ELIGIBLE}
    )


class HistoricalIngestionCoordinator:
    """Quota-safe M3 orchestration around an M2-owned acquisition callback."""

    def __init__(self, service: HistoricalIngestionService) -> None:
        self.service = service

    def acquire_and_ingest_if_needed(
        self,
        *,
        fixture_id: UUID,
        provider: str,
        observed_at: datetime,
        acquire: Callable[[tuple[IngestionDomain, ...]], HistoricalProviderPayload],
    ) -> bool:
        domains = completed_fixture_acquisition_domains(
            self.service.connection, fixture_id=fixture_id, provider=provider
        )
        if not domains:
            return False
        payload = acquire(domains)
        self.service.ingest_completed_fixture(
            fixture_id=fixture_id,
            provider=provider,
            match=payload.match,
            statistics_payload=payload.statistics,
            lineups_payload=payload.lineups,
            box_score_payload=payload.box_score,
            observed_at=observed_at,
        )
        return True


def last_five_local(
    connection: psycopg.Connection[Any], *, team_id: UUID, as_of: datetime
) -> tuple[HistoricalFixture, ...]:
    """Return official cross-competition completed history from canonical DB only."""

    as_of = _require_aware(as_of)
    rows = connection.execute(
        """
        SELECT fixture.id, fixture.kickoff_at, competition.canonical_name,
               fixture.home_team_id, fixture.away_team_id, home.canonical_name, away.canonical_name,
               result.home_score, result.away_score
        FROM fixtures AS fixture
        JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
        JOIN competitions AS competition ON competition.id = season.competition_id
        JOIN teams AS home ON home.id = fixture.home_team_id
        JOIN teams AS away ON away.id = fixture.away_team_id
        JOIN (
            SELECT fixture_id
            FROM fixture_current_results
            WHERE result_finality = 'FINAL'
            GROUP BY fixture_id
            HAVING count(*) = 1
        ) AS resolved ON resolved.fixture_id = fixture.id
        JOIN fixture_current_results AS result ON result.fixture_id = fixture.id
            AND result.result_finality = 'FINAL'
        WHERE %s IN (fixture.home_team_id, fixture.away_team_id)
          AND fixture.fixture_status = 'COMPLETED' AND competition.is_official
          AND fixture.kickoff_at < %s
        ORDER BY fixture.kickoff_at DESC, fixture.id DESC LIMIT 5
        """,
        (team_id, as_of),
    ).fetchall()
    history: list[HistoricalFixture] = []
    for (
        fixture_id,
        kickoff_at,
        competition_name,
        home_id,
        away_id,
        home_name,
        away_name,
        home_score,
        away_score,
    ) in rows:
        is_home = home_id == team_id
        history.append(
            HistoricalFixture(
                fixture_id=fixture_id,
                kickoff_at=kickoff_at,
                competition_name=competition_name,
                opponent_id=away_id if is_home else home_id,
                opponent_name=away_name if is_home else home_name,
                venue="HOME" if is_home else "AWAY",
                goals_for=home_score if is_home else away_score,
                goals_against=away_score if is_home else home_score,
            )
        )
    return tuple(history)


def next_three_local(
    connection: psycopg.Connection[Any], *, team_id: UUID, as_of: datetime
) -> tuple[HistoricalFixture, ...]:
    """Return next scheduled official cross-competition fixtures from canonical DB only."""

    as_of = _require_aware(as_of)
    rows = connection.execute(
        """
        SELECT fixture.id, fixture.kickoff_at, competition.canonical_name,
               fixture.home_team_id, fixture.away_team_id, home.canonical_name, away.canonical_name
        FROM fixtures AS fixture
        JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
        JOIN competitions AS competition ON competition.id = season.competition_id
        JOIN teams AS home ON home.id = fixture.home_team_id
        JOIN teams AS away ON away.id = fixture.away_team_id
        WHERE %s IN (fixture.home_team_id, fixture.away_team_id)
          AND fixture.fixture_status = 'SCHEDULED' AND competition.is_official
          AND fixture.kickoff_at >= %s
        ORDER BY fixture.kickoff_at ASC, fixture.id ASC LIMIT 3
        """,
        (team_id, as_of),
    ).fetchall()
    return tuple(
        HistoricalFixture(
            fixture_id=fixture_id,
            kickoff_at=kickoff_at,
            competition_name=competition_name,
            opponent_id=away_id if home_id == team_id else home_id,
            opponent_name=away_name if home_id == team_id else home_name,
            venue="HOME" if home_id == team_id else "AWAY",
            goals_for=None,
            goals_against=None,
        )
        for fixture_id, kickoff_at, competition_name, home_id, away_id, home_name, away_name in rows
    )
