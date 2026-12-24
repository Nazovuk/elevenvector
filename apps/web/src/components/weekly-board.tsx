import Link from "next/link";
import { Badge } from "@/components/badge";
import { EmptyState, PageHeader } from "@/components/ui";
import { displayDate, displayDateRange, displayTime, displayTimestamp, formatDecimal, formatPercent, formatQuality, reasonLabel } from "@/lib/format";
import type { ChampionStatus, DataEnvelope } from "@/lib/types";
import { londonDay, qualityThreshold, type WeeklyBoard, type WeeklyFixture } from "@/lib/weekly";

const B3_HASH = "6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10";
function Evidence({ label, present }: { label: string; present: boolean }) {
  return <span className={present ? "weekly-evidence-present" : ""}>{label}: {present ? "available" : "unavailable"}</span>;
}
function WeeklyFixtureCard({ item }: { item: WeeklyFixture }) {
  const f = item.fixture;
  const probabilities = f.probabilities?.ONE_X_TWO;
  const reason = f.reasonCodes[0] ?? item.forecastReason;
  return <article className="weekly-fixture" aria-labelledby={`weekly-${f.id}`}>
    <div className="weekly-fixture-identity">
      <p><time dateTime={f.kickoffAt}>{displayTime(f.kickoffAt)} London</time> · {f.competition}</p>
      <h3 id={`weekly-${f.id}`}><Link href={`/matches/${f.id}?mode=SHADOW`} prefetch={false}>{f.homeTeam} — {f.awayTeam}<span className="sr-only"> · Shadow match detail and Why</span></Link></h3>
      <p>{f.fixtureStatus} · {item.marketEligible ? "Market eligible by policy" : "Market ineligible by policy"}</p>
      <p>Feature: {item.featureState} · {item.featureReason}</p>
      {item.featureAttemptAt ? <p>Feature attempted: {displayTimestamp(item.featureAttemptAt)} UTC</p> : null}
      {!item.featurePresent && item.featureRetryAfter ? <p>Feature retry not before: {displayTimestamp(item.featureRetryAfter)} UTC</p> : null}
      <div className="weekly-evidence" aria-label="Independent evidence stages">
        <Evidence label="Fixture" present={true} /><Evidence label="Feature" present={item.featurePresent} />
        <Evidence label="Shadow" present={!!f.predictionStage} /><Evidence label="Market" present={item.marketState === "AVAILABLE"} />
        <span>Decision: {f.decisionSnapshotId ? "assessed" : "unassessed"}</span><span>Complete intelligence: {item.complete ? "available" : "unavailable"}</span>
      </div>
    </div>
    <div className="weekly-analysis">
      <strong>Shadow forecast</strong>
      {probabilities ? <><p className="numeric">H {formatPercent(probabilities.home, 1)} · D {formatPercent(probabilities.draw, 1)} · A {formatPercent(probabilities.away, 1)}</p><p>{item.artifactHash === B3_HASH ? "B3 · " : ""}{f.routeLabel} · {f.predictionStage} · {f.probabilitySource} · unvalidated</p><p>Forecast: {displayTimestamp(item.forecastAt)} UTC</p><details><summary>Artifact provenance</summary><p>Artifact {item.artifactId ?? "unavailable"}</p><p className="weekly-hash">SHA256 {item.artifactHash ?? "unavailable"}</p></details></> : <p>{reasonLabel(item.forecastReason)}</p>}
    </div>
    <div className="weekly-analysis">
      <strong>William Hill · 1X2</strong><p><Badge value={item.marketState} label={item.marketState.replaceAll("_", " ")} /></p>
      {f.marketOdds ? <><p className="numeric">H {formatDecimal(f.marketOdds.HOME ?? null)} · D {formatDecimal(f.marketOdds.DRAW ?? null)} · A {formatDecimal(f.marketOdds.AWAY ?? null)}</p><p>{item.marketState === "STALE" ? "Retained prices only · not current" : "Persisted prices"}</p><p>{item.provider ?? "Provider unavailable"} · event {item.providerEventId ?? "unavailable"}</p><p>Observed: {displayTimestamp(f.marketObservedAt)} UTC<br />Retrieved: {displayTimestamp(item.retrievedAt)} UTC</p></> : <p>No persisted 1X2 prices. Missing prices are not zero.</p>}
      {item.marketReason ? <p>{reasonLabel(item.marketReason)} <code>{item.marketReason}</code></p> : null}
      {item.attemptAt ? <p>Last attempt: {displayTimestamp(item.attemptAt)} UTC</p> : null}
      {item.retryAfter ? <p>Retry not before: {displayTimestamp(item.retryAfter)} UTC</p> : null}
    </div>
    <div className="weekly-analysis">
      <strong>Quality & decision</strong>
      <p>FEQ {f.feq === null ? "unavailable" : formatQuality(f.feq, "FEQ")} · {f.feq === null ? "unassessed" : "assessed"}<br />BAQ {f.baq === null ? "unavailable" : formatQuality(f.baq, "BAQ")} · {f.baq === null ? "unassessed" : "assessed"}</p>
      <p>FEQ / BAQ: {qualityThreshold(item.decisionPolicy)}</p>
      <p>{f.decisionSnapshotId ? <Badge value={f.decisionState} /> : "Decision not yet assessed"}</p>
      {reason ? <p>{reasonLabel(reason)} <code>{reason}</code></p> : null}
      {f.reasonCodes.slice(1).map(code => <p key={code}>{reasonLabel(code)} <code>{code}</code></p>)}
      {item.decisionAt ? <p>Assessed: {displayTimestamp(item.decisionAt)} UTC</p> : null}
      <Link className="weekly-detail-link" href={`/matches/${f.id}?mode=SHADOW`} prefetch={false}>Match detail & Why →</Link>
    </div>
  </article>;
}
export function WeeklyIntelligenceBoard({ result, champion }: { result: DataEnvelope<WeeklyBoard | null>; champion: DataEnvelope<ChampionStatus> }) {
  const board = result.data;
  if (!board) return <><PageHeader eyebrow="Persisted football intelligence" title="Weekly intelligence" description="Current London Monday–Sunday bulletin." /><EmptyState title="Weekly evidence is unavailable" body="The persisted bulletin could not be read. Return to Weekly later; no acquisition or provider request is triggered by this page." databaseState={result.databaseState}><Link href="/weekly">Return to Weekly</Link></EmptyState></>;
  const provisional = board.status !== "COMPLETE";
  return <div className="weekly-board">
    <PageHeader eyebrow="Persisted football intelligence" title="Weekly intelligence" description={`${displayDateRange(board.weekStart, board.weekEnd)} · Europe/London`} />
    <section className="panel weekly-bulletin" aria-label="Weekly bulletin completeness">
      <div><h2>Fixture bulletin <Badge value={board.status} label={board.status} /></h2><p>{board.fixtures.length} governed fixtures · {provisional ? "provisional count; unacquired dates may add fixtures" : "complete acquisition coverage"}</p></div>
      <p>Stored bulletin: {board.storedStatus ?? "Not yet acquired"}. {board.status === "ACQUIRING" ? "A current acquisition phase is running; coverage is still partial." : board.status === "BLOCKED" ? "Acquisition is blocked; coverage is partial." : ""}</p>
      <p>Acquired London dates: {board.days.filter(day => day.acquired).map(day => displayDate(day.date)).join(" · ") || "None confirmed"}</p>
      <p>Pending provider date partitions (UTC): {board.pendingPartitions.join(" · ") || "None"}</p>
      <p>Last successful acquisition: {displayTimestamp(board.lastAcquiredAt)} UTC</p>
      {board.acquisitionReason ? <p>Acquisition reason: <code>{board.acquisitionReason}</code></p> : null}
    </section>
    <div className="production-notice"><strong>{champion.databaseState !== "CONNECTED" ? "Production model status unavailable." : champion.data.availability === "NO_CHAMPION" ? "No Production champion is approved." : "An approved Production model is registered; this board shows Shadow evidence only."}</strong><span>Shadow evidence is observational. FEQ/BAQ floors do not guarantee actionability; PASS_DATA and PASS_MARKET are abstentions.</span></div>
    <nav className="weekly-day-links" aria-label="Days of this week">{board.days.map(day => <a key={day.date} href={`#day-${day.date}`}>{displayDate(day.date)}</a>)}</nav>
    {board.days.map(day => {
      const fixtures = board.fixtures.filter(item => londonDay(item.fixture.kickoffAt) === day.date);
      return <section key={day.date} id={`day-${day.date}`} className="weekly-day" aria-labelledby={`heading-${day.date}`}>
        <div className="section-heading"><h2 id={`heading-${day.date}`}>{displayDate(day.date)}</h2><span>{fixtures.length} persisted fixtures{!day.acquired ? " · provisional; acquisition incomplete" : " · date acquired"}</span></div>
        {fixtures.length ? fixtures.map(item => <WeeklyFixtureCard key={item.fixture.id} item={item} />) : <p className="weekly-empty">{day.acquired ? "No governed fixtures persisted for this acquired date." : "Fixture acquisition is incomplete. The fixture count for this date is unknown."}</p>}
      </section>;
    })}
  </div>;
}
