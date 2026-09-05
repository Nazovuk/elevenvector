"""Provider operation builders that can only execute through AcquisitionService.

These adapters intentionally preserve provider-shaped payloads.  M3 owns
canonical football-history ingestion and normalisation.
"""
# ruff: noqa: E501

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from .acquisition import (
    AcquisitionMode,
    AcquisitionRequest,
    AcquisitionResult,
    AcquisitionService,
    CachePolicy,
    RequestPriority,
)

WILLIAM_HILL_KEY = "williamhill"
ODDS_API_IO_WILLIAM_HILL_NAME = "William Hill"


class ProviderConfigurationError(RuntimeError):
    """Credential readiness error that deliberately contains no credential value."""


def _non_empty(value: str | None, name: str) -> str:
    if not value or not value.strip():
        raise ProviderConfigurationError(f"{name} is missing")
    return value.strip()


@dataclass(frozen=True)
class OddsApiIoAdapter:
    acquisition: AcquisitionService
    api_key: str | None
    base_url: str = "https://api.odds-api.io/v3"

    def william_hill_events(
        self,
        *,
        league_id: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        mode: AcquisitionMode = AcquisitionMode.OFFLINE,
    ) -> AcquisitionResult:
        query: dict[str, str] = {
            "sport": "football",
            "bookmaker": ODDS_API_IO_WILLIAM_HILL_NAME,
        }
        if league_id:
            query["leagueId"] = league_id
        if from_date:
            query["from"] = from_date
        if to_date:
            query["to"] = to_date
        return self.acquisition.acquire(
            self._request("william_hill_event_discovery", "/events", query, mode)
        )

    def william_hill_moneyline(
        self,
        event_ids: tuple[str, ...],
        *,
        mode: AcquisitionMode = AcquisitionMode.OFFLINE,
    ) -> AcquisitionResult:
        if not event_ids or len(event_ids) > 10:
            raise ValueError("event_ids must contain between one and ten provider event IDs")
        return self.acquisition.acquire(
            self._request(
                "william_hill_moneyline",
                "/odds/multi",
                {
                    "eventIds": ",".join(event_ids),
                    "bookmakers": ODDS_API_IO_WILLIAM_HILL_NAME,
                },
                mode,
            )
        )

    def _request(
        self, operation: str, path: str, query: Mapping[str, str], mode: AcquisitionMode
    ) -> AcquisitionRequest:
        return AcquisitionRequest(
            provider="odds_api_io",
            operation=operation,
            base_url=self.base_url,
            path=path,
            query=query,
            api_version="v3",
            reason="william_hill_evidence",
            mode=mode,
            cache_policy=CachePolicy(
                timedelta(minutes=30), retain_payload=True, retention_state="LOCAL_EPHEMERAL"
            ),
            secret_query={"apiKey": _non_empty(self.api_key, "ODDS_API_IO_KEY")},
        )


@dataclass(frozen=True)
class HighlightlyAdapter:
    acquisition: AcquisitionService
    api_key: str | None
    base_url: str = "https://soccer.highlightly.net"

    def leagues(
        self,
        *,
        limit: int,
        offset: int = 0,
        season: int | None = None,
        country_code: str | None = None,
        country_name: str | None = None,
        league_name: str | None = None,
        mode: AcquisitionMode = AcquisitionMode.OFFLINE,
    ) -> AcquisitionResult:
        """Discover exact provider league identities through governed acquisition."""

        if limit < 1 or offset < 0:
            raise ValueError("limit must be positive and offset cannot be negative")
        query: dict[str, str | int] = {"limit": limit, "offset": offset}
        if season is not None:
            query["season"] = season
        if country_code:
            query["countryCode"] = _non_empty(country_code, "country_code")
        if country_name:
            query["countryName"] = _non_empty(country_name, "country_name")
        if league_name:
            query["leagueName"] = _non_empty(league_name, "league_name")
        return self._execute("leagues", "/leagues", query, mode)

    def matches(
        self,
        *,
        limit: int,
        offset: int = 0,
        date: str | None = None,
        league_id: str | None = None,
        home_team_id: str | None = None,
        away_team_id: str | None = None,
        country_code: str | None = None,
        country_name: str | None = None,
        season: int | None = None,
        timezone: str | None = None,
        mode: AcquisitionMode = AcquisitionMode.OFFLINE,
    ) -> AcquisitionResult:
        if limit < 1 or offset < 0:
            raise ValueError("limit must be positive and offset cannot be negative")
        query: dict[str, str | int] = {"limit": limit, "offset": offset}
        if date:
            query["date"] = date
        if league_id:
            query["leagueId"] = league_id
        if home_team_id:
            query["homeTeamId"] = home_team_id
        if away_team_id:
            query["awayTeamId"] = away_team_id
        if country_code:
            query["countryCode"] = _non_empty(country_code, "country_code")
        if country_name:
            query["countryName"] = _non_empty(country_name, "country_name")
        if season is not None:
            query["season"] = season
        if timezone:
            query["timezone"] = _non_empty(timezone, "timezone")
        return self._execute("matches", "/matches", query, mode)

    def match_detail(
        self, match_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "match_detail", f"/matches/{_non_empty(match_id, 'match_id')}", {}, mode
        )

    def fixture_status(
        self, match_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        """Exact-ID provenance lookup; same documented route, separate quota audit reason."""
        match_id = _non_empty(match_id, "match_id")
        if not match_id.isascii() or not match_id.isdecimal():
            raise ValueError("exact fixture ID must be a positive decimal provider ID")
        if int(match_id) <= 0:
            raise ValueError("exact fixture ID must be positive")
        return self.acquisition.acquire(
            AcquisitionRequest(
                provider="highlightly",
                operation="match_detail",
                base_url=self.base_url,
                path=f"/matches/{match_id}",
                query={},
                reason="stale_fixture_provenance",
                mode=mode,
                cache_policy=CachePolicy(timedelta(days=7), retain_payload=True),
                secret_headers={"x-rapidapi-key": _non_empty(self.api_key, "HIGHLIGHTLY_API_KEY")},
            )
        )

    def lineups(
        self, match_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute("lineups", f"/lineups/{_non_empty(match_id, 'match_id')}", {}, mode)

    def statistics(
        self, match_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "statistics", f"/statistics/{_non_empty(match_id, 'match_id')}", {}, mode
        )

    def box_score(
        self, match_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "box_score", f"/box-score/{_non_empty(match_id, 'match_id')}", {}, mode
        )

    def team_last_five(
        self, team_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "team_last_five", "/last-five-games", {"teamId": _non_empty(team_id, "team_id")}, mode
        )

    def player_summary(
        self, player_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "player_summary", f"/players/{_non_empty(player_id, 'player_id')}", {}, mode
        )

    def player_statistics(
        self, player_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "player_statistics",
            f"/players/{_non_empty(player_id, 'player_id')}/statistics",
            {},
            mode,
        )

    def head_to_head(
        self, team_one_id: str, team_two_id: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "head_to_head",
            "/head-2-head",
            {
                "teamIdOne": _non_empty(team_one_id, "team_one_id"),
                "teamIdTwo": _non_empty(team_two_id, "team_two_id"),
            },
            mode,
        )

    def team_statistics(
        self, team_id: str, from_date: str, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE
    ) -> AcquisitionResult:
        return self._execute(
            "team_statistics",
            f"/teams/statistics/{_non_empty(team_id, 'team_id')}",
            {
                "fromDate": _non_empty(from_date, "from_date"),
            },
            mode,
        )

    def _execute(
        self, operation: str, path: str, query: Mapping[str, Any], mode: AcquisitionMode
    ) -> AcquisitionResult:
        return self.acquisition.acquire(
            AcquisitionRequest(
                provider="highlightly",
                operation=operation,
                base_url=self.base_url,
                path=path,
                query=query,
                reason="structured_football_evidence",
                mode=mode,
                cache_policy=CachePolicy(
                    timedelta(minutes=30), retain_payload=True, retention_state="LOCAL_EPHEMERAL"
                ),
                secret_headers={"x-rapidapi-key": _non_empty(self.api_key, "HIGHLIGHTLY_API_KEY")},
            )
        )


@dataclass(frozen=True)
class TheOddsApiAdapter:
    acquisition: AcquisitionService
    api_key: str | None
    base_url: str = "https://api.the-odds-api.com/v4"

    def sports(self, *, mode: AcquisitionMode = AcquisitionMode.OFFLINE) -> AcquisitionResult:
        return self._execute("supported_sports", "/sports", {}, mode, RequestPriority.LOW)

    def william_hill_odds(
        self,
        sport_key: str,
        markets: tuple[str, ...],
        *,
        event_id: str | None = None,
        mode: AcquisitionMode = AcquisitionMode.OFFLINE,
        priority: RequestPriority = RequestPriority.NORMAL,
    ) -> AcquisitionResult:
        allowed = {"h2h", "btts", "totals"}
        if not markets or not set(markets) <= allowed:
            raise ValueError("markets must contain only h2h, btts, or totals")
        path = f"/sports/{_non_empty(sport_key, 'sport_key')}"
        path += f"/events/{_non_empty(event_id, 'event_id')}/odds" if event_id else "/odds"
        return self._execute(
            "william_hill_event_odds" if event_id else "william_hill_odds",
            path,
            {
                "regions": "uk",
                "bookmakers": WILLIAM_HILL_KEY,
                "markets": ",".join(markets),
                "oddsFormat": "decimal",
            },
            mode,
            priority,
        )

    def _execute(
        self,
        operation: str,
        path: str,
        query: Mapping[str, str],
        mode: AcquisitionMode,
        priority: RequestPriority,
    ) -> AcquisitionResult:
        return self.acquisition.acquire(
            AcquisitionRequest(
                provider="the_odds_api",
                operation=operation,
                base_url=self.base_url,
                path=path,
                query=query,
                api_version="v4",
                reason="selective_william_hill_market",
                mode=mode,
                priority=priority,
                expected_units=1,
                cache_policy=CachePolicy(
                    timedelta(minutes=15), retain_payload=True, retention_state="LOCAL_EPHEMERAL"
                ),
                secret_query={"apiKey": _non_empty(self.api_key, "THE_ODDS_API_KEY")},
            )
        )


def william_hill_markets(payload: Any) -> list[dict[str, Any]]:
    """Return only exact William Hill provider market records without consensus conversion."""

    events = payload if isinstance(payload, list) else [payload]
    records: list[dict[str, Any]] = []
    for event in events:
        if not isinstance(event, Mapping):
            continue
        for bookmaker in event.get("bookmakers", []):
            if (
                not isinstance(bookmaker, Mapping)
                or str(bookmaker.get("key", "")).lower() != WILLIAM_HILL_KEY
            ):
                continue
            for market in bookmaker.get("markets", []):
                if isinstance(market, Mapping):
                    records.append(
                        {
                            "provider_event_id": event.get("id"),
                            "bookmaker_key": bookmaker.get("key"),
                            "bookmaker_name": bookmaker.get("title"),
                            "provider_updated_at": bookmaker.get("last_update"),
                            "market": market.get("key"),
                            "outcomes": market.get("outcomes", []),
                        }
                    )
    return records
