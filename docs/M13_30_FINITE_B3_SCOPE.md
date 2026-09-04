# M13.30 finite-support competition scope

## Mathematical result

This policy applies to the actual staged B3 fitter: weighted independent-Poisson
negative log likelihood plus `L2/2 * sum(attack^2 + defence^2)`, followed by the
unchanged conditional rho grid. L2 must be strictly positive, all fitting
weights strictly positive and finite, and score counts valid nonnegative
integers. Attack and defence are globally centred by the implementation;
competition intercepts and home advantages are unpenalized.

Write the two unpenalized competition channels as `g_H = mu + h` and `g_A = mu`.
For each represented competition a finite (unique) penalized-Poisson optimum
exists **if and only if** both weighted home and weighted away goal totals are
strictly positive. With strictly positive weights this is equivalent to positive
unweighted totals. This is a mathematical support condition, not a minimum
fixture-count rule or a confidence measure.

Necessity: if the away goal total is zero, `mu -= k; h += k` preserves all home
intensities and team penalties, while every away Poisson term is multiplied by
`exp(-k)`. For every finite positive k the objective strictly decreases. If the
home total is zero, `h -= k` gives the corresponding home-only direction. For
all 0-0 evidence both channels escape. No finite optimum is attained.

Sufficiency: each Poisson NLL term has a finite lower bound. On an objective
sublevel, positive quadratic team penalties therefore bound every attack and
defence parameter. With those effects bounded, a channel's likelihood has form
`A * exp(g) - Y * g + bounded terms`, with A strictly positive and bounded away
from zero and Y strictly positive. It diverges as g tends to either infinity.
Thus both competition channels are bounded, the centred sublevels are compact,
and continuity gives attainment. The positive team L2 Hessian and the two
linearly independent home/away channel directions for each competition make the
objective strictly convex on the centred space, giving uniqueness.

Disconnected team graphs do not invalidate this argument: every team effect is
penalized. It does not extend to L2=0, zero numerical weights, different latent
channels, or a jointly optimized Dixon-Coles objective. Numerical weight
underflow fails explicitly rather than changing the admitted competition set.

One 1-1 fixture can pass; one 1-0 or 0-1 cannot. Fifty fixtures with no away
goals still fail. A sparse but finite fit can be statistically weak. M13.30 does
not introduce a fixture-count threshold, confidence uplift, or promotion claim.

## Versioned scope and immutable evidence

`b3-finite-competition-support-v1.0.0` groups eligible training rows by canonical
competition ID and admits exactly those with both score channels supported.
Names, providers, markets, validation outcomes and holdout outcomes are absent
from the decision. Per-competition audit retains exact totals, score supports,
counts and `ZERO_HOME_GOAL_SUPPORT` / `ZERO_AWAY_GOAL_SUPPORT` reasons.

The original 2,646-row snapshot and its 1,832 eligible M6 rows remain immutable.
The fit has a separate row fingerprint and an explicit exclusion audit. Only
teams occurring in admitted competition rows enter its fitted maps. A team's
legitimate estimated effect may be exactly zero; completeness of the fitted
maps, rather than a ban on numeric zero, proves that no missing-effect fallback
was fabricated. This clarifies the older M13.7 nonzero-effect heuristic for
finite-scope artifacts.

For each existing development fold, support is recomputed from its training
partition alone, for each of the existing nine half-life/L2 candidates. B0/B1
retain their original training evidence; B2/B3 use finite-supported rows. The
evaluation denominator intersects all families and all nine candidates. The
mean fold 1X2 log loss preserves the M6 ranking rule. Holdout is evaluated only
after selection, on separately labelled original, strict and finite denominators.

The narrow snapshot records truthful target acquisition times, not the separate
historical-availability ledger. This change preserves the existing canonical
kickoff-ordered fold partitions; it does not assert that acquisition happened
at those historical prediction cutoffs. The support check uses outcomes already
available for the actual local fit within the assigned training partition.
Historical feature reconstruction and its separate availability contract remain
inherited M6 authority. No missing historical timestamp is invented or backdated.
The prospective final artifact cutoff is the latest actual training observation.

Research semantics change from `strict-matched-research-v1.0.0` to
`strict-matched-research-v2.0.0`: changing admissible fit/evaluation scope is a
breaking research-policy change. The new scope policy starts at v1.0.0. The
goal-model specification and numerical configuration stay `goal-model-v1.0.0`
and `goal-model-config-v1.0.0`, because their equations, initialization, update
schedule, centring, regularization and rho policy are unchanged. The existing
artifact-v1 schema already hashes arbitrary fitting configuration; adding the
policy, scope, research report, fit fingerprint and certificate gives a new
immutable artifact identity without rewriting old artifacts.

## Certificate and bounded fitting

Use `poisson-dual-gap-certificate-v1.0.0` without tolerance changes: finite
optimum, finite diagnostics, temporal integrity, mean-zero effects within 1e-10,
feasible dual and mean primal-dual gap at most 1e-8 nats per weighted fixture,
independent deterministic refit and full probability audit.

The unchanged optimizer is observed at 600, 1,200, 2,400 and 4,800 iterations.
Stop at the first checkpoint passing optimization prerequisites; 4,800 is the
safety ceiling. An independent uninstrumented fit starts from the original
initialization and runs to the chosen iteration count. No warm start, tolerance
relaxation or altered update is permitted. Full numerical audit completes the
certificate before artifact creation.

Audit every ordered pair of distinct fitted teams within each evidenced
competition. Require finite parameters, positive finite lambdas, positive DC
factors, valid score probabilities, simplex/complement residuals <=1e-10, tail
<=1e-8, unchanged extreme-intensity guards and deterministic repeated inference.
Comparison against the M13.29 4,800-step provisional fit uses those same common
competition/team combinations and reports maximum and mean deltas. Similarity
does not substitute for certification.

## Routing and future recovery

A finite-scope artifact records competition-specific team membership. Registry
inference rejects an absent competition, either absent team, or a team outside
that competition's immutable membership; unknown scope-policy versions fail
closed. The Shadow capture loop already skips incompatible artifacts and can
materialize another compatible governed pooled baseline. Product projection
already keeps fixture rows without forecasts visible.

For an excluded competition: use a compatible, legitimately fitted pooled
baseline if one exists; otherwise retain explicit team-specific unavailability.
Never synthesize B3 zero effects, borrow another competition's parameters, map
to another league or hide the fixture. Current production pooled compatibility
is not queried or asserted in this local milestone.

When new legitimate completed history supplies both channels, reevaluate at the
next governed refit. A later artifact can admit the competition and its evidenced
teams. The current artifact and its scope remain immutable; no manual allowlist.

## Local reproduction and production boundary

Run the finite research command with the existing snapshot and a fresh output
directory, then pass its preserved-selection report to the certification tool:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.finite_research \
  --snapshot "$SNAPSHOT_PATH" --output-directory "$SELECTION_OUTPUT" --workers 3
PYTHONPATH=python/src .venv/bin/python tools/research/certify_finite_b3.py \
  --snapshot "$SNAPSHOT_PATH" --m6-report "$M6_REPORT_PATH" \
  --selection-report "$FINITE_REPORT_PATH" \
  --provisional-checkpoint "$M13_29_CHECKPOINT_PATH" \
  --output-directory "$CERTIFICATION_OUTPUT"
```

Local status `CERTIFIED_FOR_SHADOW_PERSISTENCE` is a qualification envelope;
the registry candidate remains `SHADOW_ELIGIBLE`, never Production eligible.
Its identity binds the source base commit and a hash of exact implementation
files, so qualification of a working tree does not claim it was already committed.

The resume manifest permits one artifact row and requires a current compact
fixture export, local feature rebuild and explicit fixture/stage IDs with a
numeric write cap before production execution. That export and all production
writes belong to a later closure. M13.30 does not query a current fixture horizon.

## Verified M13.30 local qualification

Initial HEAD, fetched origin/main and direct remote main matched
`4b18e90b6b324f00171e719e9e3afd939486b12d`.

| Competition | Fixtures | Teams | Home goals | Away goals | Home scores | Away scores | Support |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| 2. Bundesliga | 75 | 18 | 136 | 94 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 5, 6] | PASS |
| Belarusian Premier League | 71 | 17 | 106 | 72 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4] | PASS |
| Brazil Serie A | 66 | 20 | 122 | 80 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 4, 5] | PASS |
| Bulgarian Second League | 72 | 17 | 116 | 75 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 4] | PASS |
| Challenger Pro League | 71 | 17 | 118 | 100 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4, 5] | PASS |
| Championship | 60 | 25 | 91 | 73 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4] | PASS |
| Chinese Super League | 73 | 16 | 137 | 107 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 4, 5] | PASS |
| Danish 1st Division | 81 | 12 | 118 | 108 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4, 5, 6] | PASS |
| Eerste Divisie | 66 | 20 | 123 | 85 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 4] | PASS |
| Ekstraklasa | 72 | 18 | 112 | 86 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 4] | PASS |
| Eliteserien | 63 | 16 | 107 | 89 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 4, 6] | PASS |
| I Liga | 68 | 18 | 100 | 105 | [0, 1, 2, 3, 4] | [0, 1, 2, 3, 4, 5] | PASS |
| Icelandic 1. Deild | 80 | 12 | 154 | 143 | [0, 1, 2, 3, 4, 5, 7] | [0, 1, 2, 3, 4, 5] | PASS |
| J1 League | 67 | 20 | 91 | 70 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4, 5] | PASS |
| K League 1 | 13 | 12 | 13 | 18 | [0, 1, 2, 3] | [0, 1, 2, 3] | PASS |
| La Liga | 70 | 20 | 110 | 79 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4] | PASS |
| League One | 1 | 2 | 1 | 0 | [1] | [0] | FAIL |
| Liga Portugal 2 | 69 | 18 | 90 | 74 | [0, 1, 2, 3, 4] | [0, 1, 2, 3, 5] | PASS |
| Liga Profesional Argentina | 46 | 30 | 40 | 40 | [0, 1, 2, 3, 4] | [0, 1, 2, 3] | PASS |
| Ligue 1 | 69 | 21 | 113 | 99 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4] | PASS |
| Ligue 2 | 85 | 21 | 125 | 107 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4, 5, 6] | PASS |
| Pershaya Liga | 71 | 18 | 127 | 100 | [0, 1, 2, 3, 4, 5, 7] | [0, 1, 2, 3, 4, 5, 6] | PASS |
| Premier League | 68 | 20 | 111 | 79 | [0, 1, 2, 3, 4] | [0, 1, 2, 3, 5] | PASS |
| Scottish Championship | 77 | 10 | 105 | 77 | [0, 1, 2, 3, 4] | [0, 1, 2, 3, 4] | PASS |
| Scottish Premiership | 75 | 13 | 130 | 99 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4, 5, 6] | PASS |
| Segunda Division | 64 | 22 | 87 | 83 | [0, 1, 2, 3, 4, 5] | [0, 1, 2, 3, 4] | PASS |
| Serie A | 70 | 20 | 84 | 82 | [0, 1, 2, 3, 4] | [0, 1, 2, 3, 4] | PASS |
| Serie B | 69 | 20 | 104 | 66 | [0, 1, 2, 3, 4, 5, 6] | [0, 1, 2, 3, 4] | PASS |

27 PASS / 1 FAIL. League One alone fails `ZERO_AWAY_GOAL_SUPPORT`.
Its excluded fixture is `21b8d6b3-5ab6-4bed-a4bc-4d4b8f855e09`, score 1-0.
Excluded teams are `91c50ffc-b020-480c-8478-88b7c52d4925` and
`d08779ae-d190-47e3-bd8a-bff6a0edc7f6`. M6 remains 1,832 eligible rows;
B3 uses 1,831 rows, 27 competitions and 483 teams. K League 1 is the sparsest
finite league with 13 matches / 12 teams; Argentina follows with 46 / 30.
Other admitted leagues have 60-85 fixtures. These counts describe evidence
strength without introducing a new statistical eligibility cutoff.

### Selection and holdout

Finite research report: `7c2c790d7656804bfe60b4349041e0622f4f21dd81069c57d944ad981f53c491`.
All 78 folds and all nine existing candidates were recomputed. The complete
list of 1,315 matched fold/fixture identities is unchanged from M13.29.
B3 mean fold 1X2 log loss changes from 1.119938713558344 to
1.119939021905346. The preserved winner is 30 days / L2=1.0:
**B3_SELECTION_PRESERVED**. Next candidates are 90/1 at 1.126092049318162
and 180/1 at 1.128137711431305. No new hyperparameters or families were added.

Holdout denominators: original 40; strict no-fallback 34; finite-support 34.
No additional holdout fixture is removed by finite support. The same six
unseen-team exclusions remain (K League 1 five, Ligue 2 one). B3 holdout metrics:

| Metric | M13.29 strict n=34 | Finite-support n=34 |
| --- | ---: | ---: |
| one_x_two_log_loss | 1.072073930288 | 1.072074055122 |
| one_x_two_brier | 0.644873151605 | 0.644873304661 |
| btts_log_loss | 0.726367474111 | 0.726367198709 |
| over_2_5_log_loss | 0.761581116474 | 0.761580755782 |
| scoreline_nll | 3.146916588410 | 3.146916077646 |

### Certified local artifact

Artifact hash: `7cc754898a52aa976b028cf240a77c0c7a3f013b2eb6638d625014bcc1828a29`.
Fit-row fingerprint: `60623b6c53600cbee472d20169673dc901c04ba3411e5f5abfd9c873cd00d086`.
M6 research fingerprint remains
`86dc4ad651f559a41b7c7089affa7a97a23c022f02753160ee7aa743ee9221ef`;
M6 report remains `d36cb43207a74e55b1a22fc18647ad6efc3440ae90cc0a0f5480d8cc2a93593f`.

The first checkpoint, **600 iterations**, passes every certificate gate.
Primal objective 433.2281501396417; feasible dual 433.2281501183953;
absolute gap 2.1246364667604212e-08; mean gap 1.3334659374219057e-10.
Independent uninstrumented refitting from the original initialization exactly
reproduced all parameters. Rho=0.0. Attack range
[-0.8278124810854903, 0.9531092798741073], defence range
[-0.7572730544031893, 0.887607966942004].

All **8,900** ordered within-competition team pairs pass.
Lambda range [0.20042759160160986, 5.833187942080535];
maximum tail 9.999444827712978e-09; maximum probability residual
2.220446049250313e-16; minimum DC factor 1; negative probabilities 0.
All lambdas are below the unchanged maximum supported intensity of 8.

Common-scope comparison against the M13.29 4,800-iteration provisional fit:

| Quantity | Maximum absolute delta | Mean absolute delta |
| --- | ---: | ---: |
| away | 5.76616591266e-05 | 6.84211223844e-07 |
| btts | 2.09597824615e-05 | 4.38186764236e-07 |
| draw | 2.49655887359e-05 | 2.0651059763e-07 |
| home | 5.44825849859e-05 | 6.20136999897e-07 |
| lambda_away | 0.000280437218563 | 2.42033341636e-06 |
| lambda_home | 0.000197568396055 | 1.23473199705e-06 |
| over_2_5 | 4.0779920937e-05 | 4.72122011049e-07 |

Local qualification status: **CERTIFIED_FOR_SHADOW_PERSISTENCE**.
Artifact registry status: SHADOW_ELIGIBLE, model/spec goal-model-v1.0.0,
scope b3-finite-competition-support-v1.0.0. All source file hashes are retained
in the certificate. The artifact remains a challenger with insufficient evidence
for Production, no calibration artifact and no performance claim.

M13.28 resume: **GO for the bounded closure preparation**, with a fresh compact
current-fixture export and exact fixture/stage write bounds still required.
One artifact row is planned; none was persisted. No September horizon query
was executed. League One needs a compatible pooled baseline or explicit
unavailability until a later governed refit obtains both score channels.

### Verification and local evidence

Research tests 28 passed; model 14; registry 14; Shadow 11; finite-support plus
convergence regressions 16; full verify 279 passed / 34 deselected. TypeScript
and production build passed. Ruff and diff whitespace checks passed.
A disposable PostgreSQL 17.11 cluster at 127.0.0.1:55430 applied all 17
repository migrations to a fresh UTF-8 database: all 34 database tests passed.
The first SQL_ASCII test database returned byte strings and was replaced by a
separate UTF-8 test database; no application change was made for that setup issue.

Local evidence lives in `data/research/m13_30/`: `competition-audit.csv`,
`selection/`, `certification/artifact.json`, `certification/certificate.json`,
`certification/numerical-audit.json`, and
`certification/m13_28-resume-manifest.json`. Historical snapshots are unchanged.
Production Neon queries 0; provider calls 0; market calls 0; production writes 0;
external cost GBP 0.00.
