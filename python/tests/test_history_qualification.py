from dataclasses import replace
from datetime import UTC, datetime

import pytest

from elevenvector_quantitative.history_qualification import (
    RetainedPageEvidence,
    qualified_seasons,
    qualify_history_page,
    rank_history_pages,
    season_membership,
    shared_page_fingerprint,
)

NOW = datetime(2032, 9, 1, tzinfo=UTC)
QUERY = {"leagueId": "never-named-competition", "season": 2031, "limit": 100, "offset": 200}


def evidence(query=QUERY, **kwargs):
    return replace(
        RetainedPageEvidence(
            shared_page_fingerprint(query),
            "retained-hash",
            NOW,
            100,
            80,
            20,
            80,
            10,
            frozenset({"exact-provider-team"}),
        ),
        **kwargs,
    )


def test_unseen_prior_season_and_offset_are_not_qualified():
    for query in (QUERY, {**QUERY, "season": 2030}, {**QUERY, "offset": 300}):
        q = qualify_history_page(query, evidence=None, as_of=NOW)
        assert q.status == "NOT_QUALIFIED" and q.requests == 0
        assert q.expected_completed_rows is None


def test_exact_retained_mixed_page_is_qualified_for_replay_only():
    q = qualify_history_page(QUERY, evidence=evidence(), as_of=NOW)
    assert q.status == "COMPLETED_HISTORY_QUALIFIED"
    assert q.action == "REPLAY_OWNED" and q.expected_completed_rows == 80 and q.requests == 0


def test_future_only_page_and_consumed_page_never_refetch():
    future = evidence(
        completed_rows=0, not_started_rows=100, governed_completed_rows=0, new_canonical_rows=0
    )
    assert (
        qualify_history_page(QUERY, evidence=future, as_of=NOW).action
        == "SUPPRESS_NO_COMPLETED_HISTORY"
    )
    assert (
        qualify_history_page(QUERY, evidence=evidence(new_canonical_rows=0), as_of=NOW).action
        == "SUPPRESS_ALREADY_CANONICAL"
    )


def test_wrong_fingerprint_and_future_observation_rejected():
    with pytest.raises(ValueError, match="provenance"):
        qualify_history_page({**QUERY, "offset": 0}, evidence=evidence(), as_of=NOW)
    with pytest.raises(ValueError, match="provenance"):
        qualify_history_page(
            QUERY, evidence=evidence(observed_at=NOW.replace(year=2033)), as_of=NOW
        )


def test_no_team_fanout_or_invented_status_or_range_filter():
    for field in ("homeTeamId", "awayTeamId", "status", "fromDate", "toDate", "sort"):
        with pytest.raises(ValueError):
            shared_page_fingerprint({**QUERY, field: "unapproved"})


def test_seasons_require_competition_specific_completed_evidence():
    assert qualified_seasons(
        available_seasons=[2029, 2030, 2031], completed_by_season={2025: 100, 2030: 20, 2031: 0}
    ) == (2030,)


def test_partial_page_cannot_prove_season_absence():
    assert season_membership("exact-provider-team", evidence()) == "PRESENT"
    assert season_membership("missing", evidence()) == "UNKNOWN_PARTIAL_COVERAGE"


def test_global_benefit_drives_replay_rank():
    first = qualify_history_page(QUERY, evidence=evidence(), as_of=NOW)
    query = {**QUERY, "leagueId": "another-governed-competition"}
    second = qualify_history_page(query, evidence=evidence(query), as_of=NOW)
    assert rank_history_pages(((first, 0, 20), (second, 2, 4)))[0][0] == second


def test_excluded_identity_is_not_replayed_or_reacquired():
    q = qualify_history_page(
        QUERY, evidence=evidence(new_canonical_rows=0, excluded_rows=1), as_of=NOW
    )
    assert q.action == "SUPPRESS_EXCLUDED" and q.requests == 0
    assert rank_history_pages(((q, 5, 10),)) == ()


def test_prior_attempt_without_retained_proof_stays_suppressed():
    q = qualify_history_page(
        QUERY,
        evidence=None,
        as_of=NOW,
        attempted_fingerprints=frozenset({shared_page_fingerprint(QUERY)}),
    )
    assert q.action == "SUPPRESS_PRIOR_ATTEMPT" and q.requests == 0
