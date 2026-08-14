# M13.14 Market freshness and decision readiness

M13.14 changes acquisition priority only. It does not change M8 freshness,
BAQ, M9, model probabilities, FEQ, ranking, or production promotion policy.

`product-refresh-v1.2.0` orders current non-fresh William Hill work by:

1. FEQ at or above the unchanged M9 floor with stale or aging evidence;
2. FEQ at or above the floor with missing evidence;
3. moderate FEQ, descending;
4. lower FEQ, descending.

Fresh snapshots are excluded. Odds-API.io-supported fixtures are capped to one
ten-event value batch per refresh. Lower-value fixtures may fill unused slots
in that already-required batch, but cannot create another batch in the same
refresh. Discovery remains one bounded current-horizon request and moneyline
odds remain multi-event batches of at most ten.

Freshness remains based on the provider `updatedAt` timestamp when present,
falling back to retrieval time only when the provider supplies no source
timestamp. Retrieving an old quote now therefore does not make it fresh.

## Production activation result

The bounded 2026-08-14 activation passed the free-tier and reserve preflight,
then Odds-API.io rejected event discovery with HTTP 401. The governed adapter
stopped before the moneyline batch. It consumed zero provider units, incurred
zero monetary cost, and persisted no replacement market snapshot. Existing
source timestamps, stale classifications, BAQ values, comparisons, and M9
decisions therefore remain unchanged. Production provider authentication is
the explicit blocker to completing the current-market refresh.
