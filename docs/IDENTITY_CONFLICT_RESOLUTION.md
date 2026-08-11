# ElevenVector Identity & Evidence Conflict Resolution

**Status:** Pre-freeze canonical design

## Objective

Prevent silent fixture/team/player mismatches and prevent conflicting provider observations from being averaged, overwritten or arbitrarily selected.

## 1. Canonical identity principle

Every provider entity maps to an internal canonical entity through a versioned mapping record. Provider IDs are evidence identifiers, not ElevenVector primary identity.

Canonical entities include competition, season, team, player, fixture, venue and bookmaker market.

## 2. Identity matching order

Use strongest evidence first:
1. existing verified provider-ID mapping;
2. exact canonical alias mapping;
3. deterministic composite match;
4. high-confidence fuzzy candidate requiring policy thresholds;
5. manual review/unresolved.

Never fuzzy-match when a verified mapping already contradicts the candidate.

## 3. Fixture composite identity

Candidate fixture match uses:
- competition/season mapping;
- home team mapping;
- away team mapping;
- kickoff timestamp within tolerance;
- venue/round where useful.

Team order is not silently swapped unless provider semantics explicitly require it.

Default kickoff tolerance is a research/configuration parameter, not hard-coded forever. Initial candidate: <= 15 minutes for normal provider drift; larger schedule changes create reschedule lineage rather than automatic identity merge.

## 4. Team matching

Normalisation may remove harmless punctuation, accents, legal suffixes and known aliases, but must preserve materially different identities.

Signals:
- country;
- competition membership;
- normalized name/aliases;
- provider IDs already linked;
- venue/city where available.

Youth, reserve, women and senior teams are distinct entities even if base club name matches.

## 5. Player matching

Signals:
- provider ID mapping;
- normalized full name;
- date of birth;
- nationality;
- current/historical club;
- position;
- shirt number only as weak contextual evidence.

Name-only automatic merges are prohibited for common names.

## 6. Confidence states

Identity mapping states:
- `VERIFIED`;
- `AUTO_HIGH_CONFIDENCE`;
- `AUTO_PROVISIONAL`;
- `REVIEW_REQUIRED`;
- `UNRESOLVED`;
- `CONFLICTED`.

Betting actionability requires fixture/team/market identity at or above the policy threshold; provisional mappings may be sufficient for non-actionable display only.

## 7. Evidence conflict model

Two observations conflict when they refer to the same canonical feature/time context but disagree beyond allowed semantic/numeric tolerance.

Never resolve by blind averaging.

Each observation retains:
- provider/source;
- observed_at;
- provider_updated_at;
- source authority class;
- freshness;
- identity integrity;
- raw value;
- canonicalized value.

## 8. Resolution precedence

Feature-specific authority policy wins over a universal provider ranking.

Examples:
- official/confirmed lineup evidence outranks preview prediction;
- bookmaker-specific William Hill quote should come from the freshest verified William Hill observation, not consensus average;
- completed official score outranks stale provisional score;
- structured suspension evidence may outrank prose inference when applicability is clear.

If authority and freshness do not produce a safe winner, state remains `CONFLICTED`.

## 9. Numeric tolerances

Tolerances are feature-specific.

Examples:
- kickoff: timestamp tolerance;
- odds: any material price difference is preserved as separate timestamped quote, not treated as data error;
- xG/statistics: provider methodologies may differ, so values from different methodologies are not automatically interchangeable;
- market value: date/source differences are expected and must remain separate observations.

## 10. Conflict output

Resolved feature contains:
- selected observation/value if safely resolvable;
- resolution reason/policy version;
- competing observations;
- conflict severity;
- confidence penalty where appropriate.

Unresolved critical conflicts reduce FEQ/BAQ and may block actionability.

## 11. No retroactive mutation

A later correction creates a new observation/resolution version. Historical prediction snapshots retain the evidence that was available at prediction time.

## 12. Rescheduled/postponed fixtures

A postponement or kickoff change does not automatically create a new canonical fixture. Maintain schedule-event lineage. If competition/team pairing materially changes or provider IDs are reused unexpectedly, require reconciliation.

## 13. Market identity

Market mapping requires exact bookmaker + market + line + outcome semantics.

Examples:
- O/U 2.5 is distinct from O/U 3.0;
- BTTS Yes is not a generic goals market;
- 1X2 home/draw/away must map to canonical fixture orientation.

Ambiguous market mapping is a hard BAQ/actionability block.

## 14. Cost-aware review

Do not spend paid AI to resolve ordinary deterministic identity. Use aliases/composite rules/local mapping first. Optional AI may assist exceptional ambiguous text/entity cases only after cost preflight and must not silently verify identity.

## 15. Audit requirements

Track:
- auto-match rate;
- review rate;
- conflict rate;
- later-corrected mapping rate;
- false-match incidents;
- provider-specific identity drift.

False positive identity merge is considered more dangerous than leaving an entity unresolved.
