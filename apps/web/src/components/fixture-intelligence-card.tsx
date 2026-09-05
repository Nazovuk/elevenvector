import type { Route } from "next";
import Link from "next/link";

import { CompactEvidenceMeter } from "@/components/ui";
import {
  decisionDetail,
  decisionHeading,
  decisionReasonSentence,
  decisionReadinessLabel,
  disagreementLabel,
  displayTime,
  formatDecimal,
  formatEdgePp,
  formatEv,
  formatPercent,
  humanize,
  outcomeLabel,
  reasonLabel,
} from "@/lib/format";
import type { ProductMode } from "@/lib/filters";
import { matchHref } from "@/lib/product";
import type { DailyFixture, DecisionView } from "@/lib/types";

const OUTCOMES = ["HOME", "DRAW", "AWAY"] as const;

function probability(fixture: DailyFixture, outcome: "HOME" | "DRAW" | "AWAY"): number | null {
  const value = fixture.probabilities?.ONE_X_TWO?.[outcome.toLowerCase()];
  return typeof value === "number" ? value : null;
}

export function FixtureIntelligenceCard({ fixture, mode, query, ranked, alternates = [] }: {
  fixture: DailyFixture;
  mode: ProductMode;
  query: URLSearchParams;
  ranked?: DecisionView;
  alternates?: DecisionView[];
}) {
  const comparison = ranked ? {
    outcome: ranked.outcome,
    edgePp: ranked.edge === null ? null : ranked.edge * 100,
    expectedValue: ranked.expectedValue,
  } : fixture.largestDisagreement;
  const edgePp = comparison?.edgePp ?? null;
  const forecastReason = fixture.probabilities ? null : fixture.forecastUnavailableReason;
  const reason = decisionReasonSentence({
    decisionState: fixture.decisionState,
    edgePp,
    feq: fixture.feq,
    baq: fixture.baq,
    forecastUnavailableReason: forecastReason,
  });
  const title = `${displayTime(fixture.kickoffAt)} ${fixture.homeTeam} versus ${fixture.awayTeam}, ${mode.toLowerCase()}, ${fixture.probabilities ? "forecast available" : "forecast unavailable"}, ${decisionHeading(fixture.decisionState)} ${decisionDetail(fixture.decisionState)}`;
  const odds = fixture.marketOdds ?? {};
  const fair = fixture.marketFairProbabilities ?? {};
  const productionEmpty = mode === "PRODUCTION" && !fixture.probabilities;

  return <article className={`fixture-card fixture-card-${mode.toLowerCase()}`} id={`fixture-${fixture.id}`} data-forecast={fixture.probabilities ? "available" : "unavailable"} data-unavailable-reason={forecastReason ?? undefined}>
    <Link href={matchHref(fixture.id, query) as Route} className="fixture-card-link" aria-label={title} prefetch={false} scroll={false}>
      <div className="fixture-match-zone">
        <div className="fixture-card-meta">
          {ranked?.rank ? <span className="fixture-rank">#{ranked.rank} by Shadow ranking</span> : null}
          <time dateTime={fixture.kickoffAt}>{displayTime(fixture.kickoffAt)}</time>
          <span>{fixture.competition}</span>
        </div>
        <div className="fixture-card-teams"><strong>{fixture.homeTeam}</strong><span>—</span><strong>{fixture.awayTeam}</strong></div>
      </div>

      <div className="card-model-market" aria-label="ElevenVector and William Hill fair probabilities">
        <div className="comparison-key"><span>View</span><span>H</span><span>D</span><span>A</span></div>
        <div className="comparison-row model-row"><strong>ElevenVector</strong>{OUTCOMES.map((outcome) => <span key={outcome}>{formatPercent(probability(fixture, outcome), 0)}</span>)}</div>
        <div className="comparison-row market-row"><strong>WH fair</strong>{OUTCOMES.map((outcome) => <span key={outcome}>{formatPercent(fair[outcome] ?? null, 0)}</span>)}</div>
        <small>{fixture.probabilities ? `${fixture.routeLabel ? `${fixture.routeLabel} · ` : ""}${fixture.lambdas ? `xG-model ${formatDecimal(fixture.lambdas.home)} — ${formatDecimal(fixture.lambdas.away)}` : "Forecast available"}` : productionEmpty ? fixture.marketAvailable ? "William Hill benchmark only" : "Market evidence unavailable" : reasonLabel(fixture.forecastUnavailableReason)}</small>
        <small>WH odds {OUTCOMES.map((outcome) => formatDecimal(odds[outcome] ?? null)).join(" · ")}</small>
      </div>

      <div className="card-disagreement">
        {productionEmpty ? <><span className="card-label">Market status</span><strong>{fixture.marketAvailable ? "William Hill available" : "Market unavailable"}</strong><span>{fixture.marketAvailable ? humanize(fixture.marketFreshness) : "No persisted market snapshot"}</span></> : <><span className="card-label">{ranked ? "Ranked opportunity" : "Largest disagreement"}</span>{edgePp !== null && comparison ? <><strong>{outcomeLabel(comparison.outcome)} {formatEdgePp(edgePp)}</strong><span>{disagreementLabel(edgePp)}</span></> : <><strong>No comparison</strong><span>Model view unavailable</span></>}{ranked?.rank ? <small>{decisionReadinessLabel(fixture.decisionState)}</small> : null}{ranked && comparison?.expectedValue !== null && comparison ? <small className="card-ev">Raw EV {formatEv(comparison.expectedValue)} · secondary</small> : null}</>}
      </div>

      <div className="card-trust" aria-label="Separate football and market evidence">
        {productionEmpty ? <><div className="production-card-state"><span>Context</span><strong>{humanize(fixture.contextState)}</strong></div><div className="production-card-state"><span>XI</span><strong>{humanize(fixture.xiState)}</strong></div></> : <><CompactEvidenceMeter label="Football evidence" value={fixture.feq} kind="FEQ" /><CompactEvidenceMeter label="Market evidence" value={fixture.baq} kind="BAQ" /></>}
      </div>

      <div className="card-decision">
        <span className="card-label">Decision</span>
        <strong>{decisionHeading(fixture.decisionState)}</strong>
        <span>{productionEmpty ? "Production forecast unavailable" : decisionDetail(fixture.decisionState)}</span>
        {mode === "PRODUCTION" && !fixture.probabilities ? null : <p>{reason}</p>}
        {alternates.length ? <small>Also ranked: {alternates.map((item) => `${outcomeLabel(item.outcome)} #${item.rank}`).join(" · ")}</small> : null}
      </div>
      <span className="card-open" aria-hidden="true" />
    </Link>
  </article>;
}
