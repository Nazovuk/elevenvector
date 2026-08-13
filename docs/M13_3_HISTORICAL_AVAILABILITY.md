# M13.3 Historical Availability Contract

Policy version: `historical-availability-v1.0.0`

M13.3 separates four timestamps. `ingested_at` is the truthful ElevenVector
acquisition/persistence time and is never rewritten. `source_observed_at` is a
provider-supplied timestamp when present. `event_effective_at` is when the
underlying football fact became final under this policy. `model_available_at`
is the earliest timestamp that M4 may use the fact in an as-of reconstruction.

The append-only `historical_evidence_availability` ledger records the latter
three semantics independently of the original audit record. M4 reads only
evidence with `model_available_at <= prediction_cutoff` (falling back to the
real observed timestamp only for legacy rows without an availability record).

The only derived historical availability domains are final results, finalized
team match statistics, and player box statistics. Their first version becomes
available at `scheduled kickoff + 8 hours`, a conservative completed-fixture
settlement guard. This allows immutable prior-match facts in EARLY historical
research without claiming ElevenVector had fetched them then. A correction is
available only at its provider timestamp, or at real ingestion time if that
provider timestamp is unavailable.

Historical lineups, current/future availability, manager changes, weather,
news/context, and markets do not receive derived availability. They remain
unavailable for historical EARLY reconstruction unless a genuine timestamp-safe
module owns them. The target fixture is excluded by strict `kickoff < cutoff`,
and simultaneous fixtures are replayed as one state-update batch.
