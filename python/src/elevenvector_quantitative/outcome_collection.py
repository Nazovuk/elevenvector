"""Free-tier, cache-first acquisition and evaluation of prospective outcomes."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .acquisition import (
    AcquisitionMode,
    AcquisitionRequest,
    AcquisitionService,
    AcquisitionStatus,
    CachePolicy,
    QuotaPolicy,
    QuotaState,
    UrllibTransport,
)
from .adapters import HighlightlyAdapter
from .bootstrap import _fixture_status, _provider_id, _rows
from .ingestion import HistoricalIngestionService
from .persistence import PostgresAcquisitionStore
from .shadow import ShadowService, StageSchedulePolicy, cost_preflight
from .targeted_history import HIGHLIGHTLY_DAILY_ALLOWANCE, HIGHLIGHTLY_PROTECTED_RESERVE

OUTCOME_COLLECTION_POLICY_VERSION = "prospective-outcome-collection-v1.0.0"
RESULT_PLAUSIBILITY_DELAY = timedelta(hours=3)
RESULT_PAGE_LIMIT = 100
TERMINAL_NON_FINAL_STATES = frozenset({"POSTPONED", "CANCELLED", "ABANDONED"})


@dataclass(frozen=True)
class OutcomeCandidate:
    fixture_id: UUID
    fixture: str
    kickoff_at: datetime
    fixture_status: str
    provider_fixture_id: str | None

    @property
    def query_date(self) -> date:
        return self.kickoff_at.astimezone(UTC).date()


@dataclass(frozen=True)
class OutcomeCollectionPlan:
    as_of: datetime
    persisted_results_ready: int
    candidates: tuple[OutcomeCandidate, ...]
    query_dates: tuple[date, ...]
    cache_hits_available: int
    maximum_network_requests: int
    expected_units: int
    used_units_before: int
    known_remaining_before: int
    reserve_after: int
    protected_reserve: int
    expected_monetary_cost_gbp: Decimal
    allowed: bool
    reason: str

    def serializable(self) -> dict[str, Any]:
        value = asdict(self)
        value["as_of"] = self.as_of.isoformat()
        value["query_dates"] = [item.isoformat() for item in self.query_dates]
        value["expected_monetary_cost_gbp"] = str(self.expected_monetary_cost_gbp)
        value["candidates"] = [
            {
                **asdict(item),
                "fixture_id": str(item.fixture_id),
                "kickoff_at": item.kickoff_at.isoformat(),
            }
            for item in self.candidates
        ]
        return value


class ProspectiveOutcomeCollector:
    """Run the persisted-result -> governed acquisition -> evaluation lifecycle."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    @staticmethod
    def _request(query_date: date, *, mode: AcquisitionMode) -> AcquisitionRequest:
        return AcquisitionRequest(
            provider="highlightly",
            operation="matches",
            base_url="https://soccer.highlightly.net",
            path="/matches",
            query={"limit": RESULT_PAGE_LIMIT, "offset": 0, "date": query_date.isoformat()},
            reason="prospective_completed_result",
            mode=mode,
            cache_policy=CachePolicy(
                timedelta(minutes=30), retain_payload=True, retention_state="LOCAL_EPHEMERAL"
            ),
        )

    def _candidates(self, as_of: datetime) -> tuple[OutcomeCandidate, ...]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT fixture.id, home.canonical_name || ' v ' || away.canonical_name AS label,
                          fixture.kickoff_at, fixture.fixture_status,
                          mapping.provider_entity_id
                   FROM fixtures AS fixture
                   JOIN teams AS home ON home.id = fixture.home_team_id
                   JOIN teams AS away ON away.id = fixture.away_team_id
                   LEFT JOIN provider_entity_mappings AS mapping
                     ON mapping.fixture_id = fixture.id
                    AND mapping.provider = 'highlightly'
                    AND mapping.entity_type = 'FIXTURE'
                    AND mapping.valid_to IS NULL
                    AND mapping.mapping_state IN
                        ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')
                   WHERE fixture.kickoff_at <= %s
                     AND fixture.fixture_status IN ('SCHEDULED','IN_PROGRESS','UNKNOWN')
                     AND EXISTS (SELECT 1 FROM prospective_observations observation
                                 WHERE observation.fixture_id = fixture.id)
                     AND NOT EXISTS (
                       SELECT 1 FROM fixture_current_results result
                       WHERE result.fixture_id = fixture.id
                         AND result.result_finality = 'FINAL'
                     )
                   ORDER BY fixture.kickoff_at, fixture.id""",
                (as_of - RESULT_PLAUSIBILITY_DELAY,),
            )
            return tuple(
                OutcomeCandidate(
                    row["id"],
                    row["label"],
                    row["kickoff_at"],
                    row["fixture_status"],
                    row["provider_entity_id"],
                )
                for row in cursor.fetchall()
            )

    def plan(self, *, as_of: datetime | None = None) -> OutcomeCollectionPlan:
        timestamp = (as_of or datetime.now(UTC)).astimezone(UTC)
        candidates = self._candidates(timestamp)
        query_dates = tuple(
            sorted({item.query_date for item in candidates if item.provider_fixture_id})
        )
        cache_hits = 0
        for query_date in query_dates:
            row = self.connection.execute(
                """SELECT expires_at >= %s
                   FROM provider_response_cache WHERE request_fingerprint = %s""",
                (
                    timestamp,
                    self._request(query_date, mode=AcquisitionMode.CACHE_ONLY).fingerprint(),
                ),
            ).fetchone()
            cache_hits += int(bool(row and row[0]))
        usage = self.connection.execute(
            """SELECT COALESCE(sum(actual_units), 0)::int
               FROM usage_ledger WHERE provider = 'highlightly'
                 AND occurred_at >= date_trunc('day', %s::timestamptz)""",
            (timestamp,),
        ).fetchone()
        used_units = int(usage[0])
        network_requests = len(query_dates) - cache_hits
        known_remaining = max(0, HIGHLIGHTLY_DAILY_ALLOWANCE - used_units)
        preflight = cost_preflight(
            provider="highlightly",
            operation="prospective_result_batches",
            request_count=network_requests,
            quota_units=network_requests,
            known_remaining=known_remaining,
            reserve=HIGHLIGHTLY_PROTECTED_RESERVE,
        )
        return OutcomeCollectionPlan(
            as_of=timestamp,
            persisted_results_ready=int(
                self.connection.execute(
                    """SELECT count(DISTINCT result.fixture_id)::int
                       FROM fixture_current_results result
                       JOIN fixtures fixture ON fixture.id = result.fixture_id
                       WHERE result.result_finality = 'FINAL'
                         AND fixture.fixture_status = 'COMPLETED'
                         AND result.observed_at <= %s
                         AND EXISTS (SELECT 1 FROM prospective_observations observation
                                     WHERE observation.fixture_id = result.fixture_id)
                         AND NOT EXISTS (SELECT 1 FROM prospective_outcomes outcome
                                         WHERE outcome.result_id = result.id)""",
                    (timestamp,),
                ).fetchone()[0]
            ),
            candidates=candidates,
            query_dates=query_dates,
            cache_hits_available=cache_hits,
            maximum_network_requests=network_requests,
            expected_units=network_requests,
            used_units_before=used_units,
            known_remaining_before=known_remaining,
            reserve_after=known_remaining - network_requests,
            protected_reserve=HIGHLIGHTLY_PROTECTED_RESERVE,
            expected_monetary_cost_gbp=Decimal("0.00"),
            allowed=preflight.status == "ALLOWED",
            reason=preflight.reason,
        )

    def run(
        self,
        *,
        api_key: str | None,
        as_of: datetime | None = None,
        trigger_source: str = "CLI",
    ) -> dict[str, Any]:
        started = (as_of or datetime.now(UTC)).astimezone(UTC)
        plan = self.plan(as_of=started)
        shadow = ShadowService(self.connection)
        joined_before = shadow.join_outcomes(as_of=started)
        evaluated_before = shadow.evaluate_completed(as_of=started)
        before = self._ledger()
        resolved = 0
        terminal_non_final = 0
        failures = [
            f"{item.fixture_id}:PROVIDER_FIXTURE_MAPPING_MISSING"
            for item in plan.candidates
            if item.provider_fixture_id is None
        ]
        blocked = False
        if plan.query_dates:
            if not plan.allowed:
                blocked = True
                failures.append(plan.reason)
            elif not api_key or not api_key.strip():
                blocked = True
                failures.append("HIGHLIGHTLY_API_KEY_NOT_CONFIGURED")
            else:
                acquisition = AcquisitionService(
                    UrllibTransport(),
                    store=PostgresAcquisitionStore(self.connection),
                    quota_policies={
                        "highlightly": QuotaPolicy(
                            "highlightly", reserve_units=HIGHLIGHTLY_PROTECTED_RESERVE
                        )
                    },
                    quota_states={
                        "highlightly": QuotaState(
                            remaining=plan.known_remaining_before,
                            used=plan.used_units_before,
                            limit=HIGHLIGHTLY_DAILY_ALLOWANCE,
                        )
                    },
                )
                adapter = HighlightlyAdapter(acquisition, api_key)
                candidates_by_id = {
                    item.provider_fixture_id: item
                    for item in plan.candidates
                    if item.provider_fixture_id is not None
                }
                ingestion = HistoricalIngestionService(self.connection)
                for query_date in plan.query_dates:
                    result = adapter.matches(
                        limit=RESULT_PAGE_LIMIT,
                        date=query_date.isoformat(),
                        mode=AcquisitionMode.FREE_ONLY,
                    )
                    if result.status not in {
                        AcquisitionStatus.SUCCESS_DATA,
                        AcquisitionStatus.SUCCESS_EMPTY,
                        AcquisitionStatus.CACHE_HIT,
                    }:
                        failures.append(f"{query_date.isoformat()}:{result.status.value}")
                        continue
                    for match in _rows(result.payload):
                        try:
                            provider_id = _provider_id(match.get("id"))
                        except ValueError:
                            continue
                        candidate = candidates_by_id.get(provider_id)
                        if candidate is None:
                            continue
                        state = _fixture_status(match)
                        if state == "COMPLETED":
                            resolved += int(
                                ingestion.ingest_completed_result(
                                    fixture_id=candidate.fixture_id,
                                    provider="highlightly",
                                    match=match,
                                    observed_at=result.observed_at,
                                )
                            )
                        elif state in TERMINAL_NON_FINAL_STATES:
                            self.connection.execute(
                                """UPDATE fixtures SET fixture_status = %s,
                                          updated_at = CURRENT_TIMESTAMP
                                   WHERE id = %s AND fixture_status <> 'COMPLETED'""",
                                (state, candidate.fixture_id),
                            )
                            terminal_non_final += 1
                self.connection.commit()
        joined_after = shadow.join_outcomes(as_of=started)
        evaluated_after = shadow.evaluate_completed(as_of=started)
        after = self._ledger()
        requests = after["provider_requests"] - before["provider_requests"]
        units = after["actual_units"] - before["actual_units"]
        cache_hits = after["cache_hits"] - before["cache_hits"]
        status = (
            "QUOTA_BLOCKED"
            if blocked
            else "COMPLETED"
            if joined_before + joined_after + evaluated_before + evaluated_after
            else "NO_COMPLETED_PROSPECTIVE_FIXTURE"
        )
        run_id = shadow.persist_run(
            run_kind="OUTCOME_JOIN",
            trigger_source=trigger_source,
            scheduled_at=started,
            started_at=started,
            ended_at=max(datetime.now(UTC), started),
            status="QUOTA_BLOCKED" if blocked else "COMPLETED",
            policy=StageSchedulePolicy(),
            fixtures_considered=len(plan.candidates),
            fixtures_eligible=len(plan.candidates)
            - sum(item.provider_fixture_id is None for item in plan.candidates),
            snapshots_created=0,
            snapshots_skipped=0,
            acquisition_requests=requests,
            cache_hits=cache_hits,
            failures=len(failures),
            monetary_cost_gbp=0,
            warnings=failures,
        )
        with self.connection.transaction():
            self.connection.execute(
                """INSERT INTO prospective_cost_attributions
                   (run_id, provider, operation, request_count, quota_units,
                    cache_hits, blocked_calls, monetary_cost_gbp, evidence_domain)
                   VALUES (%s,'highlightly','prospective_result_batches',%s,%s,%s,%s,0,
                           'COMPLETED_RESULT')""",
                (run_id, requests, units, cache_hits, int(blocked)),
            )
        return {
            "status": status,
            "policy_version": OUTCOME_COLLECTION_POLICY_VERSION,
            "plan": plan.serializable(),
            "run_id": str(run_id),
            "provider_calls": requests,
            "quota_units": units,
            "cache_hits": cache_hits,
            "fixtures_resolved": resolved,
            "terminal_non_final": terminal_non_final,
            "outcomes_joined": joined_before + joined_after,
            "evaluations_created": evaluated_before + evaluated_after,
            "failures": failures,
            "monetary_cost_gbp": "0.00",
        }

    def _ledger(self) -> dict[str, int]:
        row = self.connection.execute(
            """SELECT
                 (SELECT count(*) FROM provider_requests
                  WHERE provider = 'highlightly')::int AS provider_requests,
                 (SELECT COALESCE(sum(actual_units), 0) FROM usage_ledger
                  WHERE provider = 'highlightly')::int AS actual_units,
                 (SELECT count(*) FROM usage_ledger
                  WHERE provider = 'highlightly' AND cache_status = 'HIT')::int AS cache_hits"""
        ).fetchone()
        return {
            "provider_requests": int(row[0]),
            "actual_units": int(row[1]),
            "cache_hits": int(row[2]),
        }
