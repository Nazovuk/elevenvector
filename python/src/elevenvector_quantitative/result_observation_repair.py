"""Explicit, bounded append-only result observation corrections; never scheduled.

The caller owns authorization and supplies a separately approved manifest digest.
PLAN is read-only. APPLY takes one transaction and never updates/deletes evidence.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .acquisition import response_hash
from .ingestion import normalize_highlightly_result

POLICY = "result-observation-time-correction-v1.0.0"
MAX_RESULTS = 6
RESULT_COLUMNS = (
    "id,fixture_id,home_score,away_score,result_finality,provider,provider_fixture_id,"
    "provider_observed_at,observed_at,normalizer_version,content_hash,"
    "supersedes_result_id,created_at"
)
AVAILABILITY_COLUMNS = (
    "id,source_domain,source_record_id,fixture_id,ingested_at,source_observed_at,"
    "event_effective_at,model_available_at,availability_basis,temporal_policy_version,"
    "derivation_detail,created_at"
)


def digest(value: Any) -> str:
    def canonical(v):
        if isinstance(v, dict):
            return {k: canonical(item) for k, item in v.items()}
        if isinstance(v, (list, tuple)):
            return [canonical(item) for item in v]
        if isinstance(v, str) and len(v) >= 20 and v[4] == "-" and v[10] in "T ":
            v = datetime.fromisoformat(v)
        if isinstance(v, datetime):
            if v.tzinfo is None:
                raise ValueError("REPAIR_NAIVE_TIMESTAMP")
            return v.astimezone(UTC).isoformat()
        return v

    return hashlib.sha256(
        json.dumps(canonical(value), sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def correction(row: dict, source: dict) -> dict:
    evidence = {
        "policy": POLICY,
        "supersedes_result_id": str(row["id"]),
        "prior_content_hash": row["content_hash"],
        "observed_at": source["observed_at"],
        "request_fingerprint": source["request_fingerprint"],
        "response_hash": source["response_hash"],
    }
    content_hash = digest(evidence)
    return {
        "id": str(uuid5(NAMESPACE_URL, POLICY + ":" + content_hash)),
        "content_hash": content_hash,
        "observed_at": source["observed_at"],
        "supersedes_result_id": str(row["id"]),
        "evidence": evidence,
    }


def _rows(connection, statement, params=(), *, limit=1):
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(statement, params).fetchall()
    if len(rows) > limit:
        raise ValueError("REPAIR_READ_BOUND_EXCEEDED")
    return rows


def _one(connection, statement, params=()):
    rows = _rows(connection, statement, params)
    if len(rows) != 1:
        raise ValueError("REPAIR_AUTHORITY_MISSING")
    return rows[0]


def plan(connection, manifest: dict, expected_digest: str) -> list[dict]:
    """Attest full preimages and retained exact-identity evidence; no provider IO."""
    entries = manifest["entries"]
    source = manifest["source"]
    if (
        digest(manifest) != expected_digest
        or manifest["policy"] != POLICY
        or not 1 <= len(entries) <= MAX_RESULTS
        or len({r["result"]["id"] for r in entries}) != len(entries)
        or len({r["result"]["fixture_id"] for r in entries}) != len(entries)
    ):
        raise ValueError("REPAIR_MANIFEST_AUTHORITY_INVALID")
    receipt = _one(
        connection,
        "SELECT request_fingerprint,response_hash,requested_at,http_status,provider "
        "FROM provider_requests WHERE id=%s LIMIT 1",
        (source["provider_request_id"],),
    )
    if (
        receipt["request_fingerprint"] != source["request_fingerprint"]
        or receipt["response_hash"] != source["response_hash"]
        or receipt["requested_at"] != datetime.fromisoformat(source["observed_at"])
        or receipt["http_status"] != 200
        or receipt["provider"] != "highlightly"
    ):
        raise ValueError("REPAIR_RECEIPT_MISMATCH")
    size = _one(
        connection,
        "SELECT octet_length(payload::text) AS bytes FROM provider_response_versions "
        "WHERE request_fingerprint=%s AND response_hash=%s LIMIT 1",
        (source["request_fingerprint"], source["response_hash"]),
    )
    if not 0 < size["bytes"] <= 100_000:
        raise ValueError("REPAIR_RETAINED_RESPONSE_BOUND")
    cache = _one(
        connection,
        "SELECT payload,response_hash,observed_at FROM provider_response_versions "
        "WHERE request_fingerprint=%s AND response_hash=%s LIMIT 1",
        (source["request_fingerprint"], source["response_hash"]),
    )
    if (
        cache["response_hash"] != source["response_hash"]
        or response_hash(cache["payload"]) != source["response_hash"]
        or cache["observed_at"] != datetime.fromisoformat(source["observed_at"])
    ):
        raise ValueError("REPAIR_RETAINED_RESPONSE_MISMATCH")
    matches = cache["payload"]["data"]
    if len(matches) > 100:
        raise ValueError("REPAIR_RETAINED_RESPONSE_BOUND")
    result = []
    for entry in entries:
        old, availability = entry["result"], entry["availability"]
        actual = _one(
            connection,
            f"SELECT {RESULT_COLUMNS} FROM fixture_results WHERE id=%s LIMIT 1",
            (old["id"],),
        )
        actual_availability = _one(
            connection,
            f"SELECT {AVAILABILITY_COLUMNS} FROM historical_evidence_availability "
            "WHERE source_domain='RESULT' AND source_record_id=%s LIMIT 1",
            (old["id"],),
        )
        if digest(actual) != digest(old) or digest(actual_availability) != digest(availability):
            raise ValueError("REPAIR_PREIMAGE_DRIFT")
        if (
            old["provider"] != "highlightly"
            or old["result_finality"] != "FINAL"
            or old["supersedes_result_id"] is not None
            or availability["availability_basis"] != "DERIVED_COMPLETED_FIXTURE_SETTLEMENT"
            or datetime.fromisoformat(source["observed_at"])
            >= datetime.fromisoformat(old["observed_at"])
        ):
            raise ValueError("REPAIR_TEMPORAL_SCOPE_INVALID")
        fixture = _one(
            connection,
            "SELECT f.id,f.kickoff_at,f.fixture_status,hm.provider_entity_id AS home_id,"
            "am.provider_entity_id AS away_id,fm.provider_entity_id AS provider_id "
            "FROM fixtures f JOIN provider_entity_mappings fm ON fm.fixture_id=f.id "
            "AND fm.provider='highlightly' AND fm.entity_type='FIXTURE' AND fm.valid_to IS NULL "
            "JOIN provider_entity_mappings hm ON hm.team_id=f.home_team_id "
            "AND hm.provider='highlightly' AND hm.entity_type='TEAM' AND hm.valid_to IS NULL "
            "JOIN provider_entity_mappings am ON am.team_id=f.away_team_id "
            "AND am.provider='highlightly' AND am.entity_type='TEAM' AND am.valid_to IS NULL "
            "WHERE f.id=%s AND fm.mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE',"
            "'AUTO_PROVISIONAL') AND hm.mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE',"
            "'AUTO_PROVISIONAL') AND am.mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE',"
            "'AUTO_PROVISIONAL') LIMIT 2",
            (old["fixture_id"],),
        )
        selected = [m for m in matches if str(m["id"]) == old["provider_fixture_id"]]
        if len(selected) != 1 or digest(selected[0]) != digest(entry["match"]):
            raise ValueError("REPAIR_SOURCE_IDENTITY_MISMATCH")
        match = selected[0]
        normalized = normalize_highlightly_result(match)
        if (
            fixture["provider_id"] != old["provider_fixture_id"]
            or fixture["home_id"] != str(match["homeTeam"]["id"])
            or fixture["away_id"] != str(match["awayTeam"]["id"])
            or fixture["fixture_status"] != "COMPLETED"
            or fixture["kickoff_at"] != datetime.fromisoformat(match["date"].replace("Z", "+00:00"))
            or normalized.home_score != old["home_score"]
            or normalized.away_score != old["away_score"]
            or normalized.provider_observed_at != actual["provider_observed_at"]
        ):
            raise ValueError("REPAIR_SOURCE_IDENTITY_MISMATCH")
        new = correction(old, source)
        current = _one(
            connection,
            "SELECT id FROM fixture_current_results WHERE fixture_id=%s AND provider=%s LIMIT 2",
            (old["fixture_id"], old["provider"]),
        )
        if str(current["id"]) not in (old["id"], new["id"]):
            raise ValueError("REPAIR_CURRENT_RESULT_DRIFT")
        replacements = _rows(
            connection,
            f"SELECT {RESULT_COLUMNS} FROM fixture_results "
            "WHERE supersedes_result_id=%s OR id=%s LIMIT 2",
            (old["id"], new["id"]),
        )
        if replacements:
            expected = {**old, **{k: v for k, v in new.items() if k != "evidence"}}
            expected.pop("created_at")
            replacement = dict(replacements[0])
            replacement.pop("created_at")
            if digest(replacement) != digest(expected):
                raise ValueError("REPAIR_REPLACEMENT_DRIFT")
            saved = _one(
                connection,
                f"SELECT {AVAILABILITY_COLUMNS} FROM historical_evidence_availability "
                "WHERE source_domain='RESULT' AND source_record_id=%s LIMIT 1",
                (new["id"],),
            )
            detail = saved["derivation_detail"]
            if (
                detail.get("observation_time_correction") != new["evidence"]
                or detail.get("manifest_sha256") != expected_digest
                or any(
                    digest(saved[k]) != digest(availability[k])
                    for k in (
                        "model_available_at",
                        "event_effective_at",
                        "source_observed_at",
                        "availability_basis",
                        "temporal_policy_version",
                    )
                )
            ):
                raise ValueError("REPAIR_AVAILABILITY_DRIFT")
        result.append({"state": "ALREADY_APPLIED" if replacements else "PENDING", **new})
    if any(r["state"] == "PENDING" for r in result):
        # This narrow policy is qualified only when no persisted downstream work
        # could have consumed the affected evidence. A drift requires a new review.
        for table, timestamp in (
            ("feature_snapshots", "created_at"),
            ("prediction_snapshots", "created_at"),
            ("prospective_observations", "inserted_at"),
            ("prospective_outcomes", "created_at"),
            ("decision_snapshots", "created_at"),
            ("model_artifacts", "created_at"),
        ):
            found = _one(
                connection,
                f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {timestamp}>=%s LIMIT 1) "
                "AS found LIMIT 1",
                (source["observed_at"],),
            )
            if found["found"]:
                raise ValueError("REPAIR_DOWNSTREAM_REVIEW_REQUIRED")
    return result


def apply(connection, manifest: dict, expected_digest: str) -> list[dict]:
    """Only explicitly invoked governed tooling may call this; caller must authorize it."""
    with connection.transaction():
        # Short maintenance transaction prevents concurrent result supersession branches.
        connection.execute("SET LOCAL lock_timeout='3s'")
        connection.execute("SET LOCAL statement_timeout='10s'")
        connection.execute("LOCK TABLE fixture_results IN SHARE ROW EXCLUSIVE MODE")
        planned = plan(connection, manifest, expected_digest)
        for entry, new in zip(manifest["entries"], planned, strict=True):
            if new["state"] == "ALREADY_APPLIED":
                continue
            old, availability = entry["result"], entry["availability"]
            connection.execute(
                "INSERT INTO fixture_results(id,fixture_id,home_score,away_score,result_finality,"
                "provider,provider_fixture_id,provider_observed_at,observed_at,normalizer_version,"
                "content_hash,supersedes_result_id) VALUES "
                "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    new["id"],
                    old["fixture_id"],
                    old["home_score"],
                    old["away_score"],
                    old["result_finality"],
                    old["provider"],
                    old["provider_fixture_id"],
                    old["provider_observed_at"],
                    new["observed_at"],
                    old["normalizer_version"],
                    new["content_hash"],
                    old["id"],
                ),
            )
            connection.execute(
                "INSERT INTO historical_evidence_availability(source_domain,source_record_id,"
                "fixture_id,ingested_at,source_observed_at,event_effective_at,model_available_at,"
                "availability_basis,temporal_policy_version,derivation_detail) "
                "VALUES ('RESULT',%s,%s,CURRENT_TIMESTAMP,%s,%s,%s,%s,%s,%s)",
                (
                    new["id"],
                    old["fixture_id"],
                    availability["source_observed_at"],
                    availability["event_effective_at"],
                    availability["model_available_at"],
                    availability["availability_basis"],
                    availability["temporal_policy_version"],
                    Jsonb(
                        {
                            **availability["derivation_detail"],
                            "observation_time_correction": new["evidence"],
                            "manifest_sha256": expected_digest,
                            "supersedes_availability_id": availability["id"],
                        }
                    ),
                ),
            )
        return planned
