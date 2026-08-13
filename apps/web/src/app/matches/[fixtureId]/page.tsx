import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Badge } from "@/components/badge";
import { Disclosure, EmptyState, PageHeader, QualityBar, Section } from "@/components/ui";
import { displayTime, displayTimestamp, formatPercent, humanize } from "@/lib/format";
import { getFixtureDetail } from "@/lib/db";
import type { ContextView, HistoryFixture, XiTeamView } from "@/lib/types";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ fixtureId: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { fixtureId } = await params;
  return { title: `Match ${fixtureId.slice(0, 8)}` };
}

function probability(probabilities: Record<string, Record<string, number>>, domain: string, key: string): number | null {
  const group = probabilities[domain];
  const value = group?.[key];
  return typeof value === "number" ? value : null;
}

function ProbabilityRow({ label, value }: { label: string; value: number | null }) {
  return <div className="probability-item"><span>{label}</span><div className="probability-track"><i style={{width:`${(value ?? 0)*100}%`}} /></div><strong>{formatPercent(value)}</strong></div>;
}

function expectedGoals(value: number | undefined): string {
  return value === undefined ? "—" : value.toFixed(2);
}

function HistoryList({ items }: { items: HistoryFixture[] }) {
  if (!items.length) return <p className="subtle-note">No local canonical fixtures in this window.</p>;
  return <div className="history-list">{items.map((item) => <div className="history-item" key={item.id}><time>{displayTimestamp(item.kickoffAt)}</time><strong>{item.venue === "HOME" ? "vs" : "at"} {item.opponent}</strong><span>{item.goalsFor === null ? "Scheduled" : `${item.goalsFor}–${item.goalsAgainst}`}</span></div>)}</div>;
}

function delta(value: number | null): string {
  if (value === null) return "Unavailable";
  return `${value >= 0 ? "+" : ""}${value.toFixed(3)}`;
}

function XiTeam({ value }: { value: XiTeamView }) {
  const expectedStarters = value.players.filter((player) => (player.probabilityStart ?? 0) > 0);
  return <div><p className="eyebrow">{value.teamName}</p><div className="badge-row"><Badge value={value.confirmationState === "CONFIRMED" ? "Confirmed XI" : "Expected XI"}/><Badge value={value.qualityState}/></div><dl className="definition-list"><div className="definition-row"><dt>Stage</dt><dd>{humanize(value.stage)}</dd></div><div className="definition-row"><dt>ΔXI attack / defence</dt><dd className="numeric">{delta(value.deltaAttack)} / {delta(value.deltaDefence)}</dd></div><div className="definition-row"><dt>Continuity</dt><dd>{formatPercent(value.continuity)}</dd></div><div className="definition-row"><dt>Expected changes</dt><dd>{value.expectedStarterChanges?.toFixed(2) ?? "Unavailable"}</dd></div></dl><Disclosure title="Player evidence" meta={`${expectedStarters.length} probability-weighted options`}><table className="data-table"><thead><tr><th>Player</th><th>Role</th><th>Availability</th><th>P(start)</th><th>Expected min</th></tr></thead><tbody>{expectedStarters.map((player) => <tr key={player.id}><td>{player.name}</td><td>{humanize(player.role)}</td><td><Badge value={player.availabilityState}/></td><td className="numeric">{formatPercent(player.probabilityStart)}</td><td className="numeric">{player.expectedMinutes?.toFixed(0) ?? "—"}</td></tr>)}</tbody></table></Disclosure></div>;
}

function contextValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Unknown";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(1);
  return humanize(String(value));
}

function ContextPanel({ value, homeTeam, awayTeam }: { value: ContextView; homeTeam: string; awayTeam: string }) {
  const aggregate = value.aggregateState === "AVAILABLE"
    ? `${value.aggregateHomeGoals}–${value.aggregateAwayGoals} (${value.aggregateHomeDifference && value.aggregateHomeDifference > 0 ? "+" : ""}${value.aggregateHomeDifference ?? 0} ${homeTeam})`
    : humanize(value.aggregateState);
  const homePressure = value.adjacentPressure.home ?? {};
  const awayPressure = value.adjacentPressure.away ?? {};
  return <div className="panel-body"><div className="badge-row"><Badge value={String(value.quality.state ?? "UNKNOWN")}/><Badge value={value.neutralVenueState === "TRUE" ? "NEUTRAL" : value.competitionState}/></div><dl className="definition-list"><div className="definition-row"><dt>Competition phase</dt><dd>{humanize(value.competitionState)}{value.legNumber ? ` · leg ${value.legNumber}` : ""}</dd></div><div className="definition-row"><dt>Aggregate / tie</dt><dd>{aggregate}</dd></div><div className="definition-row"><dt>Rest context</dt><dd>{contextValue(value.rest.state)}</dd></div><div className="definition-row"><dt>Adjacent pressure</dt><dd>{homeTeam}: {contextValue(homePressure.state)} · {awayTeam}: {contextValue(awayPressure.state)}</dd></div><div className="definition-row"><dt>Manager regime</dt><dd>{homeTeam}: {contextValue(value.homeManager.state)} · {awayTeam}: {contextValue(value.awayManager.state)}</dd></div><div className="definition-row"><dt>Neutral venue</dt><dd>{humanize(value.neutralVenueState)}</dd></div><div className="definition-row"><dt>Weather</dt><dd>{contextValue(value.weather.state)}</dd></div><div className="definition-row"><dt>Context version</dt><dd className="numeric">{value.schemaVersion}</dd></div></dl></div>;
}

export default async function FixtureDetailPage({ params }: Props) {
  const { fixtureId } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(fixtureId)) notFound();
  const result = await getFixtureDetail(fixtureId);
  if (!result.data) {
    if (result.databaseState === "CONNECTED") notFound();
    return <><PageHeader eyebrow="Fixture detail" title="Persisted match state unavailable" description="This route cannot resolve a canonical fixture without a connected ElevenVector database."/><EmptyState title="No database connection for this fixture." body={result.message ?? "Configure server-only DATABASE_URL to read persisted fixture state."} databaseState={result.databaseState}/></>;
  }
  const { fixture, prediction, markets, intelligence, decisions, xi, context } = result.data;
  const latestDecision = decisions.at(-1);
  const oneXTwo = prediction ? [
    ["Home", probability(prediction.probabilities,"ONE_X_TWO","home")],
    ["Draw", probability(prediction.probabilities,"ONE_X_TWO","draw")],
    ["Away", probability(prediction.probabilities,"ONE_X_TWO","away")],
  ] as const : [];
  return <><div className="detail-hero"><div><p className="eyebrow">{fixture.competition}</p><h1>{fixture.homeTeam}<span>vs</span>{fixture.awayTeam}</h1><div className="detail-meta"><Badge value={fixture.fixtureStatus}/><Badge value={fixture.whState}/><Badge value={latestDecision?.state ?? "WATCH"}/>{prediction ? <Badge value={prediction.role}/> : null}</div></div><time dateTime={fixture.kickoffAt}>{displayTime(fixture.kickoffAt)}<small>Europe/London · {displayTimestamp(fixture.kickoffAt)}</small></time></div><div className="stack"><div className="two-column"><Section title="Forecast" meta={prediction ? `${humanize(prediction.role)} · ${humanize(prediction.probabilitySource)}` : "Unavailable"}>{prediction ? <><div className="panel-body probability-grid">{oneXTwo.map(([label,value]) => <ProbabilityRow label={label} value={value} key={label}/>)}<ProbabilityRow label="BTTS yes" value={probability(prediction.probabilities,"BTTS","yes")}/><ProbabilityRow label="BTTS no" value={probability(prediction.probabilities,"BTTS","no")}/><ProbabilityRow label="Over 2.5" value={probability(prediction.probabilities,"OVER_2_5","yes")}/><ProbabilityRow label="Under 2.5" value={probability(prediction.probabilities,"OVER_2_5","no")}/></div><div className="subtle-note">Expected goals: home <span className="numeric">{expectedGoals(prediction.lambdas.home)}</span> · away <span className="numeric">{expectedGoals(prediction.lambdas.away)}</span>. Snapshot {humanize(prediction.stage)}; model {prediction.modelVersion}.</div></> : <EmptyState title="No production prediction" body="No immutable M7 prediction snapshot exists for this fixture. ElevenVector does not generate a substitute probability in the web layer."/>}</Section><Disclosure title="Evidence" meta="Collapsed by default"><div className="panel-body"><QualityBar label="Football evidence quality" value={fixture.feq} kind="FEQ"/><QualityBar label="Betting actionability quality" value={fixture.baq} kind="BAQ"/><dl className="definition-list"><div className="definition-row"><dt>Data class</dt><dd>{humanize(fixture.dataClass)}</dd></div><div className="definition-row"><dt>Prediction stage</dt><dd>{humanize(fixture.predictionStage)}</dd></div><div className="definition-row"><dt>Market freshness</dt><dd>{humanize(fixture.marketFreshness)}</dd></div><div className="definition-row"><dt>Identity</dt><dd>Canonical fixture</dd></div><div className="definition-row"><dt>Missing domains</dt><dd>{[!prediction && "prediction", !markets.length && "market", !intelligence.length && "intelligence", !decisions.length && "decision", !xi.home && !xi.away && "player/XI", !context && "context"].filter(Boolean).join(", ") || "None"}</dd></div></dl></div></Disclosure></div><Section title="Player / XI" meta={xi.home || xi.away ? "Persisted M10 evidence" : "Unavailable"}>{xi.home || xi.away ? <div className="panel-body history-columns">{xi.home ? <XiTeam value={xi.home}/> : <p>Home XI unavailable</p>}{xi.away ? <XiTeam value={xi.away}/> : <p>Away XI unavailable</p>}</div> : <EmptyState title="Player/XI evidence not available" body="No cutoff-safe expected or confirmed XI snapshot is persisted for this fixture. The web layer does not fabricate player probabilities."/>}</Section><Section title="Context" meta={context ? "Persisted M11 evidence" : "Unavailable"}>{context ? <ContextPanel value={context} homeTeam={fixture.homeTeam} awayTeam={fixture.awayTeam}/> : <EmptyState title="Context evidence not available" body="No cutoff-safe objective context snapshot is persisted for this fixture. Unknown context remains unknown and the web layer does not infer motivation."/>}</Section><Section title="William Hill" meta={`${markets.length} persisted snapshots`}>{markets.length ? <table className="data-table"><thead><tr><th>Market</th><th>Offered odds</th><th>Fair probability</th><th>Overround</th><th>Evidence</th><th>Observed</th></tr></thead><tbody>{markets.map((market) => <tr key={market.id}><td><strong>{humanize(market.market)}</strong><br/>{humanize(market.sourceProvider)}</td><td className="numeric">{Object.entries(market.odds).map(([key,value])=>`${key} ${Number(value).toFixed(2)}`).join(" · ")}</td><td className="numeric">{market.fairProbabilities ? Object.entries(market.fairProbabilities).map(([key,value])=>`${key} ${formatPercent(Number(value))}`).join(" · ") : "Incomplete"}</td><td className="numeric">{formatPercent(market.overround)}</td><td><span className="badge-row"><Badge value={market.evidenceState}/><Badge value={market.freshnessState}/></span></td><td>{displayTimestamp(market.observedAt)}</td></tr>)}</tbody></table> : <p className="subtle-note">No quote snapshot exists. William Hill availability remains assumed unless explicit live evidence proves otherwise.</p>}</Section><Section title="Market intelligence" meta={`${intelligence.length} comparisons`}>{intelligence.length ? <table className="data-table"><thead><tr><th>Market / outcome</th><th>Scope</th><th>Model</th><th>WH fair</th><th>Offered / fair odds</th><th>Edge</th><th>EV</th></tr></thead><tbody>{intelligence.map((item) => <tr key={item.id}><td><strong>{humanize(item.market)}</strong> · {humanize(item.outcome)}</td><td><Badge value={item.scope}/><br/><span>{humanize(item.state)}</span></td><td className="numeric">{formatPercent(item.modelProbability)}</td><td className="numeric">{formatPercent(item.marketProbability)}</td><td className="numeric">{item.offeredOdds?.toFixed(2) ?? "—"} / {item.modelFairOdds?.toFixed(2) ?? "—"}</td><td className="numeric">{item.edgePp === null ? "—" : `${item.edgePp.toFixed(1)} pp`}</td><td className="numeric">{formatPercent(item.expectedValue)}</td></tr>)}</tbody></table> : <p className="subtle-note">No compatible M7 prediction and M8 market comparison is persisted. The web layer does not calculate edge or EV.</p>}</Section><div className="two-column"><Section title="Decision lifecycle" meta={`${decisions.length} immutable events`}>{decisions.length ? <div className="timeline">{decisions.map((decision) => <div className="timeline-item" key={decision.id}><div><span className="badge-row"><Badge value={decision.state}/><Badge value={decision.mode}/></span><time>{displayTimestamp(decision.decidedAt)}</time></div><p>{decision.reasonCodes.map(humanize).join(" · ")} · {decision.robustnessTier} · {decision.primary ? "Primary" : "Secondary"} · {decision.policyVersion}</p></div>)}</div> : <p className="subtle-note">No M9 decision snapshot exists for this fixture.</p>}</Section><Section title="Snapshot provenance"><div className="panel-body"><dl className="definition-list"><div className="definition-row"><dt>Fixture ID</dt><dd className="numeric">{fixture.id.slice(0,8)}…</dd></div><div className="definition-row"><dt>Prediction snapshot</dt><dd className="numeric">{prediction ? `${prediction.id.slice(0,8)}…` : "None"}</dd></div><div className="definition-row"><dt>Context snapshot</dt><dd className="numeric">{context ? `${context.id.slice(0,8)}…` : "None"}</dd></div><div className="definition-row"><dt>Market snapshots</dt><dd>{markets.length}</dd></div><div className="definition-row"><dt>Decision state</dt><dd>{humanize(latestDecision?.state ?? "WATCH")}</dd></div><div className="definition-row"><dt>Primary selection</dt><dd>{latestDecision?.primary ? "Yes" : "No"}</dd></div></dl></div></Section></div><Section title="Local history" meta="M3 canonical reads"><div className="panel-body history-columns"><div><p className="eyebrow">{fixture.homeTeam} · last five</p><HistoryList items={result.data.homeHistory}/><p className="eyebrow" style={{marginTop:22}}>Next three</p><HistoryList items={result.data.homeNext}/></div><div><p className="eyebrow">{fixture.awayTeam} · last five</p><HistoryList items={result.data.awayHistory}/><p className="eyebrow" style={{marginTop:22}}>Next three</p><HistoryList items={result.data.awayNext}/></div></div></Section></div></>;
}
