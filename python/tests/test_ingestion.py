from __future__ import annotations

import json
from pathlib import Path

from elevenvector_quantitative.ingestion import (
    CoverageClass,
    FixtureState,
    IngestionState,
    NormalizedLineup,
    NormalizedLineupPlayer,
    NormalizedPlayerStatistic,
    NormalizedTeamStatistic,
    classify_coverage,
    map_highlightly_fixture_state,
    normalize_highlightly_box_score,
    normalize_highlightly_lineups,
    normalize_highlightly_result,
    normalize_highlightly_statistics,
    parse_numeric,
)

FIXTURES = Path(__file__).parent / "fixtures"


def historical_fixture() -> dict[str, object]:
    return json.loads((FIXTURES / "highlightly_historical_completed.json").read_text())


def test_fixture_state_mapping_is_central_and_unknown_is_honest() -> None:
    assert map_highlightly_fixture_state("Finished") is FixtureState.COMPLETED
    assert map_highlightly_fixture_state("Not started") is FixtureState.SCHEDULED
    assert map_highlightly_fixture_state("Postponed") is FixtureState.POSTPONED
    assert map_highlightly_fixture_state("provider-new-state") is FixtureState.UNKNOWN
    result = normalize_highlightly_result(historical_fixture()["match"])
    assert result.state is FixtureState.COMPLETED
    assert (result.home_score, result.away_score) == (2, 1)


def test_result_normalization_supports_highlightly_list_score_shape() -> None:
    result = normalize_highlightly_result(
        {
            "id": 1341291669,
            "state": {"description": "Finished", "score": {"current": "3 - 1"}},
            "homeTeam": {"id": 1, "name": "Energie Cottbus"},
            "awayTeam": {"id": 2, "name": "Hannover 96"},
        }
    )
    assert result.state is FixtureState.COMPLETED
    assert (result.home_score, result.away_score) == (3, 1)


def test_statistics_normalization_preserves_missingness_and_methodology_boundary() -> None:
    payload = historical_fixture()
    statistics = normalize_highlightly_statistics(payload["statistics"])
    expected_goals = next(
        stat for stat in statistics if stat.provider_stat_name == "Expected Goals"
    )
    unavailable = next(stat for stat in statistics if stat.provider_stat_name == "Fouls")

    assert expected_goals.canonical_stat_key == "expected_goals"
    assert expected_goals.numeric_value == 1.4
    assert unavailable.numeric_value is None
    assert parse_numeric("55%") == 55.0
    assert parse_numeric("N/A") is None


def test_actual_highlightly_pass_and_tackle_names_use_exact_safe_semantics() -> None:
    payload = [
        {
            "team": {"id": "home"},
            "statistics": [
                {"displayName": "Total passes", "value": 400},
                {"displayName": "Successful passes", "value": 320},
                {"displayName": "Failed passes", "value": 80},
                {"displayName": "Tackles", "value": 18},
                {"displayName": "Successful Tackles", "value": 11},
                {"displayName": "Dangerous attacks", "value": 42},
                {"displayName": "Total pass", "value": 400},
            ],
        }
    ]
    by_name = {item.provider_stat_name: item for item in normalize_highlightly_statistics(payload)}

    assert by_name["Total passes"].canonical_stat_key == "passes_total"
    assert by_name["Successful passes"].canonical_stat_key == "passes_successful"
    assert by_name["Failed passes"].canonical_stat_key == "passes_failed"
    assert by_name["Tackles"].canonical_stat_key == "tackles_total"
    assert by_name["Successful Tackles"].canonical_stat_key == "tackles_successful"
    assert by_name["Dangerous attacks"].canonical_stat_key is None
    assert by_name["Total pass"].canonical_stat_key is None


def test_lineup_and_player_box_normalizers_flatten_tactical_rows() -> None:
    payload = historical_fixture()
    lineups = normalize_highlightly_lineups(payload["lineups"])
    box = normalize_highlightly_box_score(payload["boxScore"])

    assert len(lineups) == 2
    assert lineups[0].players[0].is_starter is True
    assert lineups[0].players[0].tactical_row == 0
    assert lineups[0].players[1].is_starter is False
    assert box[0].minutes_played == 90
    assert box[0].metrics["expectedGoalsPrevented"] == 0.3


def test_coverage_class_uses_critical_features_not_stat_count_alone() -> None:
    rich_stats = (
        NormalizedTeamStatistic("home", "Expected Goals", "expected_goals", 1.0, "1"),
        NormalizedTeamStatistic("home", "Expected Assists", "expected_assists", 1.0, "1"),
        NormalizedTeamStatistic("home", "Big Chances Created", "big_chances_created", 1.0, "1"),
        NormalizedTeamStatistic("home", "Key Passes", "key_passes", 1.0, "1"),
        NormalizedTeamStatistic("home", "Possession", "possession", 1.0, "1"),
        NormalizedTeamStatistic("home", "Shots On Target", "shots_on_target", 1.0, "1"),
        NormalizedTeamStatistic("home", "Corners", "corners", 1.0, "1"),
        NormalizedTeamStatistic("home", "Fouls", "fouls", 1.0, "1"),
    )
    lineups = tuple(
        NormalizedLineup(
            side,
            "4-3-3",
            IngestionState.COMPLETE,
            tuple(
                NormalizedLineupPlayer(f"{side}-{index}", str(index), None, None, True, 0, index)
                for index in range(11)
            ),
        )
        for side in ("home", "away")
    )
    player_box = (NormalizedPlayerStatistic("home", "h1", "H", 90, None, True, False, None, {}),)

    assert classify_coverage(rich_stats, lineups, player_box) is CoverageClass.A_RICH
    no_advanced = tuple(
        stat for stat in rich_stats if stat.canonical_stat_key != "expected_assists"
    )
    assert classify_coverage(no_advanced, lineups, player_box) is CoverageClass.B_BROAD
