"""M14.5 finite cardinality; label/value/identity semantics stay unchanged."""

from copy import deepcopy

import pytest

from elevenvector_quantitative.process_statistics import validate_statistics
from elevenvector_quantitative.statistics_contract import MAX_STATISTICS_PER_TEAM


def statistics_body(count):
    return [
        {
            "team": {"id": team},
            "statistics": [
                {"displayName": "Shots on target", "value": 5},
                {"displayName": "Possession", "value": 0.52},
                {"displayName": "Key Passes", "value": 9},
                *[{"displayName": f"Additional {i}", "value": i} for i in range(count - 3)],
            ],
        }
        for team in ("home", "away")
    ]


@pytest.mark.parametrize("count", [32, 38, 39, 40, MAX_STATISTICS_PER_TEAM])
def test_valid_bounded_statistics_cardinality(count):
    body = statistics_body(count)
    state, coverage = validate_statistics(body, {"home": 1, "away": 2})
    assert state == "COMPLETE"
    assert coverage == {
        team: ["key_passes", "possession", "shots_on_target"] for team in ("home", "away")
    }
    assert all(len(row["statistics"]) == count for row in body)


def test_oversized_statistics_rejected_without_truncation():
    body = statistics_body(MAX_STATISTICS_PER_TEAM + 1)
    original = deepcopy(body)
    assert validate_statistics(body, {"home": 1, "away": 2}) == ("INVALID_SCHEMA", {})
    assert body == original


@pytest.mark.parametrize(
    "mutation",
    [
        "unmapped_team",
        "duplicate_team",
        "one_team",
        "boolean",
        "object",
        "empty_label",
        "bad_label",
    ],
)
def test_rich_statistics_preserves_validation(mutation):
    body = statistics_body(40)
    if mutation == "unmapped_team":
        body[0]["team"]["id"] = "unknown"
    elif mutation == "duplicate_team":
        body[1]["team"]["id"] = "home"
    elif mutation == "one_team":
        body.pop()
    elif mutation in {"boolean", "object"}:
        body[0]["statistics"][0]["value"] = True if mutation == "boolean" else {}
    else:
        body[0]["statistics"][0]["displayName"] = " " if mutation == "empty_label" else 1
    assert validate_statistics(body, {"home": 1, "away": 2}) == ("INVALID_SCHEMA", {})


def test_rich_partial_preserves_missing_values():
    body = statistics_body(40)
    for row in body:
        row["statistics"][2]["value"] = None
    state, coverage = validate_statistics(body, {"home": 1, "away": 2})
    assert state == "PARTIAL"
    assert all(fields == ["possession", "shots_on_target"] for fields in coverage.values())
