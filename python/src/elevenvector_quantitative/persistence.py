"""Thin PostgreSQL primitives for M1 identity-mapping persistence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .identity import IdentityResolutionState, ProviderEntityType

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
