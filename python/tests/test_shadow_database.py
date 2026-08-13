from __future__ import annotations

# ruff: noqa: E501
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_SCHEMA_VERSION,
    DataClass,
    PredictionStage,
)
from elevenvector_quantitative.goal_model import GoalModelVariant
from elevenvector_quantitative.market import (
    CanonicalFixtureIdentity,
    EvidenceQualityState,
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
    reconcile_provider_event,
)
from elevenvector_quantitative.outcome_collection import ProspectiveOutcomeCollector
from elevenvector_quantitative.registry import ArtifactStatus, ModelArtifact, RegistryService
from elevenvector_quantitative.shadow import (
    CaptureOutcome,
    ShadowService,
    ShadowStatus,
    StageSchedulePolicy,
    plan_fixture,
)

pytestmark = pytest.mark.database


@pytest.fixture()
def connection() -> psycopg.Connection:
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(url) as connection:
        yield connection


def seed_shadow_fixture(connection: psycopg.Connection) -> tuple[object, object, datetime]:
    suffix = uuid4().hex[:8]
    competition = connection.execute(
        "INSERT INTO competitions (canonical_name, association_code, competition_type) VALUES (%s, 'GB', 'DOMESTIC_LEAGUE') RETURNING id",
        (f"M13 League {suffix}",),
    ).fetchone()[0]
    season = connection.execute(
        "INSERT INTO competition_seasons (competition_id, season_label) VALUES (%s, %s) RETURNING id",
        (competition, f"M13-{suffix}"),
    ).fetchone()[0]
    home = connection.execute(
        "INSERT INTO teams (canonical_name, team_class) VALUES (%s, 'SENIOR_MEN') RETURNING id",
        (f"M13 Home {suffix}",),
    ).fetchone()[0]
    away = connection.execute(
        "INSERT INTO teams (canonical_name, team_class) VALUES (%s, 'SENIOR_MEN') RETURNING id",
        (f"M13 Away {suffix}",),
    ).fetchone()[0]
    kickoff = datetime.now(UTC) + timedelta(days=3)
    fixture = connection.execute(
        "INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at) VALUES (%s,%s,%s,%s) RETURNING id",
        (season, home, away, kickoff),
    ).fetchone()[0]
    return fixture, (home, away), kickoff


def persist_market_snapshot(
    connection: psycopg.Connection,
    *,
    fixture_id: object,
    observed_at: datetime,
    quality: EvidenceQualityState = EvidenceQualityState.SINGLE_SOURCE,
    prices: dict[Outcome, float] | None = None,
) -> MarketSnapshot:
    row = connection.execute(
        """SELECT season.competition_id, fixture.home_team_id, fixture.away_team_id,
                  fixture.kickoff_at, home.canonical_name, away.canonical_name
           FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           JOIN teams home ON home.id = fixture.home_team_id
           JOIN teams away ON away.id = fixture.away_team_id
           WHERE fixture.id = %s""",
        (fixture_id,),
    ).fetchone()
    provider_event_id = f"m13-market-{uuid4()}"
    mapping_id = connection.execute(
        """INSERT INTO provider_entity_mappings
           (provider, entity_type, provider_entity_id, fixture_id, mapping_state,
            confidence, mapping_version, evidence)
           VALUES ('the_odds_api','FIXTURE',%s,%s,'VERIFIED',1,
                   'm13-market-test-v1','{}') RETURNING id""",
        (provider_event_id, fixture_id),
    ).fetchone()[0]
    fixture = CanonicalFixtureIdentity(
        fixture_id=fixture_id,
        competition_id=row[0],
        home_team_id=row[1],
        away_team_id=row[2],
        kickoff_at=row[3],
        home_team_name=row[4],
        away_team_name=row[5],
    )
    mapping = VerifiedFixtureMapping(
        mapping_id,
        SourceProvider.THE_ODDS_API,
        provider_event_id,
        fixture_id,
    )
    context = reconcile_provider_event(
        fixture,
        mapping,
        ProviderEventIdentity(
            provider=SourceProvider.THE_ODDS_API,
            provider_event_id=provider_event_id,
            competition_id=row[0],
            home_team_id=row[1],
            away_team_id=row[2],
            home_team_name=row[4],
            away_team_name=row[5],
            kickoff_at=row[3],
        ),
    )
    evidence = WilliamHillEvidenceObservation.create(
        fixture_id=fixture_id,
        scope=EvidenceScope.MARKET,
        market=Market.MATCH_RESULT_1X2,
        state=WilliamHillEvidenceState.CONFIRMED,
        reason_code="M13_PROSPECTIVE_MARKET_FREEZE_TEST",
        source_provider=SourceProvider.THE_ODDS_API,
        provider_event_id=provider_event_id,
        provider_fixture_mapping_id=mapping_id,
        provider_updated_at=observed_at,
        observed_at=observed_at,
        retrieved_at=observed_at,
    )
    service = MarketService(connection)
    service.persist_evidence(evidence)
    quote_prices = prices or {Outcome.HOME: 2.1, Outcome.DRAW: 3.2, Outcome.AWAY: 3.7}
    quotes = tuple(
        MarketQuoteObservation.create(
            context=context,
            market=Market.MATCH_RESULT_1X2,
            outcome=outcome,
            decimal_odds=price,
            provider_bookmaker_id="williamhill",
            provider_market_key="h2h",
            evidence_observation_id=evidence.id,
            provider_updated_at=observed_at,
            observed_at=observed_at,
            retrieved_at=observed_at,
        )
        for outcome, price in quote_prices.items()
    )
    for quote in quotes:
        service.persist_quote(quote)
    snapshot = service.persist_market_snapshot(
        MarketSnapshot.create(
            fixture=fixture,
            market=Market.MATCH_RESULT_1X2,
            quotes=quotes,
            as_of=observed_at,
            quality=quality,
        )
    )
    connection.commit()
    return snapshot


def test_m13_selects_shadow_eligible_artifact_and_persists_raw_challenger(
    connection: psycopg.Connection,
) -> None:
    assert ("0013_m13_9_1_market_freeze.sql",) in connection.execute(
        "SELECT version FROM schema_migrations"
    ).fetchall()
    assert connection.execute(
        """SELECT 1 FROM information_schema.columns
           WHERE table_name = 'prospective_observations'
             AND column_name = 'market_freeze_diagnostics'"""
    ).fetchone()
    fixture, teams, kickoff = seed_shadow_fixture(connection)
    competition = connection.execute(
        """SELECT season.competition_id FROM fixtures AS fixture
           JOIN competition_seasons AS season
             ON season.id = fixture.competition_season_id
           WHERE fixture.id = %s""",
        (fixture,),
    ).fetchone()[0]
    artifact = RegistryService(connection).register_challenger(
        ModelArtifact.create(
            model_variant=GoalModelVariant.INDEPENDENT_POISSON,
            training_cutoff=kickoff - timedelta(days=2),
            training_data_fingerprint=f"m13-1-{fixture}",
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            data_contract_version=DATA_CONTRACT_VERSION,
            data_class=DataClass.MODEL_DEGRADED,
            prediction_stage=PredictionStage.EARLY,
            fitting_configuration={
                "permission": "SHADOW_ONLY",
                "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
            },
            hyperparameters={"half_life_days": 180.0, "l2_penalty": 1.0},
            fitted_parameters={
                "competition_intercepts": {str(competition): 0.0},
                "home_advantages": {str(competition): 0.1},
                "attack": {str(teams[0]): 0.1, str(teams[1]): -0.1},
                "defence": {str(teams[0]): 0.0, str(teams[1]): 0.0},
                "rho": 0.0,
            },
            source_evaluation_report_id=f"m13-1-report-{fixture}",
            source_evaluation_report_hash=f"m13-1-report-{fixture}",
            code_commit="m13-1-test",
            status=ArtifactStatus.SHADOW_ELIGIBLE,
        )
    )
    connection.commit()
    now = kickoff - timedelta(hours=47)
    plan = next(
        item for item in plan_fixture(fixture, kickoff, now) if item.stage is PredictionStage.EARLY
    )
    provider_requests_before = connection.execute(
        "SELECT count(*) FROM provider_requests"
    ).fetchone()[0]
    created = ShadowService(connection).capture_plan(plan, now=now, code_commit="m13-1-test")
    connection.commit()
    assert len(created) == 1
    assert all(
        item.fixture_id != fixture or item.stage is not PredictionStage.EARLY
        for item in ShadowService(connection).due_fixtures(now)
    )
    assert connection.execute(
        """SELECT observation.registry_role, prediction.calibration_state,
                  observation.prospective_valid, prediction.prediction_timestamp
           FROM prospective_observations AS observation
           JOIN prediction_snapshots AS prediction
             ON prediction.id = observation.prediction_snapshot_id
           WHERE observation.model_artifact_id = %s""",
        (artifact.id,),
    ).fetchone() == ("CHALLENGER", "UNAVAILABLE", True, now)
    assert plan.due_at < now
    assert (
        connection.execute(
            "SELECT count(*) FROM champion_assignments WHERE model_artifact_id = %s",
            (artifact.id,),
        ).fetchone()[0]
        == 0
    )
    assert (
        connection.execute("SELECT count(*) FROM provider_requests").fetchone()[0]
        == provider_requests_before
    )
    with pytest.raises(ValueError, match="STAGE_WINDOW_CLOSED"):
        ShadowService(connection).capture_plan(
            plan,
            now=kickoff,
            code_commit="m13-1-test",
        )


def test_m13_7_matched_team_specific_cohort_is_append_only_and_production_isolated(
    connection: psycopg.Connection,
) -> None:
    fixture, teams, kickoff = seed_shadow_fixture(connection)
    competition = connection.execute(
        """SELECT season.competition_id FROM fixtures AS fixture
           JOIN competition_seasons AS season
             ON season.id = fixture.competition_season_id
           WHERE fixture.id = %s""",
        (fixture,),
    ).fetchone()[0]
    registry = RegistryService(connection)

    def artifact(variant: GoalModelVariant, suffix: str) -> ModelArtifact:
        return registry.register_challenger(
            ModelArtifact.create(
                model_variant=variant,
                training_cutoff=kickoff - timedelta(days=2),
                training_data_fingerprint=f"m13-7-{suffix}-{fixture}",
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                data_contract_version=DATA_CONTRACT_VERSION,
                data_class=DataClass.MODEL_DEGRADED,
                prediction_stage=PredictionStage.EARLY,
                fitting_configuration={
                    "permission": "SHADOW_ONLY",
                    "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
                    "calibration_state": "UNAVAILABLE",
                    "unseen_fixture_scope_policy": ("REJECT_INCOMPATIBLE_COMPETITION_OR_TEAM"),
                },
                hyperparameters={"half_life_days": 30.0, "l2_penalty": 1.0},
                fitted_parameters={
                    "competition_intercepts": {str(competition): 0.0},
                    "home_advantages": {str(competition): 0.1},
                    "attack": {str(teams[0]): 0.2, str(teams[1]): -0.2},
                    "defence": {str(teams[0]): 0.1, str(teams[1]): -0.1},
                    "rho": -0.04 if variant is GoalModelVariant.DIXON_COLES else 0.0,
                },
                source_evaluation_report_id=f"m13-7-report-{suffix}-{fixture}",
                source_evaluation_report_hash=f"m13-7-report-{suffix}-{fixture}",
                code_commit="m13-7-test",
                status=ArtifactStatus.SHADOW_ELIGIBLE,
            )
        )

    pooled = artifact(GoalModelVariant.INDEPENDENT_POISSON, "pooled")
    team_specific = artifact(GoalModelVariant.DIXON_COLES, "team-specific")
    connection.commit()
    before_provider_requests = connection.execute(
        "SELECT count(*) FROM provider_requests"
    ).fetchone()[0]
    before_predictions = connection.execute("SELECT count(*) FROM prediction_snapshots").fetchone()[
        0
    ]
    now = kickoff - timedelta(hours=47)
    outcomes = ShadowService(connection).capture_matched_artifact_cohort(
        fixture_ids=(fixture,),
        artifact_ids=(pooled.id, team_specific.id),
        now=now,
        code_commit="m13-7-test",
    )
    connection.commit()
    assert len(outcomes) == 1
    assert outcomes[0].status is ShadowStatus.CAPTURED
    assert len(outcomes[0].snapshot_ids) == 2
    assert (
        connection.execute("SELECT count(*) FROM prediction_snapshots").fetchone()[0]
        == before_predictions + 2
    )
    cohort = connection.execute(
        """SELECT count(DISTINCT model_artifact_id), count(DISTINCT stage),
                  count(DISTINCT data_class), count(DISTINCT prediction_cutoff),
                  bool_and(prospective_valid)
           FROM prospective_observations
           WHERE prediction_snapshot_id = ANY(%s)""",
        (list(outcomes[0].snapshot_ids),),
    ).fetchone()
    assert cohort == (2, 1, 1, 1, True)
    assert (
        connection.execute(
            "SELECT count(*) FROM calibration_artifacts WHERE compatible_model_artifact_id = %s",
            (team_specific.id,),
        ).fetchone()[0]
        == 0
    )
    assert (
        connection.execute(
            "SELECT count(*) FROM champion_assignments WHERE model_artifact_id = %s",
            (team_specific.id,),
        ).fetchone()[0]
        == 0
    )
    assert (
        connection.execute(
            """SELECT count(*) FROM prediction_snapshots
           WHERE model_artifact_id = %s AND registry_role = 'CHAMPION'""",
            (team_specific.id,),
        ).fetchone()[0]
        == 0
    )
    assert (
        connection.execute("SELECT count(*) FROM provider_requests").fetchone()[0]
        == before_provider_requests
    )


def test_m13_market_freeze_is_temporal_matched_explicit_and_model_independent(
    connection: psycopg.Connection,
) -> None:
    fixture, teams, kickoff = seed_shadow_fixture(connection)
    other_fixture, _other_teams, other_kickoff = seed_shadow_fixture(connection)
    competition = connection.execute(
        """SELECT season.competition_id FROM fixtures fixture
           JOIN competition_seasons season ON season.id = fixture.competition_season_id
           WHERE fixture.id = %s""",
        (fixture,),
    ).fetchone()[0]
    registry = RegistryService(connection)

    def artifact(variant: GoalModelVariant, suffix: str) -> ModelArtifact:
        return registry.register_challenger(
            ModelArtifact.create(
                model_variant=variant,
                training_cutoff=kickoff - timedelta(days=2),
                training_data_fingerprint=f"m13-9-1-{suffix}-{fixture}",
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                data_contract_version=DATA_CONTRACT_VERSION,
                data_class=DataClass.MODEL_DEGRADED,
                prediction_stage=PredictionStage.EARLY,
                fitting_configuration={
                    "permission": "SHADOW_ONLY",
                    "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
                },
                hyperparameters={"half_life_days": 30.0, "l2_penalty": 1.0},
                fitted_parameters={
                    "competition_intercepts": {str(competition): 0.0},
                    "home_advantages": {str(competition): 0.1},
                    "attack": {str(teams[0]): 0.2, str(teams[1]): -0.2},
                    "defence": {str(teams[0]): 0.1, str(teams[1]): -0.1},
                    "rho": -0.04 if variant is GoalModelVariant.DIXON_COLES else 0.0,
                },
                source_evaluation_report_id=f"m13-9-1-{suffix}-{fixture}",
                source_evaluation_report_hash=f"m13-9-1-{suffix}-{fixture}",
                code_commit="m13-9-1-test",
                status=ArtifactStatus.SHADOW_ELIGIBLE,
            )
        )

    pooled = artifact(GoalModelVariant.INDEPENDENT_POISSON, "pooled")
    team_specific = artifact(GoalModelVariant.DIXON_COLES, "team-specific")
    connection.commit()
    service = ShadowService(connection)
    provider_requests_before = connection.execute(
        "SELECT count(*) FROM provider_requests"
    ).fetchone()[0]
    first_cutoff = kickoff - timedelta(hours=47)
    first = service.capture_matched_artifact_cohort(
        fixture_ids=(fixture,),
        artifact_ids=(pooled.id, team_specific.id),
        now=first_cutoff,
        code_commit="m13-9-1-test",
    )[0]
    assert first.status is ShadowStatus.CAPTURED
    first_rows = connection.execute(
        """SELECT market_snapshot_ids, market_freeze_diagnostics
           FROM prospective_observations WHERE prediction_snapshot_id = ANY(%s)""",
        (list(first.snapshot_ids),),
    ).fetchall()
    assert all(row[0] == [] for row in first_rows)
    assert {row[1]["reason"] for row in first_rows} == {"MARKET_NOT_AVAILABLE"}

    market_at = first_cutoff + timedelta(seconds=30)
    market = persist_market_snapshot(
        connection,
        fixture_id=fixture,
        observed_at=market_at,
    )
    before_cutoff = service.select_market_freeze(
        fixture_id=fixture,
        cutoff=first_cutoff,
        kickoff=kickoff,
    )
    assert before_cutoff.snapshot_ids == ()
    assert before_cutoff.diagnostics["reason"] == "MARKET_AFTER_CUTOFF"

    second_cutoff = first_cutoff + timedelta(minutes=1)
    second = service.capture_matched_artifact_cohort(
        fixture_ids=(fixture,),
        artifact_ids=(pooled.id, team_specific.id),
        now=second_cutoff,
        code_commit="m13-9-1-test",
    )[0]
    assert second.status is ShadowStatus.CAPTURED
    second_rows = connection.execute(
        """SELECT market_snapshot_ids, market_freeze_diagnostics
           FROM prospective_observations WHERE prediction_snapshot_id = ANY(%s)""",
        (list(second.snapshot_ids),),
    ).fetchall()
    assert {tuple(row[0]) for row in second_rows} == {(str(market.id),)}
    assert {row[1]["state"] for row in second_rows} == {"PARTIAL"}
    assert second.diagnostics["market_reference_parity"] is True

    first_probabilities = {
        str(row[0]): row[1]
        for row in connection.execute(
            """SELECT model_artifact_id, raw_probabilities FROM prediction_snapshots
               WHERE id = ANY(%s)""",
            (list(first.snapshot_ids),),
        ).fetchall()
    }
    second_probabilities = {
        str(row[0]): row[1]
        for row in connection.execute(
            """SELECT model_artifact_id, raw_probabilities FROM prediction_snapshots
               WHERE id = ANY(%s)""",
            (list(second.snapshot_ids),),
        ).fetchall()
    }
    assert second_probabilities == first_probabilities
    assert connection.execute(
        """SELECT bool_and(market_snapshot_ids = '[]'::jsonb)
           FROM prospective_observations WHERE prediction_snapshot_id = ANY(%s)""",
        (list(first.snapshot_ids),),
    ).fetchone()[0]
    with pytest.raises(errors.RaiseException, match="immutable"):
        with connection.transaction():
            connection.execute(
                """UPDATE prospective_observations
                   SET market_snapshot_ids = %s WHERE prediction_snapshot_id = %s""",
                (Jsonb([str(market.id)]), first.snapshot_ids[0]),
            )

    foreign = persist_market_snapshot(
        connection,
        fixture_id=other_fixture,
        observed_at=market_at,
    )
    with pytest.raises(errors.RaiseException, match="another fixture"):
        with connection.transaction():
            connection.execute(
                """INSERT INTO prospective_observations
                   (fixture_id, stage, prediction_snapshot_id, model_artifact_id,
                    registry_role, data_class, created_at, prediction_cutoff, kickoff_at,
                    eligibility_state, prospective_valid, invalidation_reason,
                    evidence_cutoff_valid, market_snapshot_ids,
                    market_freeze_diagnostics, content_hash)
                   SELECT fixture_id, stage, prediction_snapshot_id, model_artifact_id,
                    registry_role, data_class, created_at, prediction_cutoff, kickoff_at,
                    eligibility_state, prospective_valid, invalidation_reason,
                    evidence_cutoff_valid, %s, %s, %s
                   FROM prospective_observations WHERE prediction_snapshot_id = %s""",
                (
                    Jsonb([str(foreign.id)]),
                    Jsonb({"state": "PARTIAL", "reason": "PARTIAL_MARKET_COVERAGE"}),
                    f"foreign-market-{uuid4()}",
                    second.snapshot_ids[0],
                ),
            )

    conflicted = persist_market_snapshot(
        connection,
        fixture_id=fixture,
        observed_at=second_cutoff + timedelta(minutes=1),
        quality=EvidenceQualityState.CONFLICTED,
        prices={Outcome.HOME: 2.2, Outcome.DRAW: 3.1, Outcome.AWAY: 3.6},
    )
    conflict_selection = service.select_market_freeze(
        fixture_id=fixture,
        cutoff=second_cutoff + timedelta(minutes=2),
        kickoff=kickoff,
    )
    assert (
        str(conflicted.id)
        == conflict_selection.diagnostics["markets"]["MATCH_RESULT_1X2"]["candidate_snapshot_id"]
    )
    assert conflict_selection.diagnostics["reason"] == "MARKET_CONFLICTED"
    stale_selection = service.select_market_freeze(
        fixture_id=other_fixture,
        cutoff=market_at + timedelta(hours=8),
        kickoff=other_kickoff,
    )
    assert stale_selection.snapshot_ids == ()
    assert stale_selection.diagnostics["reason"] == "MARKET_STALE_POLICY_REJECTED"
    assert connection.execute("SELECT count(*) FROM provider_requests").fetchone()[0] == (
        provider_requests_before
    )
    assert (
        connection.execute(
            """SELECT count(*) FROM champion_assignments
           WHERE model_artifact_id = ANY(%s)""",
            ([pooled.id, team_specific.id],),
        ).fetchone()[0]
        == 0
    )


def test_m13_run_persistence_and_outcome_join_are_append_only(
    connection: psycopg.Connection,
) -> None:
    fixture, _teams, kickoff = seed_shadow_fixture(connection)
    now = datetime.now(UTC)
    plans = plan_fixture(fixture, kickoff, now)
    service = ShadowService(connection)
    run_id = service.persist_run(
        run_kind="MANUAL",
        trigger_source="CLI",
        scheduled_at=now,
        started_at=now,
        ended_at=now + timedelta(seconds=1),
        status="NO_STAGE_DUE",
        policy=StageSchedulePolicy(),
        fixtures_considered=1,
        fixtures_eligible=0,
        snapshots_created=0,
        snapshots_skipped=1,
        acquisition_requests=0,
        cache_hits=0,
        failures=0,
        monetary_cost_gbp=0,
        outcomes=(
            CaptureOutcome(
                plans[0],
                ShadowStatus.SKIPPED,
                "ARTIFACT_DATA_CLASS_INCOMPATIBLE",
                "HISTORICAL_EVIDENCE",
                diagnostics={"feature_data_class": "MODEL_DEGRADED"},
            ),
        ),
    )
    assert connection.execute(
        "SELECT id FROM prospective_scheduler_runs WHERE id = %s", (run_id,)
    ).fetchone()
    assert connection.execute(
        """SELECT state, reason, funnel_step, diagnostics->>'feature_data_class'
           FROM prospective_scheduler_run_items WHERE run_id = %s""",
        (run_id,),
    ).fetchone() == (
        "SKIPPED",
        "ARTIFACT_DATA_CLASS_INCOMPATIBLE",
        "HISTORICAL_EVIDENCE",
        "MODEL_DEGRADED",
    )
    model_id = uuid4()
    feature_id = uuid4()
    prediction_id = uuid4()
    prediction_at = now + timedelta(minutes=2)
    connection.execute(
        """INSERT INTO model_artifacts
        (id, artifact_schema_version, model_specification_version, model_variant,
         training_cutoff, training_data_fingerprint, feature_schema_version,
         data_contract_version, data_class, prediction_stage, fitting_configuration,
         hyperparameters, fitted_parameters, source_evaluation_report_id,
         source_evaluation_report_hash, code_commit, artifact_hash, status)
        VALUES (%s,'model-artifact-v1.0.0','goal-model-v1.0.0','DIXON_COLES',%s,
                'm13-training','features-v1.0.0','data-v1.0.0','MODEL_BASIC','EARLY',
                '{}','{}','{}','m13-report','m13-report','m13-code',%s,'RESEARCH_ONLY')""",
        (model_id, prediction_at - timedelta(days=1), f"model-{model_id}"),
    )
    connection.execute(
        """INSERT INTO feature_snapshots
        (id, fixture_id, prediction_timestamp, prediction_stage, feature_schema_version,
         data_contract_version, feature_configuration_version, data_class, feature_payload,
         missingness_metadata, provenance_summary, feq_inputs, content_hash)
        VALUES (%s,%s,%s,'EARLY','features-v1.0.0','data-v1.0.0','feature-config-v1.0.0',
                'MODEL_BASIC','{}','{}','{}','{}',%s)""",
        (feature_id, fixture, prediction_at, f"feature-{feature_id}"),
    )
    connection.execute(
        """INSERT INTO prediction_snapshots
        (id, prediction_snapshot_schema_version, fixture_id, feature_snapshot_id,
         prediction_timestamp, prediction_stage, registry_role, model_artifact_id,
         model_specification_version, raw_probabilities, raw_lambdas, model_diagnostics,
         calibration_state, data_class, feq_snapshot, content_hash, code_commit)
        VALUES (%s,'prediction-snapshot-v1.0.0',%s,%s,%s,'EARLY','RESEARCH',%s,
                'goal-model-v1.0.0',%s,%s,'{}','UNAVAILABLE','MODEL_BASIC','{}',%s,'m13-code')""",
        (
            prediction_id,
            fixture,
            feature_id,
            prediction_at,
            model_id,
            Jsonb(
                {
                    "ONE_X_TWO": {"home": 0.5, "draw": 0.25, "away": 0.25},
                    "BTTS": {"yes": 0.5, "no": 0.5},
                    "OVER_2_5": {"yes": 0.5, "no": 0.5},
                }
            ),
            Jsonb({"home": 1.2, "away": 1.0}),
            f"prediction-{prediction_id}",
        ),
    )
    frozen_market = persist_market_snapshot(
        connection,
        fixture_id=fixture,
        observed_at=now + timedelta(seconds=30),
    )
    connection.execute(
        """INSERT INTO prospective_observations
        (fixture_id, stage, prediction_snapshot_id, model_artifact_id, registry_role,
         data_class, created_at, prediction_cutoff, kickoff_at, eligibility_state,
         prospective_valid, evidence_cutoff_valid, market_snapshot_ids,
         market_freeze_diagnostics, content_hash)
        VALUES (%s,'EARLY',%s,%s,'RESEARCH','MODEL_BASIC',%s,%s,%s,'ELIGIBLE',TRUE,TRUE,
                %s,%s,%s)""",
        (
            fixture,
            prediction_id,
            model_id,
            prediction_at,
            prediction_at,
            kickoff,
            Jsonb([str(frozen_market.id)]),
            Jsonb(
                {
                    "state": "PARTIAL",
                    "reason": "PARTIAL_MARKET_COVERAGE",
                    "policy_version": "prospective-market-freeze-v1.0.0",
                }
            ),
            f"observation-{prediction_id}",
        ),
    )
    latest_market = persist_market_snapshot(
        connection,
        fixture_id=fixture,
        observed_at=prediction_at + timedelta(seconds=30),
        prices={Outcome.HOME: 2.4, Outcome.DRAW: 3.0, Outcome.AWAY: 3.4},
    )
    evaluation_at = now + timedelta(minutes=3)
    result = connection.execute(
        "INSERT INTO fixture_results (fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id, observed_at, normalizer_version, content_hash) VALUES (%s, 2, 1, 'FINAL', 'm13-test', %s, %s, 'm13-test-v1', %s) RETURNING id",
        (fixture, f"fixture-{fixture}", evaluation_at, f"result-{fixture}"),
    ).fetchone()[0]
    connection.commit()
    assert result
    prediction_hash = connection.execute(
        "SELECT content_hash FROM prediction_snapshots WHERE id = %s", (prediction_id,)
    ).fetchone()[0]
    assert service.join_outcomes(as_of=now) == 0
    connection.execute("UPDATE fixtures SET fixture_status = 'POSTPONED' WHERE id = %s", (fixture,))
    connection.commit()
    assert service.join_outcomes(as_of=now) == 0
    connection.execute("UPDATE fixtures SET fixture_status = 'COMPLETED' WHERE id = %s", (fixture,))
    connection.commit()
    first = ProspectiveOutcomeCollector(connection).run(api_key=None, as_of=evaluation_at)
    assert first["provider_calls"] == 0
    assert first["outcomes_joined"] == 1
    assert first["evaluations_created"] == 1
    retry = ProspectiveOutcomeCollector(connection).run(api_key=None, as_of=now)
    assert retry["provider_calls"] == 0
    assert retry["outcomes_joined"] == 0
    assert retry["evaluations_created"] == 0
    assert connection.execute(
        "SELECT final_home_goals, target_1x2 FROM prospective_outcomes WHERE fixture_id = %s",
        (fixture,),
    ).fetchone() == (2, "HOME")
    market_diagnostics = connection.execute(
        """SELECT market_diagnostics FROM prospective_evaluations
           WHERE prospective_observation_id = (
             SELECT id FROM prospective_observations WHERE prediction_snapshot_id = %s
           ) ORDER BY evaluation_version DESC LIMIT 1""",
        (prediction_id,),
    ).fetchone()[0]
    assert {item["market_snapshot_id"] for item in market_diagnostics["comparisons"]} == {
        str(frozen_market.id)
    }
    assert str(latest_market.id) not in {
        item["market_snapshot_id"] for item in market_diagnostics["comparisons"]
    }
    correction_at = evaluation_at + timedelta(minutes=1)
    connection.execute(
        """INSERT INTO fixture_results
           (fixture_id, home_score, away_score, result_finality, provider,
            provider_fixture_id, observed_at, normalizer_version, content_hash,
            supersedes_result_id)
           VALUES (%s,1,1,'FINAL','m13-test',%s,%s,'m13-test-v1',%s,%s)""",
        (fixture, f"fixture-{fixture}", correction_at, f"correction-{fixture}", result),
    )
    connection.commit()
    corrected = ProspectiveOutcomeCollector(connection).run(api_key=None, as_of=correction_at)
    assert corrected["outcomes_joined"] == 1
    assert corrected["evaluations_created"] == 1
    assert connection.execute(
        """SELECT correction_version, final_home_goals, final_away_goals,
                  supersedes_outcome_id IS NOT NULL
           FROM prospective_outcomes WHERE fixture_id = %s
           ORDER BY correction_version DESC LIMIT 1""",
        (fixture,),
    ).fetchone() == (2, 1, 1, True)
    assert (
        connection.execute(
            "SELECT content_hash FROM prediction_snapshots WHERE id = %s", (prediction_id,)
        ).fetchone()[0]
        == prediction_hash
    )
    assert (
        connection.execute(
            "SELECT count(*) FROM champion_assignments WHERE model_artifact_id = %s", (model_id,)
        ).fetchone()[0]
        == 0
    )
