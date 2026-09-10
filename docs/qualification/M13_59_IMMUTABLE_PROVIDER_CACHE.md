# M13.59 Immutable Provider Cache Qualification

## Prior schema and overwrite defect

Before M13.59, `provider_response_cache` stored one row per request. Its primary key is `request_fingerprint`; the row contains provider, operation, JSONB payload, `response_hash`, evidence `observed_at`, optional `provider_updated_at`, expiry, status and schema/retention metadata. It has operational `created_at` and `updated_at` timestamps, but no separate `fetched_at` column. `get_cache(fingerprint)` returned this single row.

`put_cache()` used `INSERT ... ON CONFLICT (request_fingerprint) DO UPDATE` and replaced payload, response hash and observation metadata. A later acquisition with the same request fingerprint and different response hash therefore destroyed the only retained copy of the prior response. Discovery debt correctly looked up both its fingerprint and response hash, so the overwritten Sep 7 version could no longer be loaded.

## Qualified semantics

`provider-cache-retention-v1.0.0` separates two persistence roles:

- `provider_response_cache` remains the operational latest response pointer for a request fingerprint. A newly inserted version can replace it only when `(observed_at, response_hash)` is later in deterministic order.
- `provider_response_versions` is the immutable evidence ledger keyed by `(request_fingerprint, response_hash)`. A new response hash appends a version. An identical fingerprint and hash is idempotent and preserves the first accepted observation time.

Every successful cache write validates that `response_hash(payload)` equals the supplied hash before either table is changed. Exact evidence consumers never fall back from a missing version to the current latest pointer.

## Reader classification

Latest-by-fingerprint readers:

- `PostgresAcquisitionStore.get_cache`
- ordinary acquisition freshness and reuse paths
- normal discovery and lifecycle acquisition
- coverage-closure and targeted-history freshness checks
- analysis coverage, evidence recovery, universe-population adoption, outcome collection, and current checkpoint paths

Exact-by-fingerprint-and-hash readers:

- `PostgresAcquisitionStore.get_cache_version`
- discovery-debt chunk replay
- discovery-debt terminal receipt/checkpoint binding
- governed result-observation repair

`retained_uningested_page` enumerates the latest eligible un-ingested immutable version and immediately binds the selected response hash. It does not read an interchangeable current pointer.

## Sep 7 production debt

The original response identified by fingerprint `77bf5460efb00a279e784c620d8d183ab796eb5d70063b6a1f1924e7671c6999` and hash `1951d9b153e85a96bc47e57c1b3159f97c1d082be6e49dab3b95941cb3998693` is absent from retained repository evidence. Migration `0024_m13_59_immutable_provider_response_versions.sql` can preserve only the newer current response hash `d3f417e4c863023279d8708c48a5c453bb6bb255f20a01ca986762b00b436356`.

The governed repair is therefore explicit quarantine as `ORPHANED_RETAINED_PAYLOAD` with reason `EXACT_RESPONSE_VERSION_MISSING`. The debt fingerprint, expected response hash, cursor `12/100`, and accumulated outcomes `2/10/0` remain unchanged. No payload is reconstructed or substituted and no provider call is made. The frozen mutation is defined by `docs/qualification/m13_59/production-repair-manifest.json` as `0 INSERT / 1 UPDATE / 0 DELETE`; its repeat plan is zero writes.

## Disposable proof

The PostgreSQL 17 qualification covers:

- legacy current-cache preservation through migration and rollback;
- append-only version creation for two hashes under one fingerprint;
- immutable update/delete rejection;
- exact replay of the debt-bound older response after a newer response becomes current;
- terminal receipt binding to the debt response hash;
- explicit missing-version quarantine with no refetch;
- continued near discovery, feature, lifecycle, and far discovery scheduling;
- repeat-run quarantine idempotency.

The GitHub Actions wrapper bounds an HTTP error body to 65,536 bytes and emits only the status and allowlisted scheduler receipt fields. Empty, malformed, and non-object bodies fail safely without exposing raw payloads, headers, or secrets.
