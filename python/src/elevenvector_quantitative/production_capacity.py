"""Deterministic M13.19 production-capacity calculations.

Inputs are explicit measured observations or declared operating-policy
assumptions.  The model performs no provider or database I/O.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import ceil


@dataclass(frozen=True)
class CapacityInputs:
    active_competitions_observed: int = 38
    maximum_target_competitions: int = 124
    observed_weekday_fixtures: int = 82
    observed_weekend_fixtures: int = 164
    observed_peak_fixtures: int = 89
    observed_seven_day_fixtures: int = 246
    observed_weekday_global_pages: int = 11
    observed_weekend_global_pages: int = 14
    observed_peak_global_pages: int = 8
    current_database_bytes: int = 31_965_184
    estimated_incremental_bytes_per_fixture: int = 32_000
    rich_evidence_fraction: float = 0.20
    market_priority_fraction: float = 0.20
    odds_api_io_batch_size: int = 10


def _validate(inputs: CapacityInputs) -> None:
    if inputs.active_competitions_observed < 1:
        raise ValueError("active competition denominator must be positive")
    if inputs.maximum_target_competitions < inputs.active_competitions_observed:
        raise ValueError("maximum target cannot be below observed active scope")
    if not 0 <= inputs.rich_evidence_fraction <= 1:
        raise ValueError("rich evidence fraction must be in [0,1]")
    if not 0 <= inputs.market_priority_fraction <= 1:
        raise ValueError("market priority fraction must be in [0,1]")
    if inputs.odds_api_io_batch_size < 1:
        raise ValueError("batch size must be positive")


def build_capacity_model(inputs: CapacityInputs = CapacityInputs()) -> dict[str, object]:
    _validate(inputs)
    scale = inputs.maximum_target_competitions / inputs.active_competitions_observed
    weekday = ceil((inputs.observed_weekday_fixtures / 5) * scale)
    weekend = ceil((inputs.observed_weekend_fixtures / 2) * scale)
    peak = ceil(inputs.observed_peak_fixtures * scale)
    seven_day = ceil(inputs.observed_seven_day_fixtures * scale)

    weekday_pages = max(1, ceil(inputs.observed_weekday_global_pages / 5))
    weekend_pages = max(1, ceil(inputs.observed_weekend_global_pages / 2))
    peak_pages = inputs.observed_peak_global_pages

    # Lean: two useful schedule/status passes. Full: four intraday passes.
    fixture_discovery = {
        "naive_bootstrap_per_run": 80,
        "lean_typical": weekday_pages * 3,
        "lean_weekend": weekend_pages * 2,
        "lean_peak": peak_pages * 2,
        "full_typical": weekday_pages * 6,
        "full_weekend": weekend_pages * 4,
        "full_peak": peak_pages * 4,
    }
    rich = {
        "typical": ceil(weekday * inputs.rich_evidence_fraction),
        "weekend": ceil(weekend * inputs.rich_evidence_fraction),
        "peak": ceil(peak * inputs.rich_evidence_fraction),
    }
    monthly_fixture_discovery = ceil(
        (fixture_discovery["full_typical"] * 5 + fixture_discovery["full_weekend"] * 2) * 52 / 12
    )
    monthly_rich = ceil((rich["typical"] * 5 + rich["weekend"] * 2) * 52 / 12)

    prioritized = {
        "typical": ceil(weekday * inputs.market_priority_fraction),
        "weekend": ceil(weekend * inputs.market_priority_fraction),
        "peak": ceil(peak * inputs.market_priority_fraction),
    }

    def odds_api_io_units(fixtures: int, refreshes: int) -> int:
        if fixtures == 0:
            return 0
        # One event-discovery request plus multi-event batches per refresh.
        return refreshes * (1 + ceil(fixtures / inputs.odds_api_io_batch_size))

    odds_typical = odds_api_io_units(prioritized["typical"], 2)
    odds_weekend = odds_api_io_units(prioritized["weekend"], 2)
    odds_peak = odds_api_io_units(prioritized["peak"], 4)
    odds_monthly = ceil((odds_typical * 5 + odds_weekend * 2) * 52 / 12)

    # Scarce fallback is capped to five governed sport keys and one h2h/UK
    # credit per key. It is not a per-fixture fan-out.
    toa_typical = min(3, prioritized["typical"])
    toa_weekend = min(5, prioritized["weekend"])
    toa_peak = min(5, prioritized["peak"])
    toa_monthly_lean = ceil((toa_typical * 5 + toa_weekend * 2) * 52 / 12)
    toa_monthly_full = toa_monthly_lean * 4

    monthly_fixtures = ceil((weekday * 5 + weekend * 2) * 52 / 12)
    storage = {
        months: inputs.current_database_bytes
        + monthly_fixtures * months * inputs.estimated_incremental_bytes_per_fixture
        for months in (1, 6, 12)
    }

    return {
        "inputs": asdict(inputs),
        "scope_scale": round(scale, 4),
        "fixture_volume": {
            "typical_weekday": weekday,
            "typical_weekend": weekend,
            "peak_day": peak,
            "seven_day_horizon": seven_day,
            "monthly_activations": monthly_fixtures,
        },
        "highlightly": {
            "minimum_product": fixture_discovery,
            "analysed_product_extra_units": 0,
            "rich_product_extra_units": rich,
            "full_typical_units": fixture_discovery["full_typical"] + rich["typical"],
            "full_weekend_units": fixture_discovery["full_weekend"] + rich["weekend"],
            "full_peak_units": fixture_discovery["full_peak"] + rich["peak"],
            "full_monthly_units": monthly_fixture_discovery + monthly_rich,
        },
        "odds_api_io": {
            "prioritized_fixtures": prioritized,
            "typical_daily_units": odds_typical,
            "weekend_daily_units": odds_weekend,
            "peak_daily_units": odds_peak,
            "weekly_units": odds_typical * 5 + odds_weekend * 2,
            "monthly_units": odds_monthly,
        },
        "the_odds_api": {
            "typical_daily_credits": toa_typical,
            "weekend_daily_credits": toa_weekend,
            "peak_daily_credits": toa_peak,
            "lean_monthly_credits": toa_monthly_lean,
            "full_monthly_credits": toa_monthly_full,
            "reserve_credits": 250,
        },
        "database": {
            "bytes_per_activation": inputs.estimated_incremental_bytes_per_fixture,
            "30_day_bytes": storage[1],
            "6_month_bytes": storage[6],
            "12_month_bytes": storage[12],
        },
        "prospective_capture_provider_units": 0,
    }
