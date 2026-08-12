from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from elevenvector_quantitative.acquisition import (
    AcquisitionResult,
    AcquisitionStatus,
    CacheState,
    QuotaState,
)
from elevenvector_quantitative.market import (
    CanonicalFixtureIdentity,
    ComparisonScope,
    ComparisonState,
    EvidenceScope,
    Market,
    MarketQuoteObservation,
    MarketService,
    MarketSnapshot,
    Outcome,
    ProviderEventIdentity,
    SourceProvider,
    VerifiedFixtureMapping,
    WilliamHillEvidenceObservation,
    WilliamHillEvidenceState,
    build_market_intelligence,
    normalize_the_odds_api_markets,
    reconcile_provider_event,
)

pytestmark = pytest.mark.database
FIXTURES = Path(__file__).parent / "fixtures"
DatabaseConnection = psycopg.Connection[tuple[object, ...]]


@pytest.fixture()
def connection() -> DatabaseConnection:
    database_url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not database_url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(database_url) as database_connection:
        yield database_connection


def seed_market_fixture(
    connection: DatabaseConnection,
) -> tuple[CanonicalFixtureIdentity, VerifiedFixtureMapping]:
    suffix = str(uuid4())
    provider_event_id = f"toa-event-17-{suffix}"
    competition_id = connection.execute(
        """
        INSERT INTO competitions (canonical_name, association_code, competition_type)
        VALUES (%s, 'GB', 'DOMESTIC_LEAGUE') RETURNING id
        """,
        (f"M8 Market League {suffix}",),
    ).fetchone()[0]
    season_id = connection.execute(
        """
        INSERT INTO competition_seasons (competition_id, season_label)
        VALUES (%s, '2026-27') RETURNING id
        """,
        (competition_id,),
    ).fetchone()[0]
    home_id = connection.execute(
        """
        INSERT INTO teams (canonical_name, team_class)
        VALUES ('Harbor FC', 'SENIOR_MEN') RETURNING id
        """
    ).fetchone()[0]
    away_id = connection.execute(
        """
        INSERT INTO teams (canonical_name, team_class)
        VALUES ('Valley FC', 'SENIOR_MEN') RETURNING id
        """
    ).fetchone()[0]
    kickoff = datetime.now(UTC) + timedelta(hours=8)
    fixture_id = connection.execute(
        """
        INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (season_id, home_id, away_id, kickoff),
    ).fetchone()[0]
    mapping_id = connection.execute(
        """
        INSERT INTO provider_entity_mappings (
            provider, entity_type, provider_entity_id, fixture_id, mapping_state,
            confidence, mapping_version, evidence
        ) VALUES (
            'the_odds_api', 'FIXTURE', %s, %s, 'VERIFIED', 1,
            'provider-mapping-v1.0.0', '{"method":"exact"}'::jsonb
        ) RETURNING id
        """,
        (provider_event_id, fixture_id),
    ).fetchone()[0]
    connection.commit()
    return (
        CanonicalFixtureIdentity(
            fixture_id=fixture_id,
            competition_id=competition_id,
            home_team_id=home_id,
            away_team_id=away_id,
            home_team_name="Harbor FC",
            away_team_name="Valley FC",
            kickoff_at=kickoff,
        ),
        VerifiedFixtureMapping(
            id=mapping_id,
            provider=SourceProvider.THE_ODDS_API,
            provider_event_id=provider_event_id,
            fixture_id=fixture_id,
        ),
    )


def normalized_market(
    fixture: CanonicalFixtureIdentity,
    mapping: VerifiedFixtureMapping,
    *,
    observed_at: datetime,
):
    event = ProviderEventIdentity(
        provider=mapping.provider,
        provider_event_id=mapping.provider_event_id,
        competition_id=fixture.competition_id,
        home_team_id=fixture.home_team_id,
        away_team_id=fixture.away_team_id,
        home_team_name=fixture.home_team_name,
        away_team_name=fixture.away_team_name,
        kickoff_at=fixture.kickoff_at,
    )
    context = reconcile_provider_event(fixture, mapping, event)
    payload = json.loads((FIXTURES / "the_odds_api_markets.json").read_text())
    payload[0]["id"] = mapping.provider_event_id
    result = AcquisitionResult(
        provider="the_odds_api",
        operation="frozen-m8-database-test",
        status=AcquisitionStatus.SUCCESS_DATA,
        payload=payload,
        observed_at=observed_at,
        cache_state=CacheState.HIT,
        fingerprint="frozen-m8-database",
        http_status=None,
        quota=QuotaState(),
        request_units=0,
        provider_request_id=None,
        usage_id=None,
    )
    return context, normalize_the_odds_api_markets(
        result,
        context,
        (Market.MATCH_RESULT_1X2, Market.BTTS, Market.TOTAL_GOALS_2_5),
    )


def test_m8_migration_chain_and_database_guards(connection: DatabaseConnection) -> None:
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    assert {
        "william_hill_evidence_observations",
        "market_quote_observations",
        "market_snapshots",
        "market_intelligence_snapshots",
    } <= tables
    assert connection.execute(
        "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
    ).fetchone() == ("0006_m8_market_intelligence.sql",)
    triggers = {
        row[0]
        for row in connection.execute(
            """
            SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgrelid IN (
                'william_hill_evidence_observations'::regclass,
                'market_quote_observations'::regclass,
                'market_snapshots'::regclass,
                'market_intelligence_snapshots'::regclass
            )
            """
        ).fetchall()
    }
    assert {
        "william_hill_evidence_immutable",
        "market_quote_observations_immutable",
        "market_snapshot_quote_compatibility",
        "market_intelligence_link_compatibility",
    } <= triggers

    fixture, mapping = seed_market_fixture(connection)
    with pytest.raises(errors.CheckViolation):
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO william_hill_evidence_observations (
                    id, evidence_schema_version, fixture_id, evidence_scope, market,
                    evidence_state, reason_code, source_provider, provider_event_id,
                    provider_fixture_mapping_id, explicit_unavailability,
                    reliable_live_evidence, observed_at, retrieved_at, content_hash
                ) VALUES (
                    gen_random_uuid(), 'william-hill-evidence-v1.0.0', %s, 'MARKET', 'BTTS',
                    'WH_UNAVAILABLE', 'CATALOGUE_GAP', 'THE_ODDS_API', %s, %s, FALSE, FALSE,
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, %s
                )
                """,
                (
                    fixture.fixture_id,
                    mapping.provider_event_id,
                    mapping.id,
                    f"invalid-unavailable-{uuid4()}",
                ),
            )


def test_quote_snapshot_and_intelligence_history_is_immutable(
    connection: DatabaseConnection,
) -> None:
    fixture, mapping = seed_market_fixture(connection)
    observed = datetime.now(UTC)
    context, result = normalized_market(fixture, mapping, observed_at=observed)
    service = MarketService(connection)
    for evidence in result.evidence:
        service.persist_evidence(evidence)
        service.persist_evidence(evidence)
    quotes = result.quotes_for(Market.MATCH_RESULT_1X2)
    for quote in quotes:
        service.persist_quote(quote)
    first = service.persist_market_snapshot(
        MarketSnapshot.create(
            fixture=fixture,
            market=Market.MATCH_RESULT_1X2,
            quotes=quotes,
            as_of=observed,
        )
    )
    no_champion = SimpleNamespace(
        availability="NO_CHAMPION",
        reason="INSUFFICIENT_EVIDENCE",
        assignment=None,
    )
    intelligence = service.persist_intelligence(
        build_market_intelligence(
            market_snapshot=first,
            outcome=Outcome.HOME,
            scope=ComparisonScope.PRODUCTION,
            prediction=None,
            production_status=no_champion,
            created_at=observed,
        )
    )
    connection.commit()
    row = connection.execute(
        """
        SELECT comparison_state, probability_source, market_fair_probability,
               offered_decimal_odds, edge, expected_value, prediction_snapshot_id
        FROM market_intelligence_snapshots WHERE id = %s
        """,
        (intelligence.id,),
    ).fetchone()
    assert row[0] == ComparisonState.NO_CHAMPION.value
    assert row[1] == "NONE"
    assert row[2] is not None and row[3] is not None
    assert row[4] is None and row[5] is None and row[6] is None

    original_home = first.quotes[Outcome.HOME]
    new_evidence = WilliamHillEvidenceObservation.create(
        fixture_id=fixture.fixture_id,
        scope=EvidenceScope.MARKET,
        market=Market.MATCH_RESULT_1X2,
        state=WilliamHillEvidenceState.CONFIRMED,
        reason_code="WILLIAM_HILL_PRICE_REFRESH",
        source_provider=mapping.provider,
        provider_event_id=mapping.provider_event_id,
        provider_fixture_mapping_id=mapping.id,
        provider_updated_at=observed + timedelta(minutes=10),
        observed_at=observed + timedelta(minutes=10),
        retrieved_at=observed + timedelta(minutes=10),
    )
    service.persist_evidence(new_evidence)
    refreshed_prices = {Outcome.HOME: 2.2, Outcome.DRAW: 3.2, Outcome.AWAY: 3.7}
    refreshed_quotes = tuple(
        MarketQuoteObservation.create(
            context=context,
            market=Market.MATCH_RESULT_1X2,
            outcome=outcome,
            decimal_odds=price,
            provider_bookmaker_id="williamhill",
            provider_market_key="h2h",
            evidence_observation_id=new_evidence.id,
            provider_updated_at=observed + timedelta(minutes=10),
            observed_at=observed + timedelta(minutes=10),
            retrieved_at=observed + timedelta(minutes=10),
        )
        for outcome, price in refreshed_prices.items()
    )
    for quote in refreshed_quotes:
        service.persist_quote(quote)
    second = service.persist_market_snapshot(
        MarketSnapshot.create(
            fixture=fixture,
            market=Market.MATCH_RESULT_1X2,
            quotes=refreshed_quotes,
            as_of=observed + timedelta(minutes=10),
        )
    )
    new_home = second.quotes[Outcome.HOME]
    connection.commit()
    assert second.id != first.id and new_home.id != original_home.id
    stored_original_odds = connection.execute(
        "SELECT decimal_odds FROM market_quote_observations WHERE id = %s",
        (original_home.id,),
    ).fetchone()[0]
    assert float(stored_original_odds) == pytest.approx(2.1)
    with pytest.raises(errors.RaiseException):
        with connection.transaction():
            connection.execute(
                "UPDATE market_quote_observations SET decimal_odds = 2.3 WHERE id = %s",
                (original_home.id,),
            )
    with pytest.raises(errors.RaiseException):
        with connection.transaction():
            connection.execute(
                "DELETE FROM market_intelligence_snapshots WHERE id = %s",
                (intelligence.id,),
            )


def test_database_rejects_nonverified_mapping_and_wrong_fixture_link(
    connection: DatabaseConnection,
) -> None:
    fixture, mapping = seed_market_fixture(connection)
    assumed = WilliamHillEvidenceObservation.create(
        fixture_id=fixture.fixture_id,
        scope=EvidenceScope.MARKET,
        market=Market.BTTS,
        state=WilliamHillEvidenceState.ASSUMED,
        reason_code="NOT_QUERIED",
        observed_at=datetime.now(UTC),
        retrieved_at=datetime.now(UTC),
    )
    MarketService(connection).persist_evidence(assumed)
    connection.commit()
    assert (
        connection.execute(
            "SELECT count(*) FROM william_hill_evidence_observations WHERE id = %s",
            (assumed.id,),
        ).fetchone()[0]
        == 1
    )

    connection.execute(
        """
        UPDATE provider_entity_mappings
        SET mapping_state = 'REVIEW_REQUIRED', fixture_id = NULL WHERE id = %s
        """,
        (mapping.id,),
    )
    connection.commit()
    confirmed = WilliamHillEvidenceObservation.create(
        fixture_id=fixture.fixture_id,
        scope=EvidenceScope.MARKET,
        market=Market.BTTS,
        state=WilliamHillEvidenceState.CONFIRMED,
        reason_code="MARKET_OBSERVED",
        source_provider=mapping.provider,
        provider_event_id=mapping.provider_event_id,
        provider_fixture_mapping_id=mapping.id,
        observed_at=datetime.now(UTC),
        retrieved_at=datetime.now(UTC),
    )
    with pytest.raises(errors.RaiseException, match="not exact and verified"):
        with connection.transaction():
            MarketService(connection).persist_evidence(confirmed)
