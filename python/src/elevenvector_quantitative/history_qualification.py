"""Evidence-led qualification of a bounded shared completed-history page.

A season label or an observed sort order is not proof of an unseen page's
contents. Retained exact-page evidence is replayed before any network work.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .acquisition import AcquisitionRequest

HISTORY_QUALIFICATION_POLICY_VERSION = "completed-history-qualification-v1.0.0"
# These are documented shared /matches query fields, not inferred endpoint features.
SHARED_QUERY_FIELDS = frozenset({"leagueId", "season", "date", "timezone", "limit", "offset"})


@dataclass(frozen=True)
class RetainedPageEvidence:
    fingerprint: str
    response_hash: str
    observed_at: datetime
    row_count: int
    completed_rows: int
    not_started_rows: int
    governed_completed_rows: int
    new_canonical_rows: int
    target_membership_ids: frozenset[str] = frozenset()
    # Incomplete pages establish presence, never absence from an entire season.
    season_membership_exhaustive: bool = False
    excluded_rows: int = 0


@dataclass(frozen=True)
class HistoryQualification:
    fingerprint: str
    status: str
    action: str
    expected_completed_rows: int | None
    new_canonical_rows: int | None
    confidence: str
    reason: str
    requests: int
    policy_version: str = HISTORY_QUALIFICATION_POLICY_VERSION


def shared_page_fingerprint(query: Mapping[str, Any]) -> str:
    if set(query) - SHARED_QUERY_FIELDS or not ({"leagueId", "date"} & set(query)):
        raise ValueError("only documented shared match-page filters are allowed")
    limit, offset = query.get("limit"), query.get("offset")
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise ValueError("explicit positive page bound and nonnegative offset required")
    if "season" in query and (type(query["season"]) is not int or query["season"] <= 0):
        raise ValueError("invalid provider season label")
    return AcquisitionRequest(
        provider="highlightly",
        operation="matches",
        base_url="https://soccer.highlightly.net",
        path="/matches",
        query=query,
    ).fingerprint()


def qualify_history_page(
    query: Mapping[str, Any],
    *,
    evidence: RetainedPageEvidence | None,
    as_of: datetime,
    attempted_fingerprints: frozenset[str] = frozenset(),
) -> HistoryQualification:
    fingerprint = shared_page_fingerprint(query)
    if as_of.tzinfo is None:
        raise ValueError("qualification timestamp must be aware")
    if evidence is None:
        attempted = fingerprint in attempted_fingerprints
        return HistoryQualification(
            fingerprint,
            "NOT_QUALIFIED",
            "SUPPRESS_PRIOR_ATTEMPT" if attempted else "BLOCK_UNKNOWN_STATUS",
            None,
            None,
            "UNPROVEN",
            "No exact retained completed-page proof; season/order extrapolation "
            "cannot authorize an unseen page",
            0,
        )
    if (
        evidence.fingerprint != fingerprint
        or not evidence.response_hash
        or evidence.observed_at.tzinfo is None
        or evidence.observed_at > as_of
    ):
        raise ValueError("retained page provenance mismatch")
    counts = (
        evidence.row_count,
        evidence.completed_rows,
        evidence.not_started_rows,
        evidence.governed_completed_rows,
        evidence.new_canonical_rows,
        evidence.excluded_rows,
    )
    if (
        any(type(n) is not int or n < 0 for n in counts)
        or evidence.row_count > query["limit"]
        or evidence.completed_rows + evidence.not_started_rows > evidence.row_count
        or evidence.governed_completed_rows > evidence.completed_rows
        or evidence.new_canonical_rows + evidence.excluded_rows > evidence.governed_completed_rows
    ):
        raise ValueError("invalid retained page counts")
    if not evidence.governed_completed_rows:
        return HistoryQualification(
            fingerprint,
            "NOT_QUALIFIED",
            "SUPPRESS_NO_COMPLETED_HISTORY",
            0,
            0,
            "EXACT_RETAINED_PAGE",
            "No retained completed results in governed scope",
            0,
        )
    return HistoryQualification(
        fingerprint,
        "COMPLETED_HISTORY_QUALIFIED",
        (
            "REPLAY_OWNED"
            if evidence.new_canonical_rows
            else "SUPPRESS_EXCLUDED"
            if evidence.excluded_rows
            else "SUPPRESS_ALREADY_CANONICAL"
        ),
        evidence.governed_completed_rows,
        evidence.new_canonical_rows,
        "EXACT_RETAINED_PAGE",
        "Replay known completed evidence; this proof does not predict "
        "unseen rows, another offset, another season, or refresh contents",
        0,
    )


def qualified_seasons(
    *, available_seasons: Sequence[int], completed_by_season: Mapping[int, int]
) -> tuple[int, ...]:
    """Return proven seasons in descending order, without assuming year semantics."""
    return tuple(
        sorted(
            (s for s in set(available_seasons) if completed_by_season.get(s, 0) > 0), reverse=True
        )
    )


def season_membership(team_id: str, evidence: RetainedPageEvidence) -> str:
    if team_id in evidence.target_membership_ids:
        return "PRESENT"
    return "ABSENT" if evidence.season_membership_exhaustive else "UNKNOWN_PARTIAL_COVERAGE"


def rank_history_pages(pages: Sequence[tuple[HistoryQualification, int, int]]):
    """Rank proven replay by global benefit first; diagnostic benefit never drives rank.

    Tuple fields are qualification, global newly forecastable ceiling, all
    globally benefited teams. Unqualified/consumed pages cannot become live work.
    """
    return tuple(
        sorted(
            (p for p in pages if p[0].action == "REPLAY_OWNED"),
            key=lambda p: (-p[1], -p[2], -(p[0].new_canonical_rows or 0), p[0].fingerprint),
        )
    )
