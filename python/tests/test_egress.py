from __future__ import annotations

from dataclasses import replace

import pytest

from elevenvector_quantitative.egress import (
    EgressBand,
    QueryContract,
    classify_monthly_egress,
    estimate_transfer,
    require_bounded_contract,
)


def test_query_contract_requires_projection_and_bound() -> None:
    contract = QueryContract(
        workflow="today",
        purpose="compact current fixture cards",
        projection=("fixture_id", "kickoff"),
        row_bound=50,
        frequency="on demand",
    )
    assert require_bounded_contract(contract) == contract

    with pytest.raises(ValueError, match="row_bound"):
        require_bounded_contract(replace(contract, row_bound=0))


def test_transfer_estimate_is_projection_sensitive_and_local_only() -> None:
    rows = ({"fixture_id": "f1", "kickoff": "2026-08-20T12:00:00Z", "raw": "x" * 1000},)
    compact = estimate_transfer(rows, ("fixture_id", "kickoff"))
    wide = estimate_transfer(rows, ("fixture_id", "kickoff", "raw"))

    assert compact.rows == 1
    assert wide.estimated_bytes > compact.estimated_bytes
    assert wide.projected_columns[-1] == "raw"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, EgressBand.TARGET),
        (1_000_000_000, EgressBand.CEILING),
        (2_000_000_000, EgressBand.WARNING),
        (2_500_000_000, EgressBand.INVESTIGATION),
        (3_500_000_000, EgressBand.EMERGENCY),
        (4_000_000_000, EgressBand.HARD_LIMIT),
    ],
)
def test_monthly_egress_bands_are_fail_closed(value: int, expected: EgressBand) -> None:
    assert classify_monthly_egress(value) is expected
