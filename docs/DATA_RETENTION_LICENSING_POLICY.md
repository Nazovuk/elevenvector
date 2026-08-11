# ElevenVector Data Retention & Licensing Policy

**Status:** Pre-freeze canonical design

## Objective

Retain enough evidence for reproducibility, local-first modelling, cost efficiency and auditability without assuming provider data may be stored, redistributed or displayed indefinitely.

## 1. Provider terms are a hard constraint

Before production ingestion, every external provider must have a recorded terms/licensing profile covering at least:
- permitted personal/internal use;
- caching/storage rights;
- historical retention rights;
- redistribution/display rights;
- logo/image rights;
- derived-data/model-training rights where stated;
- attribution requirements;
- deletion obligations;
- rate/automation restrictions.

Unknown rights are not interpreted as permission.

## 2. Retention classes

### R0 — canonical metadata
Internal IDs, provider mappings, timestamps, provenance and non-copyrightable operational metadata needed for integrity. Retain while project requires it, subject to provider terms.

### R1 — immutable factual history
Scores, kickoff, lineups, numeric match/player statistics and odds snapshots where terms permit storage. Preferred durable local cache because refetching wastes quota.

### R2 — derived features
Elo, latent strengths, rolling form, FEQ/BAQ, model features and predictions. Retain versioned for reproducibility where lawful/contractually permitted.

### R3 — raw provider payloads
Retain only when permitted and useful for debugging/reprocessing. Prefer bounded retention if long-term raw storage is unnecessary or unclear.

### R4 — copyrighted text/news
Do not build a permanent article corpus by default. Store source URL/reference, timestamps, hashes and compact structured extracted evidence where permitted. Retain full text only when rights clearly allow and operational need exists.

### R5 — logos/images
Do not assume permanent redistribution rights. Prefer provider-hosted references or permitted assets according to terms; keep UI fallback without logos.

## 3. Derived data is not automatically unrestricted

A transformation does not necessarily remove contractual restrictions. Provider-specific terms review is required before commercialisation, redistribution or model-training expansion.

## 4. Odds retention

Odds snapshots are valuable for timestamp-safe evaluation and CLV. Retain bookmaker, market, outcome, line, price, provider/update/observed timestamps and mapping provenance where provider terms allow.

Do not expose bulk historical odds externally unless rights allow it.

## 5. AI evidence retention

For optional AI extraction store:
- source reference;
- source observed timestamp;
- content hash;
- extraction schema/model version;
- structured extracted evidence;
- token/cost ledger;
- confidence/provenance.

Avoid storing duplicated full source text merely to avoid future token cost when licensing is unclear.

## 6. Deletion capability

Storage design must support deletion by provider/source/date/entity class without corrupting derived model audit metadata. If raw evidence must be removed, retain only legally/permissibly allowed fingerprints and model-version lineage.

## 7. Data minimisation

If a field is not required for product, modelling, reconciliation, audit or user display, do not persist it simply because the API returned it.

## 8. Secrets and credentials

API keys/tokens are never stored in Git, prediction snapshots, provider payload archives or logs. Environment/secret management only.

## 9. Personal data

ElevenVector is a personal decision system, but external player/public football data and user-specific product data remain separate domains. Do not ingest unnecessary private/sensitive personal information about players or users.

## 10. Pre-production licensing gate

Before implementation moves from prototype/audit into persistent production ingestion, create a provider licensing matrix and mark each retained/displayed field class as `ALLOWED`, `RESTRICTED`, `UNKNOWN`, or `PROHIBITED`.

`UNKNOWN` blocks the affected persistence/display behaviour until resolved.
