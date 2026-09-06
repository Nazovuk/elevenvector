"""Governed competition-wide, single-page history recovery.

Authorization is an explicit package manifest, never a list of fixture/team IDs.
Receipts live with the immutable local research evidence; successful acquisition
is retained before ingestion so an interrupted replay cannot cause a second HTTP
request. A canonical request ledger remains authoritative if a receipt is lost.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from .acquisition import AcquisitionMode, AcquisitionRequest, AcquisitionStatus, response_hash
from .adapters import HighlightlyAdapter
from .ingestion import FixtureState, normalize_highlightly_result

SHARED_HISTORY_POLICY_VERSION = "governed-shared-history-v1.0.0"


@dataclass(frozen=True)
class HistoryPackage:
    competition_id: UUID
    provider_competition_id: str
    season: int
    provider_name: str
    limit: int = 100
    offset: int = 0

    @classmethod
    def from_registry(cls, row: dict[str, Any], season: int) -> HistoryPackage:
        if (
            row["provider"] != "highlightly"
            or row["registry_status"] != "ACTIVE"
            or not row["history_enabled"]
            or season not in row["available_seasons"]
        ):
            raise ValueError("history package is outside governed registry scope")
        return cls(
            UUID(str(row["competition_id"])),
            str(row["provider_competition_id"]),
            season,
            row["provider_name"],
        )

    def __post_init__(self):
        if (
            not self.provider_competition_id.strip()
            or not self.provider_name.strip()
            or self.season <= 0
            or not 1 <= self.limit <= 100
            or self.offset != 0
        ):
            raise ValueError("invalid bounded history package; pagination is not authorized")

    @property
    def fingerprint(self) -> str:
        return AcquisitionRequest(
            provider="highlightly",
            operation="matches",
            base_url="https://soccer.highlightly.net",
            path="/matches",
            query={
                "leagueId": self.provider_competition_id,
                "season": self.season,
                "limit": self.limit,
                "offset": self.offset,
            },
        ).fingerprint()

    def identity(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "competition_id": str(self.competition_id),
            "request_fingerprint": self.fingerprint,
        }


class HistoryReceipts:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)

    def read(self, package: HistoryPackage, kind: str) -> dict[str, Any] | None:
        path = self.directory / f"{package.fingerprint}.{kind}.json"
        if not path.exists():
            return None
        value = json.loads(path.read_text())
        if (
            value["package"] != package.identity()
            or value["policy"] != SHARED_HISTORY_POLICY_VERSION
        ):
            raise ValueError("receipt identity or policy mismatch")
        if kind == "acquired" and value["response_hash"] != response_hash(value["payload"]):
            raise ValueError("retained response hash mismatch")
        return value

    def write(self, package: HistoryPackage, kind: str, value: dict[str, Any]):
        path = self.directory / f"{package.fingerprint}.{kind}.json"
        with path.open("x") as handle:
            json.dump(
                {"package": package.identity(), "policy": SHARED_HISTORY_POLICY_VERSION, **value},
                handle,
                indent=2,
                sort_keys=True,
                default=str,
                allow_nan=False,
            )
            handle.write("\n")


def package_plan(
    package: HistoryPackage,
    receipts: HistoryReceipts,
    *,
    prior_request_exists: bool,
    retained_payload_exists: bool,
) -> str:
    if receipts.read(package, "complete"):
        return "COMPLETE"
    if receipts.read(package, "acquired") or retained_payload_exists:
        return "REPLAY_RETAINED"
    if prior_request_exists or receipts.read(package, "attempt"):
        return "BLOCKED_PRIOR_ATTEMPT_WITHOUT_RETAINED_EVIDENCE"
    return "REQUEST_REQUIRED"


def quota_preflight(*, used: int, requests: int, limit: int = 100, reserve: int = 20):
    if used < 0 or requests < 0 or limit <= 0 or reserve < 0 or used + requests > limit - reserve:
        raise ValueError("shared history wave would violate protected quota reserve")
    return {
        "used": used,
        "limit": limit,
        "reserve": reserve,
        "maximum_units": requests,
        "post_wave_remaining": limit - used - requests,
    }


def ingest_shared_rows(
    package: HistoryPackage,
    payload: Any,
    observed_at: datetime,
    ingest: Callable[[dict[str, Any], datetime], dict[str, Any]],
) -> dict[str, Any]:
    """Filter identity/finality before any write, then ingest every legitimate row."""
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or len(rows) > package.limit:
        raise ValueError("malformed or over-bound shared history response")
    counts: Counter[str] = Counter()
    results = []
    seen: set[str] = set()
    for row in rows:
        league = row.get("league", {}) if isinstance(row, dict) else {}
        if (
            str(league.get("id")) != package.provider_competition_id
            or str(league.get("season")) != str(package.season)
            or league.get("name") != package.provider_name
        ):
            counts["EXACT_COMPETITION_IDENTITY_MISMATCH"] += 1
            continue
        normalized = normalize_highlightly_result(row)
        if normalized.state is not FixtureState.COMPLETED:
            counts["NOT_COMPLETED_OR_UNSUPPORTED_RESULT_STATE"] += 1
            continue
        if normalized.home_score is None or normalized.away_score is None:
            counts["MISSING_FINAL_SCORE"] += 1
            continue
        if normalized.provider_fixture_id in seen:
            counts["DUPLICATE_PROVIDER_FIXTURE"] += 1
            continue
        seen.add(normalized.provider_fixture_id)
        result = ingest(row, observed_at)
        results.append({"provider_fixture_id": normalized.provider_fixture_id, **result})
    return {
        "provider_rows": len(rows),
        "completed_rows": len(results),
        "new_canonical": sum(r["new_result_versions"] for r in results),
        "already_canonical": sum(r["new_result_versions"] == 0 for r in results),
        "excluded": sum(counts.values()),
        "exclusion_reasons": dict(counts),
        "results": results,
    }


def execute_package(
    package: HistoryPackage,
    *,
    adapter: HighlightlyAdapter,
    receipts: HistoryReceipts,
    plan: str,
    ingest: Callable[[dict[str, Any], datetime], dict[str, Any]],
) -> dict[str, Any]:
    """One adapter call at most. Caller stops the wave on any failure."""
    if plan == "COMPLETE":
        return {"state": "COMPLETE", "repeat_requests": 0}
    if plan not in {"REQUEST_REQUIRED", "REPLAY_RETAINED"}:
        raise ValueError("package is not executable")
    if adapter.acquisition._max_attempts != 1:
        raise ValueError("shared history requires exactly one transport attempt")
    retained = receipts.read(package, "acquired")
    if retained is None:
        if plan != "REQUEST_REQUIRED":
            raise ValueError("retained canonical cache must be staged before replay")
        if not adapter.api_key or not adapter.api_key.strip():
            raise ValueError("Highlightly credential is not configured; no attempt started")
        # Persist the intent first. An ambiguous interruption is never retried.
        receipts.write(package, "attempt", {"state": "ATTEMPT_STARTED"})
        result = adapter.matches(
            league_id=package.provider_competition_id,
            season=package.season,
            limit=package.limit,
            offset=package.offset,
            mode=AcquisitionMode.FREE_ONLY,
        )
        if result.fingerprint != package.fingerprint:
            raise ValueError("adapter fingerprint differs from authorized package")
        if result.status not in {AcquisitionStatus.SUCCESS_DATA, AcquisitionStatus.SUCCESS_EMPTY}:
            receipts.write(
                package,
                "failed",
                {
                    "status": result.status.value,
                    "http_status": result.http_status,
                    "units": result.request_units,
                },
            )
            raise RuntimeError("shared history provider failure; stop remaining wave")
        receipts.write(
            package,
            "acquired",
            {
                "payload": result.payload,
                "response_hash": result.response_hash,
                "observed_at": result.observed_at,
                "http_status": result.http_status,
                "units": result.request_units,
                "cache_status": result.cache_state.value,
                "cost_gbp": 0,
                "retention_state": "LOCAL_EPHEMERAL",
            },
        )
        retained = receipts.read(package, "acquired")
    assert retained is not None
    report = ingest_shared_rows(
        package, retained["payload"], datetime.fromisoformat(retained["observed_at"]), ingest
    )
    receipts.write(
        package,
        "complete",
        {
            **report,
            "response_hash": retained["response_hash"],
            "source_observed_at": retained["observed_at"],
            "canonical_result_ids": sorted({r["result_id"] for r in report["results"]}),
        },
    )
    return report


class CanonicalHistoryIngestor:
    """Reuse M3 identity/result rules with exact existing-fixture verification."""

    def __init__(self, connection, package: HistoryPackage, target):
        self.connection, self.package, self.target = connection, package, target

    def __call__(self, row: dict[str, Any], source_observed_at: datetime) -> dict[str, Any]:
        from datetime import UTC

        from .bootstrap import persist_highlightly_fixture_for_target
        from .ingestion import HistoricalIngestionService

        c = self.connection
        now = datetime.now(UTC)
        kickoff = datetime.fromisoformat(row["date"].replace("Z", "+00:00"))
        if kickoff.tzinfo is None or kickoff >= now or source_observed_at > now:
            raise ValueError("invalid historical event or source observation time")
        with c.transaction():
            existing = c.execute(
                "SELECT m.fixture_id, s.competition_id, s.season_label, f.kickoff_at, "
                "hm.provider_entity_id, am.provider_entity_id, m.mapping_state "
                "FROM provider_entity_mappings m JOIN fixtures f ON f.id=m.fixture_id "
                "JOIN competition_seasons s ON s.id=f.competition_season_id "
                "LEFT JOIN provider_entity_mappings hm ON hm.team_id=f.home_team_id "
                "AND hm.provider='highlightly' AND hm.entity_type='TEAM' AND hm.valid_to IS NULL "
                "LEFT JOIN provider_entity_mappings am ON am.team_id=f.away_team_id "
                "AND am.provider='highlightly' AND am.entity_type='TEAM' AND am.valid_to IS NULL "
                "WHERE m.provider='highlightly' AND m.entity_type='FIXTURE' "
                "AND m.provider_entity_id=%s AND m.valid_to IS NULL LIMIT 2",
                (str(row["id"]),),
            ).fetchall()
            if len(existing) > 1:
                raise ValueError("ambiguous fixture identity")
            if existing:
                f = existing[0]
                if (
                    f[1] != self.package.competition_id
                    or f[2] != str(self.package.season)
                    or f[3] != kickoff
                    or f[4] != str(row["homeTeam"]["id"])
                    or f[5] != str(row["awayTeam"]["id"])
                    or f[6] not in {"VERIFIED", "AUTO_HIGH_CONFIDENCE"}
                ):
                    raise ValueError("existing fixture exact identity mismatch")
                fixture_id = f[0]
            else:
                fixture_id = persist_highlightly_fixture_for_target(c, row, self.target)
                if fixture_id is None:
                    raise ValueError("canonical fixture preparation failed")
            before = c.execute(
                "SELECT id, observed_at FROM fixture_results WHERE fixture_id=%s "
                "AND provider='highlightly' ORDER BY observed_at DESC,id LIMIT 101",
                (fixture_id,),
            ).fetchall()
            if len(before) == 101:
                raise ValueError("result version bound exceeded")
            normalized = normalize_highlightly_result(row)
            # A late replay may not replace newer evidence. An identical version
            # remains an idempotent no-op through the canonical content hash.
            from .ingestion import _hash

            content_hash = _hash(
                {
                    "home_score": normalized.home_score,
                    "away_score": normalized.away_score,
                    "finality": "FINAL",
                    "provider_fixture_id": normalized.provider_fixture_id,
                    "provider_observed_at": normalized.provider_observed_at,
                }
            )
            identical = c.execute(
                "SELECT id FROM fixture_results WHERE fixture_id=%s AND provider='highlightly' "
                "AND content_hash=%s LIMIT 1",
                (fixture_id, content_hash),
            ).fetchone()
            if not identical:
                if before and before[0][1] > source_observed_at:
                    raise ValueError("retained evidence predates a different canonical result")
                HistoricalIngestionService(c).ingest_completed_result(
                    fixture_id=fixture_id,
                    provider="highlightly",
                    match=row,
                    observed_at=source_observed_at,
                )
            result = c.execute(
                "SELECT r.id,f.home_team_id,f.away_team_id,r.created_at "
                "FROM fixture_results r JOIN fixtures f ON f.id=r.fixture_id "
                "WHERE r.fixture_id=%s AND r.provider='highlightly' AND r.content_hash=%s LIMIT 1",
                (fixture_id, content_hash),
            ).fetchone()
            return {
                "fixture_id": str(fixture_id),
                "result_id": str(result[0]),
                "home_team_id": str(result[1]),
                "away_team_id": str(result[2]),
                "canonical_created_at": result[3].isoformat(),
                "source_observed_at": source_observed_at.isoformat(),
                "new_result_versions": int(identical is None),
            }
