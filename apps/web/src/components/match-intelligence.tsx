import type { Route } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { CompactEvidenceMeter, QualityBar } from "@/components/ui";
import { getDailyFixtures, getFixtureDetail, getTopSelections } from "@/lib/db";
import { filterFixtures, one, productMode } from "@/lib/filters";
import {
  decisionDetail,
  decisionHeading,
  decisionLabel,
  decisionReadinessLabel,
  decisionReasonSentence,
  disagreementLabel,
  displayTime,
  displayTimestamp,
  formatDecimal,
  formatEdgePp,
  formatEv,
  formatPercent,
  outcomeLabel,
  probabilitySourceLabel,
  reasonLabel,
  resultLabel,
} from "@/lib/format";
import { boardQuery, boardView, fixtureUniverse, isOneXTwoMarket, largestDisagreement, matchHref, neighbourFixtures, orderedOneXTwo, todayHref } from "@/lib/product";
import type { DecisionView, HistoryFixture, IntelligenceView } from "@/lib/types";
import { buildWhyModel } from "@/lib/why";
import { getOptionalWatchlistFixtureState } from "@/lib/watchlist";
import { WatchlistControl } from "@/components/watchlist-control";

type SearchParams = Record<string, string | string[] | undefined>;

function probability(values: Record<string, Record<string, number>>, domain: string, key: string): number | null {
  const value = values[domain]?.[key];
  return typeof value === "number" ? value : null;
}

function outcomeProbability(values: Record<string, Record<string, number>>, outcome: string): number | null {
  return probability(values, "ONE_X_TWO", outcome.toLowerCase());
}

function History({ team, items }: { team: string; items: HistoryFixture[] }) {
  return <div className="team-form"><h3>{team}</h3>{items.length ? <div className="form-list">{items.map((item) => <div key={item.id}><span className={`result result-${resultLabel(item.goalsFor, item.goalsAgainst).toLowerCase()}`}>{resultLabel(item.goalsFor, item.goalsAgainst)}</span><strong>{item.venue === "HOME" ? "vs" : "at"} {item.opponent}</strong><span>{item.goalsFor}–{item.goalsAgainst}</span><time>{displayTimestamp(item.kickoffAt)}</time></div>)}</div> : <p className="compact-missing">No canonical recent matches</p>}</div>;
}

function comparisonClass(value: IntelligenceView, largestId: string | undefined, rankedId: string | undefined): string {
  if (value.id === rankedId) return "comparison-ranked";
  if (value.id === largestId) return "comparison-largest";
  return "";
}

const BAQ_COMPONENT_LABELS = [
  ["bookmaker_confirmation", "Bookmaker confirmation"],
  ["quote_freshness", "Quote freshness"],
  ["market_completeness", "Market completeness"],
  ["market_identity", "Market identity"],
  ["provider_consistency", "Provider consistency"],
  ["prediction_quote_timestamp_integrity", "Prediction/quote timing integrity"],
] as const;

const BAQ_CAP_LABELS: Record<string, string> = {
  WH_NOT_CONFIRMED: "Bookmaker confirmation limited the final BAQ.",
  MARKET_STALE: "Quote freshness limited the final BAQ.",
  MARKET_MAPPING_UNRESOLVED: "Unresolved market identity set the final BAQ to zero.",
  MARKET_CONFLICTED: "Conflicting provider evidence limited the final BAQ.",
  TIMESTAMP_INTEGRITY_FAILURE: "Prediction/quote timing failure set the final BAQ to zero.",
};

function BaqBreakdown({ decision }: { decision: DecisionView | null }) {
  if (!decision) return <div className="baq-unavailable"><strong>Market evidence quality</strong><span>No decision snapshot is available.</span></div>;
  const evidence = decision.baqEvidence;
  return <details className="baq-breakdown">
    <summary>Market evidence quality <span>{Math.round(decision.baq)} / 100</span></summary>
    {evidence.status === "COMPONENT_AWARE" && evidence.components ? <div className="baq-breakdown-body">
      <div className="baq-score-context"><span>Weighted evidence <strong>{Math.round(evidence.weightedScore ?? decision.baq)} / 100</strong></span><span>Final BAQ <strong>{Math.round(decision.baq)} / 100</strong></span></div>
      <dl>{BAQ_COMPONENT_LABELS.map(([key, label]) => { const value = evidence.components?.[key]; return <div key={key}><dt>{label}</dt><dd>{typeof value === "number" ? `${Math.round(value)} / 100` : "Unavailable"}</dd></div>; })}</dl>
      {evidence.capReasonCodes.length ? <div className="baq-cap-note"><strong>Governed cap applied</strong>{evidence.capReasonCodes.map((reason) => <span key={reason}>{BAQ_CAP_LABELS[reason] ?? reason}</span>)}</div> : <p className="baq-cap-clear">No governed BAQ cap changed the weighted result.</p>}
      <small>BAQ describes market evidence quality. It is not validated predictive confidence.</small>
    </div> : <div className="baq-unavailable"><strong>Component breakdown unavailable</strong><span>{evidence.status === "LEGACY_COMPONENTS_UNAVAILABLE" ? "This historical decision snapshot predates component persistence." : evidence.unavailableReason ?? "The decision snapshot records a canonical unavailable state."}</span><small>The aggregate BAQ remains valid; missing components are not treated as zero.</small></div>}
  </details>;
}

export async function MatchIntelligence({ fixtureId, searchParams, embedded = false }: { fixtureId: string; searchParams: SearchParams; embedded?: boolean }) {
  const parsedMode = productMode(one(searchParams.mode));
  const mode = parsedMode === "SHADOW" ? "SHADOW" : "PRODUCTION";
  const date = one(searchParams.date);
  const detailPromise = getFixtureDetail(fixtureId, mode);
  const watchlistPromise = getOptionalWatchlistFixtureState(fixtureId);
  const boardPromise = date ? Promise.all([getDailyFixtures(date, mode, one(searchParams.horizon) === "1"), getTopSelections(mode, date, one(searchParams.horizon) === "1")]) : null;
  const [detail, board, watchlistState] = await Promise.all([detailPromise, boardPromise, watchlistPromise]);
  if (!detail.data) notFound();
  const data = detail.data;
  const { fixture, prediction, markets, intelligence, decisions, xi, context, schedule } = data;
  const comparisons = orderedOneXTwo(intelligence);
  const largest = largestDisagreement(comparisons);
  const latestDecision = decisions.find((decision) => decision.id === fixture.decisionSnapshotId) ?? null;
  const ranked = board?.[1].data.find((item) => item.fixtureId === fixtureId) ?? null;
  const rankedComparison = ranked ? comparisons.find((item) => item.market === ranked.market && item.outcome === ranked.outcome) ?? null : null;
  const query = boardQuery(searchParams);
  if (date) query.set("date", date);
  if (mode === "SHADOW") query.set("mode", "SHADOW"); else query.delete("mode");
  const filters = { competition: one(searchParams.competition), wh: one(searchParams.wh), decision: one(searchParams.decision), prediction: one(searchParams.prediction), market: one(searchParams.market) };
  const universe = board ? fixtureUniverse(filterFixtures(board[0].data, filters), boardView(one(searchParams.view)), board[1].data) : [];
  const neighbours = neighbourFixtures(universe, fixtureId);
  const wh = markets.find((market) => isOneXTwoMarket(market.market)) ?? null;
  const why = buildWhyModel({ prediction, competitionId: fixture.competitionId, homeTeamId: fixture.homeTeamId, awayTeamId: fixture.awayTeamId, schedule, context });
  const expectedTotal = prediction ? (prediction.lambdas.home ?? 0) + (prediction.lambdas.away ?? 0) : null;
  const closeHref = todayHref(query, fixtureId);
  const productionQuery = new URLSearchParams(query); productionQuery.delete("mode");
  const shadowQuery = new URLSearchParams(query); shadowQuery.set("mode", "SHADOW");
  const decisionReason = decisionReasonSentence({ decisionState: fixture.decisionState, edgePp: largest?.edgePp ?? null, feq: fixture.feq, baq: fixture.baq, forecastUnavailableReason: prediction ? null : fixture.forecastUnavailableReason });
  const broadEvidence = prediction?.dataClass === "MODEL_BROAD";

  return <article className={`match-intelligence ${embedded ? "match-intelligence-embedded" : "match-intelligence-page"}`}>
    <header className="intelligence-header">
      <div className="intelligence-kicker"><span>{fixture.competition}</span><time>{displayTime(fixture.kickoffAt)}</time><nav className="drawer-mode-control" aria-label="Fixture product mode"><Link href={matchHref(fixtureId, productionQuery) as Route} replace scroll={false} aria-current={mode === "PRODUCTION" ? "page" : undefined}>Production</Link><Link href={matchHref(fixtureId, shadowQuery) as Route} replace scroll={false} aria-current={mode === "SHADOW" ? "page" : undefined}>Shadow</Link></nav>{mode === "SHADOW" ? <span className="mode-shadow">Not production validated</span> : null}</div>
      <div className="intelligence-title-row"><div><h1>{fixture.homeTeam} <span>—</span> {fixture.awayTeam}</h1><p>{decisionHeading(fixture.decisionState)} · {decisionDetail(fixture.decisionState)}</p></div><div className="intelligence-owner-actions">{watchlistState ? <WatchlistControl fixtureId={fixtureId} saved={watchlistState.data} /> : null}{!embedded ? <Link href={closeHref as Route}>← Today</Link> : null}</div></div>
      <nav className="fixture-neighbours" aria-label="Fixture navigation">
        {neighbours.previous ? <Link href={matchHref(neighbours.previous.id, query) as Route} replace scroll={false} aria-label={`Previous match, ${neighbours.previous.homeTeam} versus ${neighbours.previous.awayTeam}`}>← Previous</Link> : <span aria-disabled="true">← Previous</span>}
        <span>{universe.length ? `${universe.findIndex((item) => item.id === fixtureId) + 1} / ${universe.length}` : "Direct view"}</span>
        {neighbours.next ? <Link href={matchHref(neighbours.next.id, query) as Route} replace scroll={false} aria-label={`Next match, ${neighbours.next.homeTeam} versus ${neighbours.next.awayTeam}`}>Next →</Link> : <span aria-disabled="true">Next →</span>}
      </nav>
    </header>

    <section className="decision-cockpit" aria-label="Match decision cockpit">
      <div className="cockpit-decision"><div><span className="section-label">Decision</span><strong>{decisionHeading(fixture.decisionState)}</strong><span>{decisionDetail(fixture.decisionState)}</span></div><p>{decisionReason}</p><Link href="#why-model" replace>Why ↓</Link></div>
      <div className="cockpit-comparison"><span className="section-label">Model vs market</span><div className="cockpit-probabilities"><strong>ElevenVector</strong>{(["HOME", "DRAW", "AWAY"] as const).map((outcome) => <span key={outcome}>{outcome[0]} <b>{prediction ? formatPercent(outcomeProbability(prediction.probabilities, outcome), 0) : "—"}</b></span>)}</div><div className="cockpit-probabilities"><strong>WH fair</strong>{(["HOME", "DRAW", "AWAY"] as const).map((outcome) => <span key={outcome}>{outcome[0]} <b>{formatPercent(wh?.fairProbabilities?.[outcome] ?? null, 0)}</b></span>)}</div><small>WH odds {formatDecimal(wh?.odds.HOME ?? null)} · {formatDecimal(wh?.odds.DRAW ?? null)} · {formatDecimal(wh?.odds.AWAY ?? null)}</small></div>
      <div className="cockpit-difference"><span className="section-label">Primary disagreement</span><strong>{largest ? `${outcomeLabel(largest.outcome)} ${formatEdgePp(largest.edgePp)}` : "Unavailable"}</strong><span>{largest ? disagreementLabel(largest.edgePp) : "No model-market comparison"}</span>{rankedComparison && largest && rankedComparison.id !== largest.id ? <small>Ranked: {outcomeLabel(rankedComparison.outcome)} {formatEdgePp(rankedComparison.edgePp)}</small> : null}{largest?.expectedValue !== null && largest ? <small className="cockpit-ev">Raw EV {formatEv(largest.expectedValue)} · secondary</small> : null}</div>
      <div className="cockpit-evidence"><span className="section-label">Evidence and readiness</span><CompactEvidenceMeter label="Football" value={fixture.feq} kind="FEQ"/><CompactEvidenceMeter label="Market" value={fixture.baq} kind="BAQ"/><strong>{decisionReadinessLabel(fixture.decisionState)}</strong></div>
    </section>

    {!prediction ? <div className="compact-unavailable"><strong>Forecast · {reasonLabel(fixture.forecastUnavailableReason)}</strong><span>William Hill and objective context remain available below.</span></div> : null}

    <section className="intelligence-section why-section" id="why-model">
      <div className="intelligence-section-heading"><div><span className="section-label">Deterministic explanation</span><h2>Why ElevenVector sees it this way</h2></div><span className={why.parityPassed ? "parity-pass" : "parity-limited"}>{why.parityPassed ? "Model parity verified" : "Causal detail limited"}</span></div>
      {why.diagnostic ? <p className="compact-unavailable">{why.diagnostic}</p> : null}
      {why.baselineHeavy ? <div className="baseline-heavy-note"><strong>Baseline-heavy forecast</strong><span>Team attack and defence contributions are neutral in the linked artifact; pooled competition and home effects dominate.</span></div> : null}
      <div className="why-grid">{why.signals.map((signal) => <div className="why-signal" key={`${signal.label}-${signal.role}`}><span className={`direction direction-${signal.direction.toLowerCase()}`} aria-hidden="true">{signal.direction === "UP" ? "↑" : signal.direction === "DOWN" ? "↓" : signal.direction === "NEUTRAL" ? "→" : "·"}</span><div><strong>{signal.label}</strong><span>{signal.state}</span>{signal.detail ? <small>{signal.detail}</small> : null}</div><em>{signal.role === "MODEL_DRIVER" ? "Model driver" : signal.role === "CONTEXT_ONLY" ? "Context only" : signal.role === "UNAVAILABLE" ? "Unavailable" : "Not applicable"}</em></div>)}</div>
      {broadEvidence ? <div className="baseline-heavy-note"><strong>Supporting football evidence</strong><span>Shots, possession and passing improve football evidence quality (FEQ). They are not inputs to this B3 forecast; its model drivers are listed above.</span></div> : null}
    </section>

    {prediction ? <section className="intelligence-section forecast-section">
      <div className="intelligence-section-heading"><div><span className="section-label">Forecast</span><h2>ElevenVector probabilities</h2></div><span>{probabilitySourceLabel(prediction.probabilitySource)}</span></div>
      <div className="forecast-bars">{(["HOME", "DRAW", "AWAY"] as const).map((outcome) => { const value = outcomeProbability(prediction.probabilities, outcome); return <div key={outcome}><span>{outcomeLabel(outcome)}</span><i><b style={{ width: `${(value ?? 0) * 100}%` }} /></i><strong>{formatPercent(value)}</strong></div>; })}</div>
      <div className="forecast-secondary"><span>xG-model <strong>{formatDecimal(prediction.lambdas.home)} — {formatDecimal(prediction.lambdas.away)}</strong></span><span>Expected total <strong>{formatDecimal(expectedTotal)}</strong></span><span>BTTS yes / no <strong>{formatPercent(probability(prediction.probabilities, "BTTS", "yes"), 0)} / {formatPercent(probability(prediction.probabilities, "BTTS", "no"), 0)}</strong></span><span>O/U 2.5 <strong>{formatPercent(probability(prediction.probabilities, "OVER_2_5", "yes"), 0)} / {formatPercent(probability(prediction.probabilities, "OVER_2_5", "no"), 0)}</strong></span></div>
    </section> : null}

    <section className="intelligence-section market-comparison-section">
      <div className="intelligence-section-heading"><div><span className="section-label">William Hill</span><h2>1X2 comparison</h2></div><span>{wh ? `${wh.freshnessState.toLowerCase()} · ${displayTimestamp(wh.observedAt)}` : "Price unavailable"}</span></div>
      {comparisons.length ? <div className="comparison-list"><div className="comparison-head"><span>Outcome</span><span>ElevenVector</span><span>WH fair</span><span>WH odds</span><span>Difference</span></div>{comparisons.map((value) => <div className={comparisonClass(value, largest?.id, rankedComparison?.id)} key={value.id}><strong>{outcomeLabel(value.outcome)}</strong><span>{formatPercent(value.modelProbability)}</span><span>{formatPercent(value.marketProbability)}</span><span>{formatDecimal(value.offeredOdds)}</span><span><b>{formatEdgePp(value.edgePp)}</b><small>Raw EV {formatEv(value.expectedValue)}</small></span></div>)}</div> : wh ? <div className="comparison-list market-only">{(["HOME", "DRAW", "AWAY"] as const).map((outcome) => <div key={outcome}><strong>{outcomeLabel(outcome)}</strong><span>Forecast unavailable</span><span>WH fair {formatPercent(wh.fairProbabilities?.[outcome] ?? null)}</span><span>Odds {formatDecimal(wh.odds[outcome] ?? null)}</span></div>)}</div> : <p className="compact-missing">William Hill · Price unavailable</p>}
      {ranked && largest && ranked.outcome !== largest.outcome ? <p className="comparison-note"><strong>Ranked opportunity:</strong> {outcomeLabel(ranked.outcome)} {formatEdgePp(ranked.edge === null ? null : ranked.edge * 100)} · distinct from largest absolute disagreement, {outcomeLabel(largest.outcome)} {formatEdgePp(largest.edgePp)}.</p> : null}
    </section>

    <section className="intelligence-section evidence-section"><div className="intelligence-section-heading"><div><span className="section-label">Evidence quality</span><h2>Separate evidence channels</h2></div><strong>{decisionLabel(fixture.decisionState)}</strong></div><div className="evidence-grid"><QualityBar label="Football evidence" value={fixture.feq} kind="FEQ"/><QualityBar label="Market evidence" value={fixture.baq} kind="BAQ"/></div><BaqBreakdown decision={latestDecision}/></section>

    <section className="intelligence-section team-intelligence"><div className="intelligence-section-heading"><div><span className="section-label">Team intelligence</span><h2>Recent form and schedule</h2></div><span>Context only unless marked otherwise</span></div><div className="team-history-grid"><History team={fixture.homeTeam} items={data.homeHistory}/><History team={fixture.awayTeam} items={data.awayHistory}/></div><div className="compact-row"><strong>H2H</strong><span>{data.h2h.length ? `${data.h2h.length} canonical meeting${data.h2h.length === 1 ? "" : "s"}` : "No canonical meetings"}</span></div><div className="schedule-grid"><div><strong>{fixture.homeTeam}</strong><span>Previous {data.homeHistory[0]?.opponent ?? "not available"}</span><span>Rest {schedule?.home.restDays ?? "—"} days</span><span>Next {data.homeNext[0]?.opponent ?? "not available"}</span></div><div><strong>{fixture.awayTeam}</strong><span>Previous {data.awayHistory[0]?.opponent ?? "not available"}</span><span>Rest {schedule?.away.restDays ?? "—"} days</span><span>Next {data.awayNext[0]?.opponent ?? "not available"}</span></div></div></section>

    {xi.home || xi.away ? <details className="intelligence-disclosure"><summary>Player / XI <span>{xi.home?.confirmationState ?? xi.away?.confirmationState}</span></summary><div className="compact-detail-grid">{[xi.home, xi.away].filter(Boolean).map((team) => <div key={team!.id}><strong>{team!.teamName}</strong><span>{team!.confirmationState === "CONFIRMED" ? "Confirmed XI" : "Expected XI"}</span><span>Continuity {formatPercent(team!.continuity)}</span><span>Expected changes {team!.expectedStarterChanges?.toFixed(1) ?? "—"}</span></div>)}</div></details> : <div className="compact-row"><strong>XI</strong><span>Not available</span></div>}
    {context ? <details className="intelligence-disclosure"><summary>Objective context <span>{String(context.quality.state ?? "Partial")}</span></summary><div className="compact-detail-grid"><span>Competition phase · {context.competitionState.toLowerCase()}</span><span>Neutral venue · {context.neutralVenueState.toLowerCase()}</span><span>Manager regimes · objective state only</span><span>Weather · {String(context.weather.state ?? "not available")}</span></div></details> : <div className="compact-row"><strong>Context</strong><span>Not available</span></div>}
    <details className="intelligence-disclosure provenance"><summary>Technical provenance <span>Internal audit</span></summary><dl><div><dt>Prediction snapshot</dt><dd>{prediction?.id ?? "None"}</dd></div><div><dt>Model route</dt><dd>{prediction?.routeLabel ?? "None"}</dd></div><div><dt>Evidence class</dt><dd>{broadEvidence ? "Broad football evidence" : prediction ? "Basic football evidence" : "None"}</dd></div><div><dt>Model family</dt><dd>{prediction?.artifactVariant ?? "None"}</dd></div><div><dt>Artifact</dt><dd>{prediction?.artifactId ?? "None"}</dd></div><div><dt>Feature snapshot</dt><dd>{prediction?.featureSnapshotId ?? "None"}</dd></div><div><dt>Driver parity</dt><dd>{why.parityPassed ? `Passed ≤ 1e-9 (home ${why.lambdaDeltaHome?.toExponential(2)}, away ${why.lambdaDeltaAway?.toExponential(2)})` : "Unavailable"}</dd></div><div><dt>Decision policy</dt><dd>{latestDecision?.policyVersion ?? "None"}</dd></div></dl></details>
  </article>;
}
