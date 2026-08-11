# ElevenVector M1 Persistence Foundation

M1 implements canonical identity and provider-usage persistence only. It does
not contain an adapter, HTTP client, ingestion workflow, provider credential
use or hosted database integration.

## Approach

`db/migrations/` contains ordered, forward-only PostgreSQL SQL migrations.
`tools/db/migrate.py` records each filename and SHA-256 checksum in
`schema_migrations`; a changed applied migration fails closed. Forward-only
migrations keep deployed history auditable. Local reset is deterministic via
`make db-reset`, which recreates only the named local Docker volume and reapplies
the complete migration set.

The local Docker workflow uses the free `postgres:17-alpine` image because no
native PostgreSQL toolchain is available in the M1 development environment. It
is optional: any local Postgres-compatible service can be used with `DB_URL`.
No hosted service, paid plan or provider credential is required.

## Referential integrity

`provider_entity_mappings` uses one typed nullable foreign-key target for each
M1 entity type (`competition`, `competition_season`, `team`, `fixture`), plus a
constraint that permits exactly the correct target for verified/provisional
mappings. Unresolved/review/conflicted mappings carry no canonical target. This
avoids a generic polymorphic UUID that PostgreSQL could not enforce.

One active `(provider, entity_type, provider_entity_id)` is permitted. A later
mapping version closes the old validity interval before another active mapping
can exist; conflicts remain explicit rather than being overwritten.
