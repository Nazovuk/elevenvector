# M9.5 Internal Product Shell

## Purpose

M9.5 makes the persisted M0-M9 system inspectable through a real internal web product. It does not execute quantitative models, acquire provider data, or create betting recommendations. The production registry remains authoritative, including the current `NO_CHAMPION` state.

## Architecture

The application is a Next.js App Router workspace in `apps/web`. React Server Components call a thin, typed PostgreSQL read layer in `src/lib/db.ts`; credentials and queries never cross the server boundary. Python remains the only quantitative and decision implementation. Page renders read immutable canonical outputs and never initiate provider acquisition.

The read layer:

- accepts a server-only `DATABASE_URL`;
- uses parameterized SQL and read-only PostgreSQL sessions;
- limits connection count and query/connection duration;
- returns explicit `CONNECTED`, `NOT_CONFIGURED`, or `UNAVAILABLE` states;
- does not expose SQL errors or environment values;
- contains no mutation or provider endpoint.

Local development can use the existing Docker PostgreSQL URL:

```sh
DATABASE_URL=postgresql://postgres@127.0.0.1:54329/elevenvector npm run dev
```

## Routes

- `/` — Europe/London daily fixture universe with previous/today/next navigation, pipeline state, FEQ/BAQ and decision reasons.
- `/matches/[fixtureId]` — forecast, William Hill evidence, market intelligence, decision lifecycle, collapsed evidence detail and local M3 history.
- `/decisions` — production decisions grouped by policy state, with research/shadow records separated.
- `/markets` — latest immutable William Hill snapshots, offered odds, fair probabilities, overround, freshness and source quality.
- `/cost` — persisted M9 preflight economics, including unknown quota and blocked paid operations.
- `/system` — DB/migration health, champion state, canonical version manifest and latest persisted timestamps.

Loading, route errors, invalid fixture identifiers and empty tables all resolve to deliberate UI states. No example fixture or recommendation is inserted to make the interface appear populated.

## No-champion behaviour

The shell reads champion assignments from the registry. When none is active it displays `No Production Champion` and `Insufficient real history`. Production `ACTIONABLE` selections are not invented. Research or shadow evidence is rendered only when it already exists and retains its non-production label.

## Deployment

- Vercel project: `nazovuks-projects/elevenvector`
- Git repository: `Nazovuk/elevenvector`
- Framework: Next.js 16.3.0
- Install: `npm install --ignore-scripts`
- Build: `npm run build`
- Output: `apps/web/.next`
- Node runtime: Vercel 24.x
- Production URL: <https://elevenvector.vercel.app>
- Deployment ID: `dpl_A64QzkxsBXwyDfdsFPuFXP7YAvx8`
- Deployment state: `READY`

The Vercel Toolbar is disabled for Preview and Production through the non-secret `VERCEL_PREVIEW_FEEDBACK_ENABLED=0` project setting because its comments patch is incompatible with Next.js immutable static-file upload. This does not affect application behaviour.

## Hosted database status

No hosted PostgreSQL database was provisioned in M9.5, and production has no `DATABASE_URL`. The deployed application therefore renders the safe `No hosted ElevenVector database connected` state. Connecting a hosted Postgres-compatible database later requires only a server-side Vercel `DATABASE_URL`; provider credentials are not required for page rendering.

## Security and cost

The DB module is marked `server-only`, all SQL inputs are parameterized, security headers are configured, indexing is disabled for the internal shell, and client-bundle scans contain no DB or secret tokens. Vercel Hobby was used. No paid database, provider request, provider quota, AI runtime or metered inference was used; external monetary cost was £0.00.

## Current limitations and next milestone

Production is intentionally an observable empty shell until a hosted database is approved and populated through governed jobs. M10 may add player, XI and rotation evidence; it was not started in M9.5.
