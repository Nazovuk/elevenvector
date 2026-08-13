import type { Route } from "next";
import Link from "next/link";

import {
  decisionLabel,
  disagreementLabel,
  displayTime,
  formatDecimal,
  formatEdgePp,
  formatPercent,
  outcomeLabel,
  qualityLabel,
  reasonLabel,
} from "@/lib/format";
import type { ProductMode } from "@/lib/filters";
import { matchHref } from "@/lib/product";
import type { DailyFixture, DecisionView } from "@/lib/types";

function probability(fixture: DailyFixture, outcome: "home" | "draw" | "away"): number | null {
  const value = fixture.probabilities?.ONE_X_TWO?.[outcome];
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
  const reason = fixture.reasonCodes[0] ?? fixture.forecastUnavailableReason ?? "NO_DECISION_SNAPSHOT";
  const title = `${displayTime(fixture.kickoffAt)} ${fixture.homeTeam} versus ${fixture.awayTeam}, ${mode.toLowerCase()}, ${fixture.probabilities ? "forecast available" : "forecast unavailable"}, ${decisionLabel(fixture.decisionState)}`;
  const odds = fixture.marketOdds ?? {};
  return <article className="fixture-card" id={`fixture-${fixture.id}`}>
    <Link
      href={matchHref(fixture.id, query) as Route}
      className="fixture-card-link"
      aria-label={title}
      prefetch={false}
      scroll={false}
    >
      <div className="fixture-card-meta">
        {ranked?.rank ? <span className="fixture-rank">#{ranked.rank}</span> : null}
        <time dateTime={fixture.kickoffAt}>{displayTime(fixture.kickoffAt)}</time>
        <span>{fixture.competition}</span>
        <span className={mode === "SHADOW" ? "mode-shadow" : "mode-production"}>{mode === "SHADOW" ? "Shadow" : "Production"}</span>
      </div>
      <div className="fixture-card-teams"><strong>{fixture.homeTeam}</strong><span>—</span><strong>{fixture.awayTeam}</strong></div>
      {fixture.probabilities ? <div className="card-probabilities" aria-label="ElevenVector 1X2 forecast">
        <span>H <strong>{formatPercent(probability(fixture, "home"), 0)}</strong></span>
        <span>D <strong>{formatPercent(probability(fixture, "draw"), 0)}</strong></span>
        <span>A <strong>{formatPercent(probability(fixture, "away"), 0)}</strong></span>
        {fixture.lambdas ? <small>xG-model {formatDecimal(fixture.lambdas.home)} — {formatDecimal(fixture.lambdas.away)}</small> : null}
      </div> : <div className="card-forecast-missing"><strong>Forecast unavailable</strong><span>{reasonLabel(fixture.forecastUnavailableReason)}</span></div>}
      <div className="card-market">
        <span className="card-label">William Hill</span>
        <div><span>H {formatDecimal(odds.HOME ?? null)}</span><span>D {formatDecimal(odds.DRAW ?? null)}</span><span>A {formatDecimal(odds.AWAY ?? null)}</span></div>
      </div>
      <div className="card-disagreement">
        {comparison?.edgePp !== null && comparison ? <><span className="card-label">{ranked ? "Ranked opportunity" : disagreementLabel(comparison.edgePp)}</span><strong>{outcomeLabel(comparison.outcome)} {formatEdgePp(comparison.edgePp)}</strong></> : <><span className="card-label">Difference</span><strong>No comparison</strong></>}
      </div>
      <div className="card-trust">
        <span>Football evidence <strong>{qualityLabel(fixture.feq, "FEQ")}</strong></span>
        <span>Market evidence <strong>{qualityLabel(fixture.baq, "BAQ")}</strong></span>
      </div>
      <div className="card-decision">
        <strong>{decisionLabel(fixture.decisionState)}</strong>
        <span>{reasonLabel(reason)}</span>
        {alternates.length ? <small>Also ranked: {alternates.map((item) => `${outcomeLabel(item.outcome)} #${item.rank}`).join(" · ")}</small> : null}
      </div>
      <span className="card-open" aria-hidden="true">Open →</span>
    </Link>
  </article>;
}
