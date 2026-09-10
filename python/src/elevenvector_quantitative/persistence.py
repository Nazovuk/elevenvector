"""Thin PostgreSQL primitives for M1 identity-mapping persistence."""
# ruff: noqa: E501

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .acquisition import (
    AcquisitionStatus,
    CacheEntry,
    ProviderRequestRecord,
    UsageRecord,
    response_hash,
)
from .identity import IdentityResolutionState, ProviderEntityType


def persist_acquisition_records(
    connection: psycopg.Connection[Any],
    *,
    provider: str,
    operation: str,
    endpoint: str,
    fingerprint: str,
    request_metadata: dict[str, Any],
    status: str,
    http_status: int | None,
    quota_metadata: dict[str, Any],
    response_hash: str | None,
    cache_status: str,
    reason: str,
    units: int,
    pricing_version: str,
) -> tuple[UUID, UUID]:
    """Persist one actual attempt and its linked free-tier usage record safely."""

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            INSERT INTO usage_ledger (
                provider, service, endpoint_or_model, reason, cache_status, actual_units,
                actual_cost, currency, pricing_version, quota_after, approval_mode
            ) VALUES (%s, %s, %s, %s, %s, %s, 0, 'GBP', %s, %s::jsonb, 'FREE_ONLY')
            RETURNING operation_id
            """,
            (
                provider,
                provider,
                operation,
                reason,
                cache_status,
                units,
                pricing_version,
                json.dumps(quota_metadata, sort_keys=True),
            ),
        )
        usage_id = cursor.fetchone()["operation_id"]
        cursor.execute(
            """
            INSERT INTO provider_requests (
                provider, endpoint, operation, request_fingerprint, completed_at, result_state,
                http_status, quota_metadata, usage_operation_id, response_hash, request_metadata
            ) VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP, %s, %s, %s::jsonb, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (
                provider,
                endpoint,
                operation,
                fingerprint,
                _provider_request_state(status),
                http_status,
                json.dumps(quota_metadata, sort_keys=True),
                usage_id,
                response_hash,
                json.dumps(request_metadata, sort_keys=True),
            ),
        )
        request_id = cursor.fetchone()["id"]
    return request_id, usage_id


def _provider_request_state(status: str) -> str:
    if status in {"SUCCESS_DATA", "SUCCESS_EMPTY"}:
        return "SUCCEEDED"
    if status == "RATE_LIMITED":
        return "RATE_LIMITED"
    if status in {"QUOTA_BLOCKED", "NETWORK_DISABLED", "OFFLINE_CACHE_MISS"}:
        return "REJECTED"
    return "FAILED"


CACHE_RETENTION_POLICY_VERSION = "provider-cache-retention-v1.0.0"


class PostgresAcquisitionStore:
    """Focused durable M2 cache/request/usage store for an existing connection.

    It stores provider-shaped cache payloads only under the caller's explicit
    retention state.  All request metadata arrives pre-sanitised from the
    acquisition service, never as a credential-bearing URL.
    """

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection
        self._usage_ids: dict[str, UUID] = {}

    def get_cache(self, fingerprint: str) -> CacheEntry | None:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT request_fingerprint, provider, operation, payload, response_hash, observed_at, "
                "provider_updated_at, expires_at, status, schema_version, fingerprint_version, "
                "retention_state FROM provider_response_cache WHERE request_fingerprint = %s LIMIT 1",
                (fingerprint,),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return CacheEntry(
            fingerprint=row["request_fingerprint"],
            provider=row["provider"],
            operation=row["operation"],
            payload=row["payload"],
            response_hash=row["response_hash"],
            observed_at=row["observed_at"],
            provider_updated_at=row["provider_updated_at"],
            expires_at=row["expires_at"],
            status=AcquisitionStatus(row["status"]),
            schema_version=row["schema_version"],
            fingerprint_version=row["fingerprint_version"],
            retention_state=row["retention_state"],
        )

    def get_cache_version(self, fingerprint: str, digest: str) -> CacheEntry | None:
        """Return one immutable response version; exact lookup never falls back to latest."""
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT request_fingerprint,provider,operation,payload,response_hash,observed_at,"
                "provider_updated_at,expires_at,status,schema_version,fingerprint_version,"
                "retention_state FROM provider_response_versions "
                "WHERE request_fingerprint=%s AND response_hash=%s LIMIT 1",
                (fingerprint, digest),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return CacheEntry(
            fingerprint=row["request_fingerprint"],
            provider=row["provider"],
            operation=row["operation"],
            payload=row["payload"],
            response_hash=row["response_hash"],
            observed_at=row["observed_at"],
            provider_updated_at=row["provider_updated_at"],
            expires_at=row["expires_at"],
            status=AcquisitionStatus(row["status"]),
            schema_version=row["schema_version"],
            fingerprint_version=row["fingerprint_version"],
            retention_state=row["retention_state"],
        )

    def put_cache(self, entry: CacheEntry) -> None:
        if response_hash(entry.payload) != entry.response_hash:
            raise ValueError("provider response hash mismatch")
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO provider_response_versions (
                    request_fingerprint,response_hash,provider,operation,payload,observed_at,
                    provider_updated_at,expires_at,status,schema_version,fingerprint_version,
                    retention_state
                ) VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (request_fingerprint,response_hash) DO NOTHING
                RETURNING 1
                """,
                (
                    entry.fingerprint,
                    entry.response_hash,
                    entry.provider,
                    entry.operation,
                    json.dumps(entry.payload, sort_keys=True),
                    entry.observed_at,
                    entry.provider_updated_at,
                    entry.expires_at,
                    entry.status.value,
                    entry.schema_version,
                    entry.fingerprint_version,
                    entry.retention_state,
                ),
            )
            inserted = cursor.fetchone() is not None
            exact = cursor.execute(
                "SELECT payload,provider,operation FROM provider_response_versions "
                "WHERE request_fingerprint=%s AND response_hash=%s LIMIT 1",
                (entry.fingerprint, entry.response_hash),
            ).fetchone()
            if exact != (entry.payload, entry.provider, entry.operation):
                raise ValueError("immutable provider response version conflict")
            if not inserted:
                return
            cursor.execute(
                """
                INSERT INTO provider_response_cache (
                    request_fingerprint, provider, operation, payload, response_hash, observed_at,
                    provider_updated_at, expires_at, status, schema_version, fingerprint_version, retention_state
                ) VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (request_fingerprint) DO UPDATE SET
                    payload = EXCLUDED.payload, response_hash = EXCLUDED.response_hash,
                    observed_at = EXCLUDED.observed_at, provider_updated_at = EXCLUDED.provider_updated_at,
                    expires_at = EXCLUDED.expires_at, status = EXCLUDED.status,
                    schema_version = EXCLUDED.schema_version, fingerprint_version = EXCLUDED.fingerprint_version,
                    retention_state = EXCLUDED.retention_state, updated_at = CURRENT_TIMESTAMP
                WHERE (EXCLUDED.observed_at,EXCLUDED.response_hash) >
                      (provider_response_cache.observed_at,provider_response_cache.response_hash)
                """,
                (
                    entry.fingerprint,
                    entry.provider,
                    entry.operation,
                    json.dumps(entry.payload, sort_keys=True),
                    entry.response_hash,
                    entry.observed_at,
                    entry.provider_updated_at,
                    entry.expires_at,
                    entry.status.value,
                    entry.schema_version,
                    entry.fingerprint_version,
                    entry.retention_state,
                ),
            )

    def record_usage(self, record: UsageRecord) -> None:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO usage_ledger (
                    provider, service, endpoint_or_model, reason, cache_status, actual_units, actual_cost,
                    currency, pricing_version, quota_before, quota_after, approval_mode, occurred_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'GBP', %s, %s::jsonb, %s::jsonb, 'FREE_ONLY', %s)
                RETURNING operation_id
                """,
                (
                    record.provider,
                    record.provider,
                    record.operation,
                    record.reason,
                    record.cache_state.value,
                    record.units,
                    record.cost,
                    record.pricing_version,
                    json.dumps(record.quota_before.safe_dict(), sort_keys=True),
                    json.dumps(record.quota_after.safe_dict(), sort_keys=True),
                    record.occurred_at,
                ),
            )
            self._usage_ids[record.id] = cursor.fetchone()["operation_id"]

    def record_provider_request(self, record: ProviderRequestRecord) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO provider_requests (
                    provider, endpoint, operation, request_fingerprint, requested_at, completed_at, result_state,
                    http_status, quota_metadata, usage_operation_id, response_hash, request_metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb)
                """,
                (
                    record.provider,
                    record.endpoint,
                    record.operation,
                    record.fingerprint,
                    record.requested_at,
                    record.completed_at,
                    _provider_request_state(record.status.value),
                    record.http_status,
                    json.dumps(record.quota.safe_dict(), sort_keys=True),
                    self._usage_ids.get(record.id.replace("request", "usage")),
                    record.response_hash,
                    json.dumps(record.request_metadata, sort_keys=True),
                ),
            )


TARGET_COLUMNS: dict[ProviderEntityType, str] = {
    ProviderEntityType.COMPETITION: "competition_id",
    ProviderEntityType.COMPETITION_SEASON: "competition_season_id",
    ProviderEntityType.TEAM: "team_id",
    ProviderEntityType.FIXTURE: "fixture_id",
}


@dataclass(frozen=True)
class ProviderMappingWrite:
    provider: str
    entity_type: ProviderEntityType
    provider_entity_id: str
    state: IdentityResolutionState
    mapping_version: str
    canonical_entity_id: UUID | None = None
    confidence: float | None = None
    evidence: dict[str, Any] | None = None


@dataclass(frozen=True)
class ProviderMappingWriteResult:
    state: IdentityResolutionState
    mapping_id: UUID | None
    reason: str


def _target_id(row: dict[str, Any]) -> UUID | None:
    return row[TARGET_COLUMNS[ProviderEntityType(row["entity_type"])]]


def write_provider_mapping(
    connection: psycopg.Connection[Any], mapping: ProviderMappingWrite
) -> ProviderMappingWriteResult:
    """Create a mapping once; a competing active target becomes a conflict result."""

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, entity_type, mapping_state, competition_id, competition_season_id,
                   team_id, fixture_id
            FROM provider_entity_mappings
            WHERE provider = %s AND entity_type = %s
              AND provider_entity_id = %s AND valid_to IS NULL
            FOR UPDATE
            """,
            (mapping.provider, mapping.entity_type.value, mapping.provider_entity_id),
        )
        existing = cursor.fetchone()
        if existing:
            existing_target = _target_id(existing)
            if (
                existing_target == mapping.canonical_entity_id
                and existing["mapping_state"] == mapping.state.value
            ):
                return ProviderMappingWriteResult(
                    mapping.state, existing["id"], "existing active mapping is idempotent"
                )
            return ProviderMappingWriteResult(
                IdentityResolutionState.CONFLICTED,
                existing["id"],
                "active provider identity already has a different mapping state or target",
            )

        target_values: dict[str, UUID | None] = {
            "competition_id": None,
            "competition_season_id": None,
            "team_id": None,
            "fixture_id": None,
        }
        if mapping.canonical_entity_id is not None:
            target_values[TARGET_COLUMNS[mapping.entity_type]] = mapping.canonical_entity_id
        cursor.execute(
            """
            INSERT INTO provider_entity_mappings (
                provider, entity_type, provider_entity_id, competition_id, competition_season_id,
                team_id, fixture_id, mapping_state, confidence, mapping_version, evidence
            ) VALUES (
                %(provider)s, %(entity_type)s, %(provider_entity_id)s, %(competition_id)s,
                %(competition_season_id)s, %(team_id)s, %(fixture_id)s, %(mapping_state)s,
                %(confidence)s, %(mapping_version)s, %(evidence)s::jsonb
            ) RETURNING id
            """,
            {
                "provider": mapping.provider,
                "entity_type": mapping.entity_type.value,
                "provider_entity_id": mapping.provider_entity_id,
                **target_values,
                "mapping_state": mapping.state.value,
                "confidence": mapping.confidence,
                "mapping_version": mapping.mapping_version,
                "evidence": json.dumps(mapping.evidence or {}, sort_keys=True),
            },
        )
        created = cursor.fetchone()
        return ProviderMappingWriteResult(mapping.state, created["id"], "created active mapping")
