# ElevenVector M0 Foundation

## Purpose

M0 establishes a local, deterministic development foundation without committing
to an application framework, database vendor, provider SDK or model
implementation. It follows the canonical V1 application architecture while
deliberately providing only a strict TypeScript contract workspace, not a
speculative web application scaffold.

## Structure

- `python/` is the source-layout Python quantitative foundation. It contains no
  provider SDKs, data access or prediction logic.
- `apps/web/` is a strict TypeScript workspace that exposes only the shared
  foundation version manifest.
- `packages/contracts/version-manifest.json` is the one shared source for the M0
  foundation version and the status of every version domain required by
  `VERSIONING_CONVENTION.md`. `UNASSIGNED` deliberately means no V1 model or
  policy artifact exists yet.
- `tools/` holds deterministic repository and secret-safety checks.

## Commands

`make verify` is the canonical local/CI verifier. It is intentionally
provider-free and performs no network activity. Use `make python-test`,
`make python-lint`, `make python-format-check`, `make typecheck`,
`make secret-guard` or `make repository-sanity` for narrower checks.
