# Product UX Consolidation implementation record

## Scope

This milestone implements `PRODUCT_UX_SPEC.md` as a presentation and read-model
change. It does not change probability, calibration, FEQ, BAQ, ranking,
decision, provider, scheduler, model-registry or persistence policy.

The runtime workflow is now:

```text
Today -> Match Intelligence Drawer -> Previous / Next -> Back to Today
```

Primary navigation is limited to Today and Performance. System & data, Usage &
cost, Decision audit and Market monitor remain available through the secondary
More menu. `/top` is a compatibility redirect to Today Opportunities.

## Implementation

- Today uses compact date, mode, view and competition controls with optional
  secondary filters.
- All matches and Opportunities share one fixture intelligence card.
- The card preserves H/D/A, largest or ranked disagreement, separate football
  and market evidence, and the human decision on mobile.
- William Hill offered odds and fair probabilities are added to the bounded
  daily read; largest disagreement uses maximum absolute persisted edge.
- An App Router parallel/intercepted route opens a right drawer on desktop and
  a full-screen sheet on mobile while the canonical match URL remains valid.
- Opening uses normal link history; Previous/Next uses replace navigation and
  reuses the exact allowlisted filtered Today universe.
- The client drawer island owns dialog focus, Escape, inert background, close
  behavior and originating-card focus restoration. Match data remains server
  rendered.
- Match intelligence presents the decision, model, William Hill, disagreement
  and evidence in the first viewport. EV remains secondary arithmetic.
- Deterministic Why reconstructs artifact goal-intensity components and labels
  causal rows only when both persisted lambdas match within `1e-9`. M4/M11
  schedule and context are labelled Context only unless an adjustment link is
  present.
- Last 5, H2H and schedule share one compact section. Missing XI, H2H, context
  or forecast evidence occupies a compact row rather than an empty panel.
- Performance now leads with captured/evaluated sample counts and sufficiency;
  scheduler details are available under System & data.

## Governance and cost

- Every database transaction remains `BEGIN READ ONLY`.
- Production selects only Champion predictions and Production comparisons and
  decisions. Shadow selects only Challenger predictions and Shadow comparison
  and decision state.
- There is no provider fetch, polling, WebSocket, model fitting or persistence
  write in rendering.
- There is no schema migration and no dependency change.
- External monetary cost is `£0.00`.

## Executable verification

The milestone adds source-contract tests for navigation, Today ordering,
integrated Opportunities, drawer routing/history, compact evidence hierarchy,
human terminology, Production/Shadow query isolation, deterministic Why,
lambda parity failure behavior, provider isolation and client-secret absence.

Required Python regression groups, the disposable local PostgreSQL database
suite, full repository verification, TypeScript and production build are the
pre-deployment gates. Production desktop/mobile interaction and provider-count
checks remain mandatory before the release is declared complete.
