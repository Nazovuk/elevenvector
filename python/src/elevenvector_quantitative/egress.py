"""Pure helpers for bounded database-read contracts and transfer estimates.

The byte estimate is an application-payload estimate, not a Neon billing
counter. It exists to make query reviews and local tests reproducible without
connecting to a hosted database.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class EgressBand(StrEnum):
    TARGET = "TARGET"
    CEILING = "CEILING"
    WARNING = "WARNING"
    INVESTIGATION = "INVESTIGATION"
    EMERGENCY = "EMERGENCY"
    HARD_LIMIT = "HARD_LIMIT"


MONTHLY_EGRESS_TARGET_BYTES = 1_000_000_000
MONTHLY_EGRESS_CEILING_BYTES = 2_000_000_000
MONTHLY_EGRESS_WARNING_BYTES = 2_500_000_000
MONTHLY_EGRESS_INVESTIGATION_BYTES = 3_500_000_000
MONTHLY_EGRESS_EMERGENCY_BYTES = 4_000_000_000
MONTHLY_EGRESS_HARD_LIMIT_BYTES = 5_000_000_000


@dataclass(frozen=True)
class QueryContract:
    """Required review metadata for one read workload."""

    workflow: str
    purpose: str
    projection: tuple[str, ...]
    row_bound: int
    frequency: str
    environment: str = "local-or-read-replica"
    json_columns_allowed: tuple[str, ...] = ()


@dataclass(frozen=True)
class TransferEstimate:
    rows: int
    projected_columns: tuple[str, ...]
    estimated_bytes: int
    method: str = "UTF-8 JSON application-payload estimate"


def require_bounded_contract(contract: QueryContract) -> QueryContract:
    """Fail closed when a query contract does not define a bounded read."""

    if not contract.workflow.strip():
        raise ValueError("query contract workflow is required")
    if not contract.purpose.strip():
        raise ValueError("query contract purpose is required")
    if not contract.frequency.strip():
        raise ValueError("query contract frequency is required")
    if contract.row_bound <= 0:
        raise ValueError("query contract row_bound must be positive")
    if not contract.projection or any(not column.strip() for column in contract.projection):
        raise ValueError("query contract requires an explicit projection")
    unknown_json_columns = set(contract.json_columns_allowed) - set(contract.projection)
    if unknown_json_columns:
        raise ValueError("json_columns_allowed must be a subset of projection")
    return contract


def estimate_transfer(
    rows: Sequence[Mapping[str, Any]],
    projected_columns: Sequence[str],
) -> TransferEstimate:
    """Estimate bytes for selected columns without querying or mutating a DB."""

    projection = tuple(projected_columns)
    if not projection:
        raise ValueError("an explicit projection is required")
    selected = [{column: row.get(column) for column in projection} for row in rows]
    encoded = json.dumps(selected, separators=(",", ":"), sort_keys=True, default=str)
    return TransferEstimate(
        rows=len(rows),
        projected_columns=projection,
        estimated_bytes=len(encoded.encode("utf-8")),
    )


def classify_monthly_egress(estimated_bytes: int) -> EgressBand:
    if estimated_bytes < 0:
        raise ValueError("estimated egress cannot be negative")
    if estimated_bytes < MONTHLY_EGRESS_TARGET_BYTES:
        return EgressBand.TARGET
    if estimated_bytes < MONTHLY_EGRESS_CEILING_BYTES:
        return EgressBand.CEILING
    if estimated_bytes < MONTHLY_EGRESS_WARNING_BYTES:
        return EgressBand.WARNING
    if estimated_bytes < MONTHLY_EGRESS_INVESTIGATION_BYTES:
        return EgressBand.INVESTIGATION
    if estimated_bytes < MONTHLY_EGRESS_EMERGENCY_BYTES:
        return EgressBand.EMERGENCY
    return EgressBand.HARD_LIMIT
