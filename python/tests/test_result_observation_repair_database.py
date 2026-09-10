"""Exact six-row disposable rehearsal and generic fail-closed repair qualification."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from test_scheduler_budget_database import database as database

from elevenvector_quantitative.acquisition import response_hash
from elevenvector_quantitative.features import CutoffSafeEvidenceStore
from elevenvector_quantitative.ingestion import (
    HistoricalIngestionService,
    normalize_highlightly_result,
)
from elevenvector_quantitative.research import ResearchDatasetBuilder
from elevenvector_quantitative.result_observation_repair import apply, digest, plan

pytestmark = pytest.mark.database
MANIFEST = (
    Path(__file__).resolve().parents[2]
    / "docs/qualification/m13_51g/production-repair-manifest.json"
)


def insert(c, table, row):
    c.execute(
        sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, row)),
            sql.SQL(",").join(sql.Placeholder() for _ in row),
        ),
        [Jsonb(v) if isinstance(v, (dict, list)) else v for v in row.values()],
    )


def seed(c, *, exact=False):
    manifest = json.loads(MANIFEST.read_text())
    if exact:
        capture = Path(os.environ["M1351G_CAPTURE"])
        payload = json.loads(capture.read_text())["cache"]["payload"]
    else:
        # CI needs no private capture: same preimages with a synthetic six-match response.
        payload = {"data": [e["match"] for e in manifest["entries"]]}
        manifest["source"]["response_hash"] = response_hash(payload)
    source = manifest["source"]
    seasons, teams = set(), set()
    for entry in manifest["entries"]:
        f = entry["fixture"]
        if f["competition_season_id"] not in seasons:
            comp = uuid4()
            insert(
                c,
                "competitions",
                {"id": comp, "canonical_name": str(comp), "competition_type": "DOMESTIC_LEAGUE"},
            )
            insert(
                c,
                "competition_seasons",
                {"id": f["competition_season_id"], "competition_id": comp, "season_label": "2026"},
            )
            seasons.add(f["competition_season_id"])
        for side in ("home", "away"):
            team = f[side + "_team_id"]
            if team not in teams:
                insert(c, "teams", {"id": team, "canonical_name": team, "team_class": "SENIOR_MEN"})
                insert(
                    c,
                    "provider_entity_mappings",
                    {
                        "provider": "highlightly",
                        "entity_type": "TEAM",
                        "team_id": team,
                        "provider_entity_id": f["provider_" + side + "_id"],
                        "mapping_state": "VERIFIED",
                        "mapping_version": "disposable-v1",
                    },
                )
                teams.add(team)
        insert(
            c,
            "fixtures",
            {
                k: f[k]
                for k in (
                    "id",
                    "competition_season_id",
                    "home_team_id",
                    "away_team_id",
                    "kickoff_at",
                    "fixture_status",
                )
            },
        )
        insert(
            c,
            "provider_entity_mappings",
            {
                "provider": "highlightly",
                "entity_type": "FIXTURE",
                "fixture_id": f["id"],
                "provider_entity_id": f["provider_fixture_id"],
                "mapping_state": "VERIFIED",
                "mapping_version": "disposable-v1",
            },
        )
        insert(c, "fixture_results", entry["result"])
        insert(c, "historical_evidence_availability", entry["availability"])
    insert(
        c,
        "provider_requests",
        {
            "id": source["provider_request_id"],
            "provider": "highlightly",
            "endpoint": "/matches",
            "operation": "matches",
            "request_fingerprint": source["request_fingerprint"],
            "response_hash": source["response_hash"],
            "requested_at": source["observed_at"],
            "http_status": 200,
            "result_state": "SUCCEEDED",
        },
    )
    cache_row = {
        "request_fingerprint": source["request_fingerprint"],
        "provider": "highlightly",
        "operation": "matches",
        "payload": payload,
        "response_hash": source["response_hash"],
        "observed_at": source["observed_at"],
        "expires_at": "2026-09-06 15:57:39.205143+00:00",
        "status": "SUCCESS_DATA",
        "schema_version": "acquisition-envelope-v1.0.0",
        "fingerprint_version": "acquisition-fingerprint-v1.0.0",
        "retention_state": "PERMITTED",
    }
    insert(c, "provider_response_cache", cache_row)
    insert(c, "provider_response_versions", cache_row)
    return manifest


def fingerprints(c):
    """Disposable only: all table data plus schema/ACL, including out-of-scope tables."""
    names = c.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename LIMIT 101"
    ).fetchall()
    assert len(names) < 101
    result = {}
    for (name,) in names:
        rows = c.execute(
            sql.SQL("SELECT row_to_json(t)::text FROM {} t").format(sql.Identifier(name))
        ).fetchall()
        result[name] = digest(sorted(r[0] for r in rows))
    result["schema_acl"] = digest(
        c.execute(
            "SELECT c.relname,c.relacl,a.attname,a.atttypid,a.attnotnull,a.attacl "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "JOIN pg_attribute a ON a.attrelid=c.oid "
            "WHERE n.nspname='public' AND a.attnum>0 ORDER BY c.relname,a.attnum LIMIT 10001"
        ).fetchall()
    )
    return result


@pytest.mark.parametrize("exact", [False, True])
def test_six_row_atomic_repair_rollback_idempotency_and_readers(database, exact):
    if exact and not os.environ.get("M1351G_CAPTURE"):
        pytest.skip("exact retained production capture is local-only; synthetic CI case still runs")
    with psycopg.connect(database, autocommit=True) as c:
        manifest = seed(c, exact=exact)
        authority = digest(manifest)
        if exact:
            assert authority == MANIFEST.with_suffix(".sha256").read_text().strip()
        before = fingerprints(c)
        assert [r["state"] for r in plan(c, manifest, authority)] == ["PENDING"] * 6
        assert fingerprints(c) == before  # PLAN has no side effects.
        with pytest.raises(psycopg.errors.CheckViolation):
            # Real SQL failure during the fourth append; no test-only runtime cleanup path.
            with c.transaction():
                c.execute(
                    "CREATE FUNCTION fail_repair() RETURNS trigger LANGUAGE plpgsql AS "
                    "$$ BEGIN IF NEW.supersedes_result_id IS NOT NULL AND "
                    "(SELECT count(*) FROM fixture_results WHERE supersedes_result_id "
                    "IS NOT NULL)>=3 THEN RAISE EXCEPTION 'injected' "
                    "USING ERRCODE='23514'; END IF; RETURN NEW; END $$"
                )
                c.execute(
                    "CREATE TRIGGER fail_repair BEFORE INSERT ON fixture_results "
                    "FOR EACH ROW EXECUTE FUNCTION fail_repair()"
                )
                apply(c, manifest, authority)
        assert fingerprints(c) == before
        # A rollback of a successful full batch also restores every fingerprint.
        with c.transaction(force_rollback=True):
            apply(c, manifest, authority)
            assert c.execute("SELECT count(*) FROM fixture_results LIMIT 1").fetchone()[0] == 12
        assert fingerprints(c) == before
        cutoff = datetime.now(UTC)
        original_evidence = CutoffSafeEvidenceStore(c).completed_matches(cutoff)
        frozen_targets = ResearchDatasetBuilder(
            c, canonical_created_before=cutoff
        )._fixture_targets(None, None, None)
        assert len(frozen_targets) == 6
        applied = apply(c, manifest, authority)  # COMMIT, then reconnect below.
    with psycopg.connect(database, autocommit=True) as c:
        assert [r["state"] for r in plan(c, manifest, authority)] == ["ALREADY_APPLIED"] * 6
        after = fingerprints(c)
        assert {k for k in before if before[k] != after[k]} == {
            "fixture_results",
            "historical_evidence_availability",
        }
        apply(c, manifest, authority)
        assert fingerprints(c) == after
        new_evidence = CutoffSafeEvidenceStore(c).completed_matches(cutoff)
        # Later corrections cannot remove targets from an earlier creation-time snapshot.
        assert (
            ResearchDatasetBuilder(c, canonical_created_before=cutoff)._fixture_targets(
                None, None, None
            )
            == frozen_targets
        )
        assert len(new_evidence) == len(original_evidence) == 6
        for old, new in zip(original_evidence, new_evidence, strict=True):
            assert old.fixture_id == new.fixture_id
            assert (old.home_score, old.away_score) == (new.home_score, new.away_score)
            assert old.model_available_at == new.model_available_at
            assert new.observed_at == datetime.fromisoformat(manifest["source"]["observed_at"])
        for entry, expected in zip(manifest["entries"], applied, strict=True):
            r = entry["result"]
            current = c.execute(
                "SELECT id,observed_at FROM fixture_current_results WHERE fixture_id=%s LIMIT 2",
                (r["fixture_id"],),
            ).fetchall()
            assert len(current) == 1 and str(current[0][0]) == expected["id"]
            # Existing ingestion content hash suppression must not undo the correction.
            HistoricalIngestionService(c)._persist_result(
                r["fixture_id"],
                "highlightly",
                normalize_highlightly_result(entry["match"]),
                datetime.now(UTC),
            )
        assert fingerprints(c) == after
        with c.cursor(row_factory=dict_row) as cur:
            for entry in manifest["entries"]:
                for table, original in (
                    ("fixture_results", entry["result"]),
                    ("historical_evidence_availability", entry["availability"]),
                ):
                    row = cur.execute(
                        sql.SQL("SELECT {} FROM {} WHERE id=%s LIMIT 1").format(
                            sql.SQL(",").join(map(sql.Identifier, original)), sql.Identifier(table)
                        ),
                        (original["id"],),
                    ).fetchone()
                    assert digest(row) == digest(original)
        assert all(
            c.execute(
                "SELECT ingested_at=created_at,ingested_at>%s "
                "FROM historical_evidence_availability WHERE source_record_id=%s "
                "LIMIT 1",
                (manifest["source"]["observed_at"], r["id"]),
            ).fetchone()
            == (True, True)
            for r in applied
        )
        print(
            json.dumps(
                {
                    "exact_manifest": exact,
                    "manifest_sha256": authority,
                    "appended_results": 6,
                    "appended_availability": 6,
                    "rollback_all_fingerprints": True,
                    "idempotent_after_commit": True,
                    "unchanged_tables_and_schema_acl": len(before) - 2,
                }
            )
        )


@pytest.mark.parametrize(
    "drift", ["digest", "preimage", "receipt", "identity", "scope", "downstream"]
)
def test_repair_drift_fails_before_writes(database, drift):
    with psycopg.connect(database, autocommit=True) as c:
        manifest = seed(c)
        authority = digest(manifest)
        if drift == "preimage":
            c.execute(
                "UPDATE fixture_results SET observed_at=observed_at+interval '1 second' "
                "WHERE id=%s",
                (manifest["entries"][0]["result"]["id"],),
            )
        elif drift == "receipt":
            c.execute(
                "UPDATE provider_requests SET response_hash='wrong' WHERE id=%s",
                (manifest["source"]["provider_request_id"],),
            )
        elif drift == "identity":
            c.execute(
                "UPDATE provider_entity_mappings SET mapping_state='AUTO_PROVISIONAL',"
                "provider_entity_id=provider_entity_id||'-drift' WHERE entity_type='TEAM'"
            )
        elif drift == "scope":
            manifest["entries"].append(deepcopy(manifest["entries"][0]))
            authority = digest(manifest)
        elif drift == "downstream":
            insert(
                c,
                "feature_snapshots",
                {
                    "fixture_id": manifest["entries"][0]["result"]["fixture_id"],
                    "prediction_timestamp": datetime.now(UTC),
                    "prediction_stage": "EARLY",
                    "feature_schema_version": "test",
                    "data_contract_version": "test",
                    "feature_configuration_version": "test",
                    "data_class": "MODEL_BASIC",
                    "feature_payload": {},
                    "missingness_metadata": {},
                    "provenance_summary": {},
                    "feq_inputs": {},
                    "content_hash": "test",
                },
            )
        else:
            authority = "0" * 64
        before = fingerprints(c)
        with pytest.raises(ValueError):
            apply(c, manifest, authority)
        assert fingerprints(c) == before
