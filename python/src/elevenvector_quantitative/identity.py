"""Deterministic, conflict-first canonical identity resolution primitives."""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from uuid import UUID


class ProviderEntityType(StrEnum):
    COMPETITION = "COMPETITION"
    COMPETITION_SEASON = "COMPETITION_SEASON"
    TEAM = "TEAM"
    FIXTURE = "FIXTURE"


class IdentityResolutionState(StrEnum):
    VERIFIED = "VERIFIED"
    AUTO_HIGH_CONFIDENCE = "AUTO_HIGH_CONFIDENCE"
    AUTO_PROVISIONAL = "AUTO_PROVISIONAL"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    UNRESOLVED = "UNRESOLVED"
    CONFLICTED = "CONFLICTED"


class TeamClass(StrEnum):
    SENIOR_MEN = "SENIOR_MEN"
    WOMEN = "WOMEN"
    RESERVE = "RESERVE"
    YOUTH = "YOUTH"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ProviderMappingCandidate:
    provider: str
    entity_type: ProviderEntityType
    provider_entity_id: str
    state: IdentityResolutionState
    canonical_entity_id: UUID | None
    active: bool = True


@dataclass(frozen=True)
class TeamIdentityCandidate:
    team_id: UUID
    canonical_name: str
    team_class: TeamClass
    country_code: str | None


@dataclass(frozen=True)
class FixtureCompositeCandidate:
    fixture_id: UUID
    competition_season_id: UUID
    home_team_id: UUID
    away_team_id: UUID
    kickoff_at: datetime


@dataclass(frozen=True)
class IdentityResolution:
    state: IdentityResolutionState
    canonical_entity_id: UUID | None
    reason: str
    candidate_ids: tuple[UUID, ...] = ()


def repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def fixture_kickoff_tolerance() -> timedelta:
    """Read the versioned M1 policy instead of embedding a tolerance in code."""

    policy_path = repository_root() / "packages" / "contracts" / "identity-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    return timedelta(minutes=policy["fixture_kickoff_tolerance_minutes"])


def canonical_name_key(value: str) -> str:
    """Normalize only harmless presentation differences for candidate discovery."""

    decomposed = unicodedata.normalize("NFKD", value)
    unaccented = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return "".join(character for character in unaccented.casefold() if character.isalnum())


def resolve_provider_mapping(
    candidates: tuple[ProviderMappingCandidate, ...],
) -> IdentityResolution:
    """Resolve existing mappings; conflicting evidence never becomes a guess."""

    active = tuple(candidate for candidate in candidates if candidate.active)
    if not active:
        return IdentityResolution(IdentityResolutionState.UNRESOLVED, None, "no active mapping")

    target_ids = {
        candidate.canonical_entity_id for candidate in active if candidate.canonical_entity_id
    }
    has_explicit_conflict = any(
        candidate.state is IdentityResolutionState.CONFLICTED for candidate in active
    )
    if has_explicit_conflict or len(target_ids) > 1:
        return IdentityResolution(
            IdentityResolutionState.CONFLICTED,
            None,
            "active mappings disagree",
            tuple(sorted(target_ids, key=str)),
        )

    if len(target_ids) == 1:
        target_id = next(iter(target_ids))
        state = (
            IdentityResolutionState.VERIFIED
            if any(candidate.state is IdentityResolutionState.VERIFIED for candidate in active)
            else active[0].state
        )
        return IdentityResolution(state, target_id, "existing active mapping", (target_id,))

    return IdentityResolution(active[0].state, None, "active mapping has no canonical target")


def exact_team_name_candidates(
    provider_name: str,
    candidates: tuple[TeamIdentityCandidate, ...],
    country_code: str | None = None,
) -> tuple[TeamIdentityCandidate, ...]:
    """Return discovery candidates only; callers must not silently merge them."""

    key = canonical_name_key(provider_name)
    return tuple(
        candidate
        for candidate in candidates
        if canonical_name_key(candidate.canonical_name) == key
        and (country_code is None or candidate.country_code == country_code)
    )


def resolve_exact_team_name(
    provider_name: str,
    candidates: tuple[TeamIdentityCandidate, ...],
    country_code: str | None = None,
) -> IdentityResolution:
    matches = exact_team_name_candidates(provider_name, candidates, country_code)
    if not matches:
        return IdentityResolution(
            IdentityResolutionState.UNRESOLVED, None, "no exact alias candidate"
        )
    if len(matches) > 1:
        return IdentityResolution(
            IdentityResolutionState.REVIEW_REQUIRED,
            None,
            "exact name is ambiguous across canonical teams",
            tuple(candidate.team_id for candidate in matches),
        )
    match = matches[0]
    return IdentityResolution(
        IdentityResolutionState.AUTO_PROVISIONAL,
        match.team_id,
        "single exact alias candidate requires later verification",
        (match.team_id,),
    )


def fixture_composite_candidates(
    competition_season_id: UUID,
    home_team_id: UUID,
    away_team_id: UUID,
    kickoff_at: datetime,
    candidates: tuple[FixtureCompositeCandidate, ...],
    tolerance: timedelta | None = None,
) -> tuple[FixtureCompositeCandidate, ...]:
    """Match oriented fixture candidates only inside the versioned drift window."""

    active_tolerance = fixture_kickoff_tolerance() if tolerance is None else tolerance
    return tuple(
        candidate
        for candidate in candidates
        if candidate.competition_season_id == competition_season_id
        and candidate.home_team_id == home_team_id
        and candidate.away_team_id == away_team_id
        and abs(candidate.kickoff_at - kickoff_at) <= active_tolerance
    )


def resolve_fixture_composite(
    competition_season_id: UUID,
    home_team_id: UUID,
    away_team_id: UUID,
    kickoff_at: datetime,
    candidates: tuple[FixtureCompositeCandidate, ...],
    tolerance: timedelta | None = None,
) -> IdentityResolution:
    matches = fixture_composite_candidates(
        competition_season_id, home_team_id, away_team_id, kickoff_at, candidates, tolerance
    )
    if not matches:
        return IdentityResolution(IdentityResolutionState.UNRESOLVED, None, "no fixture composite")
    if len(matches) > 1:
        return IdentityResolution(
            IdentityResolutionState.REVIEW_REQUIRED,
            None,
            "fixture composite is ambiguous",
            tuple(candidate.fixture_id for candidate in matches),
        )
    match = matches[0]
    return IdentityResolution(
        IdentityResolutionState.AUTO_PROVISIONAL,
        match.fixture_id,
        "oriented fixture composite within configured tolerance",
        (match.fixture_id,),
    )
