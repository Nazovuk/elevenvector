"""Explicit, one-request-at-most provider smoke command; never part of CI."""
# ruff: noqa: E501

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from .acquisition import AcquisitionMode, AcquisitionService, QuotaPolicy, UrllibTransport
from .adapters import HighlightlyAdapter, OddsApiIoAdapter, TheOddsApiAdapter
from .config import inspect_environment, load_local_environment

PROVIDER_VARIABLES = {
    "odds_api_io": "ODDS_API_IO_KEY",
    "highlightly": "HIGHLIGHTLY_API_KEY",
    "the_odds_api": "THE_ODDS_API_KEY",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=sorted(PROVIDER_VARIABLES), required=True)
    parser.add_argument(
        "--live", action="store_true", help="allow exactly one free-tier provider request"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    environment = load_local_environment()
    variable = PROVIDER_VARIABLES[args.provider]
    readiness = {item.name: item for item in inspect_environment(environment)}[variable]
    state = "configured" if readiness.configured else "missing"
    print(f"provider: {args.provider}")
    print(f"credential: {state}")
    print("estimated_request_units: 1")
    print("monetary_cost_policy: FREE_ONLY (£0.00 overage permitted: no)")
    if not args.live:
        print("mode: dry-run (no network request made)")
        return 0
    if not readiness.configured:
        print("result: missing credential; no network request made")
        return 2

    service = AcquisitionService(
        UrllibTransport(),
        quota_policies={args.provider: QuotaPolicy(args.provider, reserve_units=0)},
    )
    mode = AcquisitionMode.LIVE_ALLOWED
    if args.provider == "odds_api_io":
        result = OddsApiIoAdapter(service, environment[variable]).william_hill_events(mode=mode)
    elif args.provider == "highlightly":
        result = HighlightlyAdapter(service, environment[variable]).matches(
            limit=1, date=datetime.now(UTC).date().isoformat(), mode=mode
        )
    else:
        result = TheOddsApiAdapter(service, environment[variable]).sports(mode=mode)
    print(f"result: {result.status.value}")
    print(f"http_status: {result.http_status}")
    print(f"quota_visibility: {result.quota.visibility.value}")
    return 0 if result.error is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
