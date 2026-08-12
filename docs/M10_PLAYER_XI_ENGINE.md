# M10 Player / XI / Rotation Reduced V1

## Boundary

M10 is a deterministic, provider-neutral layer downstream of the M4 team
baseline and upstream of M5 score-matrix inference. It does not fetch data,
interpret news, use market prices, call AI, or promote a model. Historical
actual lineups remain in M3; probabilistic future and confirmed XI states live
in the M10 append-only tables.

## Reduced player impact

Player impacts are standardized role-centred attack, defence, and goalkeeper
signals. The role prior is zero. Each observed signal is shrunk by

`kappa = effective_minutes / (effective_minutes + 1800)`.

The 1,800-minute prior is provisional and executable, not empirically claimed
as optimal. Effective sample size controls HIGH/MODERATE/LOW quality and an
explicit uncertainty value. With no usable signal or minutes, impact is
`UNAVAILABLE` and remains null.

## Availability, starts, and minutes

Availability has canonical states including explicit out reasons, returning,
questionable, and unknown. Deterministic out states require probability zero.
`UNKNOWN` requires a null probability and is never translated to 0.5.

Conditional start probability is a recency-weighted historical starter rate
shrunk towards a supplied team-role prior. The unconditional value is

`P(start) = P(available) * P(start | available)`.

Expected minutes combine start and bench paths. A confirmed starter fixes
`P(start)=1`, but uses historical minutes-if-start rather than assuming 90. A
confirmed non-starter fixes `P(start)=0` while retaining a possible bench
appearance.

## Expected XI, baseline XI, and DeltaXI

The expected XI is a probability-weighted roster; it need not pretend eleven
uncertain players are certain starters. A complete confirmed XI requires
exactly eleven starters and one goalkeeper. Baseline XI is reconstructed from
the same historical availability/minutes representation already embedded in
team performance. Both are retained in each player entry.

Strength is the sum of shrunk impact times expected minutes divided by 90.

`DeltaXI = current_expected_XI_strength - baseline_XI_strength`

This subtraction is the double-counting boundary. A regular player with the
usual expected minutes is neutral; a newly absent regular contributes a
negative delta; a player absent in both baseline and current state is neutral;
a returning player is positive relative to the absent baseline.

Rotation outputs include expected starter changes, XI continuity, expected
minutes retained, and normalized lineup entropy. Missing channels remain null
and are counted in missingness metadata.

## Analytic model adjustment

M5 input remains immutable and reproducible. M10 creates a separate adjusted
input and records both. The provisional bounded log-intensity adjustment is:

`home = 0.05*home_attack_delta - 0.05*away_defence_delta - 0.05*away_gk_delta`

with the symmetric away equation and an absolute cap of 0.15. The adjustment
is applied once to attack log strength before ordinary M5 inference. It never
adds percentage points directly to 1X2, BTTS, or totals; those markets continue
to derive coherently from the M5 score matrix. Zero DeltaXI reproduces the
baseline input exactly. Coefficients are provisional research configuration,
not fitted or promoted parameters.

## Lifecycle and persistence

Migration `0008_m10_player_xi_engine.sql` adds compact normalized tables for
player impacts, availability observations, XI snapshots/players, and links
between new M7 predictions and their XI adjustment. All are immutable by
trigger, content-addressed, versioned, timestamped, and provenance-aware.
Fixture/team/stage/cutoff and player-impact identity checks are enforced in the
database.

Projected, likely, and confirmed XI snapshots are distinct events. Confirmed
evidence creates a new M10 feature snapshot and new M7 prediction snapshot; it
does not update an EARLY/PRE_XI prediction. The link records baseline and
adjusted lambdas plus both XI IDs.

## Decision and ablation behavior

M9 may require XI readiness for a selected candidate and gate missing evidence
to WATCH or high lineup uncertainty to PASS_UNCERTAINTY. S2 remains
survivor-only, cache-first, free-only, quota-aware, and paid-blocking. Existing
thresholds are unchanged.

M6 ablation eligibility requires at least 200 timestamp-safe confirmed-XI
samples. The hosted dataset has only ten research samples and lacks adequate
pre-kickoff confirmed-XI timestamps, so the current result is
`INSUFFICIENT_EVIDENCE_FOR_M10_ABLATION`; no uplift is reported.

## Current production evidence and cost

Existing M3 historical lineups remain valuable for future baseline fitting but
do not justify fabricated current player probabilities. Until a cutoff-safe M10
snapshot is persisted, fixture detail shows `Player/XI evidence not available`.
Page rendering performs read-only PostgreSQL queries and cannot acquire data.

No live provider bootstrap is required for M10. Automated tests are local and
network-free. The schema stores normalized evidence rather than redundant raw
payloads, preserving the Neon 500 MB free-plan budget. External cost is £0.00.
