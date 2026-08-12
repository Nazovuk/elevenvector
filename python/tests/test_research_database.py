from __future__ import annotations

import math
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from elevenvector_quantitative.goal_model import infer_goal_model
from elevenvector_quantitative.research import ResearchDatasetBuilder, ResearchStatus

pytestmark = pytest.mark.database
DatabaseConnection = psycopg.Connection[tuple[object, ...]]


@pytest.fixture()
def connection() -> DatabaseConnection:
    database_url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not database_url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(database_url) as database_connection:
        yield database_connection


def test_m6_reconstructs_cutoff_safe_m4_samples_and_runs_m5_locally(
    connection: DatabaseConnection,
) -> None:
    competition_id = connection.execute(
        """
        INSERT INTO competitions (canonical_name, association_code, competition_type)
        VALUES (%s, 'GB', 'DOMESTIC_LEAGUE') RETURNING id
        """,
        (f"M6 Research League {uuid4()}",),
    ).fetchone()[0]
    season_id = connection.execute(
        """
        INSERT INTO competition_seasons (competition_id, season_label)
        VALUES (%s, '2024-25') RETURNING id
        """,
        (competition_id,),
    ).fetchone()[0]
    teams = [
        connection.execute(
            """
            INSERT INTO teams (canonical_name, country_code, team_class)
            VALUES (%s, 'GB', 'SENIOR_MEN') RETURNING id
            """,
            (f"M6 Team {index} {uuid4()}",),
        ).fetchone()[0]
        for index in range(4)
    ]
    fixtures: list[object] = []
    original_results: list[object] = []
    start = datetime(2024, 1, 1, 15, tzinfo=UTC)
    for index in range(12):
        kickoff = start + timedelta(days=index)
        fixture_id = connection.execute(
            """
            INSERT INTO fixtures (
                competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status
            ) VALUES (%s, %s, %s, %s, 'COMPLETED') RETURNING id
            """,
            (season_id, teams[index % 4], teams[(index + 1) % 4], kickoff),
        ).fetchone()[0]
        fixtures.append(fixture_id)
        home_score = 1 if index == 0 else 2 + (index % 2)
        away_score = 1
        result_id = connection.execute(
            """
            INSERT INTO fixture_results (
                fixture_id, home_score, away_score, result_finality, provider,
                provider_fixture_id, observed_at, normalizer_version, content_hash
            ) VALUES (%s, %s, %s, 'FINAL', 'm6-local-fixture', %s, %s,
                      'm6-test-v1', %s) RETURNING id
            """,
            (
                fixture_id,
                home_score,
                away_score,
                f"m6-{fixture_id}",
                kickoff + timedelta(hours=2),
                f"m6-hash-{fixture_id}",
            ),
        ).fetchone()[0]
        original_results.append(result_id)
    # This correction becomes current truth, but was unavailable to every
    # historical prediction cutoff in the test cohort.
    connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider,
            provider_fixture_id, observed_at, normalizer_version, content_hash,
            supersedes_result_id
        ) VALUES (%s, 9, 0, 'FINAL', 'm6-local-fixture', 'late-correction',
                  %s, 'm6-test-v1', 'late-correction-hash', %s)
        """,
        (fixtures[0], start + timedelta(days=30), original_results[0]),
    )
    connection.commit()
    provider_request_count = connection.execute(
        "SELECT count(*) FROM provider_requests"
    ).fetchone()[0]

    builder = ResearchDatasetBuilder(connection)
    first = builder.build(competition_id=competition_id)
    connection.commit()
    snapshot_count = connection.execute(
        "SELECT count(*) FROM feature_snapshots WHERE fixture_id = ANY(%s)", (fixtures,)
    ).fetchone()[0]
    second = builder.build(competition_id=competition_id)
    connection.commit()

    assert len(first) == 12
    assert [value.feature_snapshot_hash for value in first] == [
        value.feature_snapshot_hash for value in second
    ]
    assert (
        connection.execute(
            "SELECT count(*) FROM feature_snapshots WHERE fixture_id = ANY(%s)", (fixtures,)
        ).fetchone()[0]
        == snapshot_count
    )
    assert (
        connection.execute("SELECT count(*) FROM provider_requests").fetchone()[0]
        == provider_request_count
    )

    eligible = [value for value in first if value.status is ResearchStatus.OK]
    assert eligible
    prediction = infer_goal_model(eligible[-1].m5_input)
    assert prediction.result is not None
    assert prediction.eligibility.eligible

    middle = first[8]
    stored = connection.execute(
        """
        SELECT provenance_summary, feature_payload
        FROM feature_snapshots WHERE content_hash = %s
        """,
        (middle.feature_snapshot_hash,),
    ).fetchone()
    assert stored[0]["history_fixture_count"] == 8
    assert stored[0]["provider_calls"] == 0
    assert stored[0]["network_calls"] == 0
    home_rate = stored[1]["competition"]["competition.goal_rate_home"]["value"]
    assert home_rate < 4.0
    assert math.isfinite(home_rate)
    # The target is attached after snapshot construction, and its own final
    # score is not present among the eight historical feature fixtures.
    assert middle.target_observed_at > middle.prediction_cutoff
