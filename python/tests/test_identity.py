from datetime import UTC, datetime, timedelta
from uuid import uuid4

from elevenvector_quantitative.identity import (
    FixtureCompositeCandidate,
    IdentityResolutionState,
    ProviderEntityType,
    ProviderMappingCandidate,
    TeamClass,
    TeamIdentityCandidate,
    fixture_kickoff_tolerance,
    resolve_exact_team_name,
    resolve_fixture_composite,
    resolve_provider_mapping,
)


def test_verified_provider_mapping_wins_for_one_canonical_target() -> None:
    team_id = uuid4()

    resolution = resolve_provider_mapping(
        (
            ProviderMappingCandidate(
                "provider",
                ProviderEntityType.TEAM,
                "team-1",
                IdentityResolutionState.VERIFIED,
                team_id,
            ),
        )
    )

    assert resolution.state is IdentityResolutionState.VERIFIED
    assert resolution.canonical_entity_id == team_id


def test_conflicting_provider_mapping_stays_conflicted() -> None:
    resolution = resolve_provider_mapping(
        (
            ProviderMappingCandidate(
                "provider",
                ProviderEntityType.TEAM,
                "team-1",
                IdentityResolutionState.VERIFIED,
                uuid4(),
            ),
            ProviderMappingCandidate(
                "provider",
                ProviderEntityType.TEAM,
                "team-1",
                IdentityResolutionState.VERIFIED,
                uuid4(),
            ),
        )
    )

    assert resolution.state is IdentityResolutionState.CONFLICTED
    assert resolution.canonical_entity_id is None


def test_expired_provider_mapping_does_not_masquerade_as_verified() -> None:
    resolution = resolve_provider_mapping(
        (
            ProviderMappingCandidate(
                "provider",
                ProviderEntityType.TEAM,
                "team-1",
                IdentityResolutionState.VERIFIED,
                uuid4(),
                active=False,
            ),
        )
    )

    assert resolution.state is IdentityResolutionState.UNRESOLVED
    assert resolution.canonical_entity_id is None


def test_similarly_named_team_classes_require_review() -> None:
    candidates = (
        TeamIdentityCandidate(uuid4(), "Harbor FC", TeamClass.SENIOR_MEN, "GB"),
        TeamIdentityCandidate(uuid4(), "Harbor FC", TeamClass.WOMEN, "GB"),
        TeamIdentityCandidate(uuid4(), "Harbor FC Reserves", TeamClass.RESERVE, "GB"),
        TeamIdentityCandidate(uuid4(), "Harbor FC U21", TeamClass.YOUTH, "GB"),
    )

    resolution = resolve_exact_team_name("Harbor F.C.", candidates, "GB")

    assert resolution.state is IdentityResolutionState.REVIEW_REQUIRED
    assert len(resolution.candidate_ids) == 2
    assert candidates[2].team_id not in resolution.candidate_ids
    assert candidates[3].team_id not in resolution.candidate_ids


def test_fixture_composite_preserves_orientation_and_reschedule_boundary() -> None:
    season_id, home_id, away_id, fixture_id = (uuid4() for _ in range(4))
    kickoff = datetime(2026, 8, 11, 15, tzinfo=UTC)
    candidates = (FixtureCompositeCandidate(fixture_id, season_id, home_id, away_id, kickoff),)

    within_tolerance = resolve_fixture_composite(
        season_id, home_id, away_id, kickoff + timedelta(minutes=15), candidates
    )
    reversed_teams = resolve_fixture_composite(season_id, away_id, home_id, kickoff, candidates)
    material_shift = resolve_fixture_composite(
        season_id, home_id, away_id, kickoff + timedelta(minutes=16), candidates
    )

    assert fixture_kickoff_tolerance() == timedelta(minutes=15)
    assert within_tolerance.state is IdentityResolutionState.AUTO_PROVISIONAL
    assert reversed_teams.state is IdentityResolutionState.UNRESOLVED
    assert material_shift.state is IdentityResolutionState.UNRESOLVED
