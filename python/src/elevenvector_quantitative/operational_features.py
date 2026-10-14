"""Bounded exact M4 replay for an operational fixture, never a research export.

The closed opponent component plus the fixture competition preserves M4's
chronological Elo/process dependencies. An incomplete component is rejected,
never truncated or relabelled as missing history. All M4 mathematics is reused.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row

from .features import CutoffSafeEvidenceStore, FeatureEngine, FixtureEvidence, _content_hash

POLICY_VERSION = "operational-feature-read-v1.0.0"
MAX_MATCHES = 512
MAX_TEAMS = 128
MAX_ROUNDS = 16
MAX_STATISTICS = 2048


class EvidenceBoundExceeded(ValueError):
    pass


class OperationalEvidence(CutoffSafeEvidenceStore):
    def __init__(self, connection):
        super().__init__(connection)
        self.components = {}
        self.statistics = {}

    def fixture(self, fixture_id: UUID) -> dict[str, Any]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT f.id,f.kickoff_at,f.competition_season_id,f.home_team_id,
                          f.away_team_id,f.stage_label,c.id AS competition_id,c.competition_type
                   FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
                   JOIN competitions c ON c.id=s.competition_id WHERE f.id=%s LIMIT 1""",
                (fixture_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise ValueError("UNKNOWN_CANONICAL_FIXTURE")
        self.target = row
        return row

    def completed_matches(self, cutoff: datetime) -> tuple[FixtureEvidence, ...]:
        teams = {self.target["home_team_id"], self.target["away_team_id"]}
        key = (cutoff, self.target["competition_id"])
        cached = self.components.get(key)
        # Reuse only a fully closed component containing both target teams and
        # the complete target competition, at the exact same evidence cutoff.
        if cached is not None and teams <= cached[0]:
            budget = getattr(self.connection, "football_budget", None)
            if budget is not None:
                budget["local_cache_hits"] += 1
            return cached[1]
        frontier = set(teams)
        matches: dict[UUID, FixtureEvidence] = {}
        for depth in range(MAX_ROUNDS):
            if len(teams) > MAX_TEAMS:
                raise EvidenceBoundExceeded("EVIDENCE_COMPONENT_TEAM_BOUND")
            with self.connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """SELECT f.id AS fixture_id,f.kickoff_at,s.competition_id,
                              f.competition_season_id,c.competition_type,f.stage_label,
                              f.home_team_id,f.away_team_id,r.home_score,r.away_score,
                              r.observed_at,coalesce(a.model_available_at,r.observed_at)
                                AS model_available_at,
                              coalesce(a.availability_basis,'OBSERVED_AT_FALLBACK')
                                AS availability_basis
                       FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
                       JOIN competitions c ON c.id=s.competition_id
                       JOIN fixture_results r ON r.fixture_id=f.id
                       LEFT JOIN historical_evidence_availability a
                         ON a.source_domain='RESULT' AND a.source_record_id=r.id
                       WHERE c.is_official AND f.fixture_status='COMPLETED'
                         AND f.kickoff_at<%s AND r.result_finality='FINAL'
                         AND (f.home_team_id=ANY(%s) OR f.away_team_id=ANY(%s)
                              OR (%s AND s.competition_id=%s))
                         AND NOT(f.id=ANY(%s::uuid[]))
                         AND coalesce(a.model_available_at,r.observed_at)<=%s
                         AND NOT EXISTS (
                           SELECT 1 FROM fixture_results newer
                           LEFT JOIN historical_evidence_availability na
                             ON na.source_domain='RESULT' AND na.source_record_id=newer.id
                           WHERE newer.supersedes_result_id=r.id
                             AND coalesce(na.model_available_at,newer.observed_at)<=%s)
                       ORDER BY f.kickoff_at,f.id,r.id LIMIT 513""",
                    (
                        cutoff,
                        list(frontier),
                        list(frontier),
                        depth == 0,
                        self.target["competition_id"],
                        list(matches),
                        cutoff,
                        cutoff,
                    ),
                )
                rows = cursor.fetchall()
            if len(rows) > MAX_MATCHES:
                raise EvidenceBoundExceeded("EVIDENCE_COMPONENT_RESULT_BOUND")
            grouped: dict[UUID, list[dict[str, Any]]] = {}
            for row in rows:
                grouped.setdefault(row["fixture_id"], []).append(row)
            found: set[UUID] = set()
            for fixture_id, candidates in grouped.items():
                if len(candidates) != 1:
                    continue  # Same unresolved-final conflict rule as canonical M4.
                row = candidates[0]
                matches[fixture_id] = FixtureEvidence(**row)
                found.update((row["home_team_id"], row["away_team_id"]))
            if len(matches) > MAX_MATCHES:
                raise EvidenceBoundExceeded("EVIDENCE_COMPONENT_RESULT_BOUND")
            frontier = found - teams
            teams |= found
            if not frontier:
                result = tuple(sorted(matches.values(), key=lambda r: (r.kickoff_at, r.fixture_id)))
                self.components[key] = (teams, result)
                return result
        raise EvidenceBoundExceeded("EVIDENCE_COMPONENT_DEPTH_BOUND")

    def statistic_values(self, fixture_ids, cutoff):
        if not fixture_ids:
            return {}
        cache_key = (cutoff, tuple(sorted(fixture_ids)))
        if cache_key in self.statistics:
            return self.statistics[cache_key]
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """WITH eligible AS (
                     SELECT t.id,t.fixture_id,t.team_id,t.provider,t.provider_stat_name,
                            t.canonical_stat_key,t.numeric_value,t.methodology_version,
                            t.observed_at,t.created_at,
                            coalesce(a.model_available_at,t.observed_at) AS model_available_at
                     FROM team_match_statistics t LEFT JOIN historical_evidence_availability a
                       ON a.source_domain='TEAM_STATS' AND a.source_record_id=t.id
                     LEFT JOIN process_statistics_observations p ON p.statistic_id=t.id
                     WHERE (p.statistic_id IS NULL OR a.id IS NOT NULL)
                       AND t.fixture_id=ANY(%s) AND t.canonical_stat_key IS NOT NULL
                       AND t.numeric_value IS NOT NULL
                       AND coalesce(a.model_available_at,t.observed_at)<=%s
                   ), latest AS (
                     SELECT DISTINCT ON (fixture_id,team_id,provider,provider_stat_name)
                            id,fixture_id,team_id,provider,provider_stat_name,
                            canonical_stat_key,numeric_value,methodology_version,
                            observed_at,created_at,model_available_at
                     FROM eligible ORDER BY fixture_id,team_id,provider,provider_stat_name,
                       created_at DESC,model_available_at DESC,id DESC
                   ) SELECT coalesce(jsonb_agg(jsonb_build_array(
                              fixture_id,team_id,canonical_stat_key,numeric_value,
                              methodology_version) ORDER BY fixture_id,team_id,
                              canonical_stat_key,model_available_at DESC,id DESC),
                              '[]'::jsonb) AS evidence_rows
                     FROM (SELECT fixture_id,team_id,canonical_stat_key,numeric_value,
                                  methodology_version,model_available_at,id
                           FROM latest ORDER BY fixture_id,team_id,canonical_stat_key,
                             model_available_at DESC,id DESC LIMIT 2049) bounded LIMIT 1""",
                (list(fixture_ids), cutoff),
            )
            # Lossless packing avoids per-row JSON key/framing admission overhead.
            # Retain the overflow sentinel and every provider conflict candidate.
            packed = cursor.fetchone()["evidence_rows"]
            rows = [
                dict(
                    zip(
                        (
                            "fixture_id",
                            "team_id",
                            "canonical_stat_key",
                            "numeric_value",
                            "methodology_version",
                        ),
                        (UUID(r[0]), UUID(r[1]), r[2], r[3], r[4]),
                    )
                )
                for r in packed
            ]
        if len(rows) > MAX_STATISTICS:
            raise EvidenceBoundExceeded("EVIDENCE_STATISTICS_BOUND")
        grouped: dict[tuple, list] = {}
        for row in rows:
            grouped.setdefault(
                (row["fixture_id"], row["team_id"], row["canonical_stat_key"]), []
            ).append(row)
        result = {
            key: (float(values[0]["numeric_value"]), values[0]["methodology_version"])
            for key, values in grouped.items()
            if len({v["methodology_version"] for v in values}) == 1
        }

        self.statistics[cache_key] = result
        return result

    def schedule(self, team_id, fixture_id, kickoff_at, cutoff):
        row = self.connection.execute(
            """SELECT f.kickoff_at FROM fixtures f
               JOIN competition_seasons s ON s.id=f.competition_season_id
               JOIN competitions c ON c.id=s.competition_id
               WHERE %s IN (f.home_team_id,f.away_team_id) AND c.is_official
                 AND f.fixture_status='SCHEDULED' AND f.kickoff_at>%s
                 AND f.created_at<=%s AND f.id<>%s
               ORDER BY f.kickoff_at,f.id LIMIT 1""",
            (team_id, kickoff_at, cutoff, fixture_id),
        ).fetchone()
        return row[0] if row else None


class OperationalFeatureEngine(FeatureEngine):
    def build_snapshot(self, **options):
        snapshot = super().build_snapshot(**options)
        snapshot = replace(
            snapshot,
            provenance_summary={
                **snapshot.provenance_summary,
                "operational_read_policy": POLICY_VERSION,
                "history_scope": "CLOSED_OPPONENT_COMPONENT_AND_COMPLETE_TARGET_COMPETITION",
                "history_truncated": False,
            },
        )
        return replace(snapshot, content_hash=_content_hash(snapshot.content()))


def operational_engine(connection) -> FeatureEngine:
    engine = OperationalFeatureEngine(connection)
    engine.evidence = OperationalEvidence(connection)
    return engine
