# M13.100 BAQ Component Transparency

## Contract

New `decision-snapshot-v1.1.0` rows preserve the exact BAQ evidence produced by
the decision evaluation. The aggregate, weighted result, canonical six-component
object, BAQ policy version, component schema version, reason codes, and applied
hard-cap reasons are inserted atomically into the immutable decision snapshot.

The canonical component keys are:

1. `bookmaker_confirmation`
2. `quote_freshness`
3. `market_completeness`
4. `market_identity`
5. `provider_consistency`
6. `prediction_quote_timestamp_integrity`

Migration `0030_m13_100_baq_component_transparency.sql` is additive and performs
no historical update. A null component status therefore identifies a pre-M13.100
snapshot deterministically. The read model maps it to
`LEGACY_COMPONENTS_UNAVAILABLE`; it never derives component values from the
aggregate or later evidence.

`COMPONENT_AWARE` snapshots contain all six finite values in the range 0–100.
`COMPONENTS_UNAVAILABLE_FOR_CANONICAL_REASON` reserves an explicit, reasoned
missing state. Missing evidence is never represented as zero.

BAQ describes market evidence quality. It is not predictive confidence and does
not alter decision state, rank, model output, or Production-champion policy.
