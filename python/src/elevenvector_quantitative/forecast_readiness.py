"""Compact feature-time evidence facts; no history reads, inference or acquisition."""

from __future__ import annotations

from typing import Any

POLICY_VERSION = "forecast-readiness-v1.0.0"
CORE = ("team.attack_state", "team.defence_state")
PRIORS = (
    "competition.goal_rate_home",
    "competition.goal_rate_away",
    "competition.home_advantage_log",
)


def feature_facts(content: dict[str, Any]) -> dict[str, Any]:
    features = content["features"]
    return {
        "home_history_count": features.get("home", {})
        .get("team.elo_state", {})
        .get("sample_count"),
        "away_history_count": features.get("away", {})
        .get("team.elo_state", {})
        .get("sample_count"),
        "core_ready": all(
            features.get(side, {}).get(key, {}).get("value") is not None
            for side in ("home", "away")
            for key in CORE
        ),
        "priors_ready": all(
            features.get("competition", {}).get(key, {}).get("value") is not None for key in PRIORS
        ),
    }


def persist_readiness(connection: Any, content: dict[str, Any], feature_hash: str) -> None:
    """Called in the feature transaction, or by a verified immutable local replay."""
    facts = feature_facts(content)
    connection.execute(
        """INSERT INTO fixture_feature_readiness (
            fixture_id, kickoff_at, competition_id, home_team_id, away_team_id,
            prediction_stage, evidence_cutoff, feature_hash, source_snapshot_hash,
            policy_version, data_class, home_history_count, away_history_count,
            core_ready, priors_ready
        ) SELECT f.id, f.kickoff_at, s.competition_id, f.home_team_id, f.away_team_id,
                 %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
          FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
          WHERE f.id=%s AND %s::timestamptz<f.kickoff_at
            AND %s::timestamptz<=CURRENT_TIMESTAMP
          ON CONFLICT (fixture_id, prediction_stage, feature_hash, kickoff_at) DO NOTHING""",
        (
            content["prediction_stage"],
            content["prediction_timestamp"],
            feature_hash,
            content["provenance_summary"].get("research_snapshot_fingerprint"),
            POLICY_VERSION,
            content["data_class"],
            facts["home_history_count"],
            facts["away_history_count"],
            facts["core_ready"],
            facts["priors_ready"],
            content["fixture_id"],
            content["prediction_timestamp"],
            content["prediction_timestamp"],
        ),
    )
