# Weekly intelligence throughput qualification

Production audit: 2026-10-08 17:06 UTC, source
`68dd7eb54b952678a9a99b81ff2947e34f87bdcf`. Weekly acquisition remains closed.
This correction is local only; no push, deployment or Production write.

## Proven defects and correction

- The one-fixture decision batch cannot cover 297 due fixtures with 24 hourly
  opportunities. Use a bounded 16-fixture batch, at most 112 outcomes, validating
  every BAQ component before one append-only insert. Immutable conflict checks
  remain active. Reserve 300,000 application bytes for full-evidence batches.
- Prioritize changed analytical components, then never-serviced decisions, then
  daily refreshes. Avoid reading nonexistent market snapshot payloads.
- Prioritize first feature service over already-serviced retries. Stop repeating
  immutable artifact team/competition exclusions until kickoff for that exact
  artifact and kickoff identity. Keep six-hour retries for quality/history
  failures. An artifact or kickoff change still permits a fresh attempt.

No forecast window, evidence minimum, quality threshold, market eligibility,
champion policy, acquisition algorithm or provider limit changes.

## Capacity and acceptance

The timestamp-only frozen queue has 272 future fixtures without features.
Earliest-deadline hourly replay misses 121 deadlines at two first services/hour,
46 at three, and zero at four. This is a necessary capacity calculation, not a
guarantee of remote database latency or phase admission. The existing feature
bound remains eight/run. Local dense-history qualification processes eight in
320,959 application bytes. Sixteen full 1X2 decisions use 265,491 bytes.

297 daily decisions plus 27 possible market updates fit in 21 batches of 16.
Market admission retains its existing two-fixture/two-call work unit and still
requires a Shadow prediction. The global bounds remain four provider calls,
750,000 application bytes and 45 seconds/run; Highlightly reserve stays 20.

Disposable PostgreSQL qualification seeds a closed 310-fixture inventory. Before
the target's 48-hour window, it produces no forecast or market call. After the
window opens, ordinary scheduler execution produces features, H/D/A Shadow,
prospective observation, supplied William Hill quote/snapshot, market
intelligence and a decision. All 310 fixtures receive decisions across 24
bounded local invocations; maximum measured run bytes are 158,527. Provider
responses are in-process fixtures, never live calls. Lifecycle is held idle to
isolate intelligence. This proves local progression, not natural Production
delivery, live quote availability or remote execution time.

## Verification

- Focused scheduler/feature/Shadow/market/decision/capacity database selection:
  36 passed.
- Full fresh PostgreSQL suite: 193 passed, one skipped retained local-only capture;
  its synthetic CI case runs.
- `make verify PYTHON=.venv/bin/python`: 527 passed; lint, format, repository
  sanity, secret guard and TypeScript typecheck pass.
- `npm run build`: pass.
- `git diff --check`: pass.

## Production conclusion

310 governed fixtures: 13 past, 297 future; 164 inside the 48-hour window,
133 future outside. Features: 38 overall, 25 inside; 139 eligible missing,
all without a persisted materialization attempt. Immutable artifact scope
supports 157 overall, 86 inside. Shadow/prospective: 21 overall, 14 future.
72 window-and-scope-compatible fixtures are blocked upstream without features.
Among 11 feature-ready fixtures without Shadow, nine fail team/competition scope
and two fail feature data-class compatibility; both degraded fixtures also fail
scope. No feature-ready scope-and-class-compatible prediction is skipped.

Market eligible: 27, window due: 21, attempts/snapshots/William Hill quotes: zero.
The market phase admits none because Shadow is missing. Fourteen due fixtures
are scope compatible but unserviced upstream; seven fail immutable scope.
There is no attempted-provider evidence of NO_QUOTE or matching failure.

Decisions: 23 overall, ten among the 297 due; 287 due remain unserviced.
The ten are governed PASS_DATA: eight FEATURE_QUALITY_LOW, two
PREDICTION_INCOMPATIBLE. Full intelligence: zero.

Production cannot be certified from local qualification. The observed defects
remain on the deployed source; deployment is outside this authorization.
