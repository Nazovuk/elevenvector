import Link from "next/link";
import type { Route } from "next";
import type { ReactNode } from "react";

import { Badge } from "@/components/badge";
import { displayTime, formatEdgePp, formatEv, formatPercent, formatQuality, humanize, qualityLabel, qualityScore, reasonLabel } from "@/lib/format";
import type { DailyFixture, DatabaseState } from "@/lib/types";
import type { ProductMode } from "@/lib/filters";

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow: string; title: string; description: string; actions?: ReactNode }) {
  return <div className="page-header"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="page-description">{description}</p></div>{actions ? <div className="page-actions">{actions}</div> : null}</div>;
}

export function EmptyState({ title, body, databaseState, children }: { title: string; body: string; databaseState?: DatabaseState; children?: ReactNode }) {
  return <section className="empty-state"><div className="empty-symbol" aria-hidden="true"><span /></div><div><p className="eyebrow">Persisted state</p><h2>{title}</h2><p>{body}</p>{databaseState ? <div className="empty-meta"><Badge value={databaseState} />{databaseState === "NOT_CONFIGURED" ? <span>Set server-only DATABASE_URL to connect a hosted or local PostgreSQL database.</span> : null}</div> : null}{children}</div></section>;
}

export function Section({ title, meta, children, className = "" }: { title: string; meta?: string; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}><div className="section-heading"><h2>{title}</h2>{meta ? <span>{meta}</span> : null}</div>{children}</section>;
}

export function Disclosure({ title, meta, children }: { title: string; meta?: string; children: ReactNode }) {
  return <details className="panel disclosure"><summary><span>{title}</span>{meta ? <small>{meta}</small> : null}</summary>{children}</details>;
}

export function Metric({ label, value, detail, tone = "default" }: { label: string; value: ReactNode; detail?: string; tone?: "default" | "quiet" | "good" }) {
  return <div className={`metric metric-${tone}`}><span className="metric-label">{label}</span><strong>{value}</strong>{detail ? <small>{detail}</small> : null}</div>;
}

export function ProductModeControl({ mode, preserve = {} }: { mode: ProductMode; preserve?: Record<string,string|undefined> }) {
  const href = (value: "PRODUCTION" | "SHADOW"): Route => {
    const query = new URLSearchParams();
    if (value === "SHADOW") query.set("mode", value);
    for (const [key, item] of Object.entries(preserve)) if (item) query.set(key, item);
    return `?${query.toString()}` as Route;
  };
  return <div className="product-mode-control" aria-label="Product mode"><span>Product mode</span><Link href={href("PRODUCTION")} className={mode === "PRODUCTION" ? "active" : ""}>Production</Link><Link href={href("SHADOW")} className={mode === "SHADOW" ? "active" : ""}>Shadow</Link></div>;
}

export function FixtureRow({ fixture, mode = "PRODUCTION" }: { fixture: DailyFixture; mode?: ProductMode }) {
  const reason = fixture.reasonCodes[0] ?? fixture.forecastUnavailableReason ?? (fixture.decisionState === "WATCH" ? "NO_PRODUCTION_CHAMPION" : "NO_DECISION_SNAPSHOT");
  const oneXTwo = fixture.probabilities?.ONE_X_TWO;
  const opportunity = fixture.largestDisagreement;
  return <Link className="fixture-row" href={`/matches/${fixture.id}?mode=${mode}`}><time dateTime={fixture.kickoffAt}>{displayTime(fixture.kickoffAt)}</time><div className="fixture-identity"><span className="competition-label">{fixture.competition}</span><strong>{fixture.homeTeam}<i>vs</i>{fixture.awayTeam}</strong></div><div className="fixture-stage"><span>{fixture.predictionStage ? `${humanize(fixture.predictionStage)} · ${humanize(fixture.probabilitySource)}` : `No ${mode.toLowerCase()} forecast`}</span><small>{oneXTwo ? `H ${formatPercent(oneXTwo.home,0)} · D ${formatPercent(oneXTwo.draw,0)} · A ${formatPercent(oneXTwo.away,0)}` : fixture.dataClass ? humanize(fixture.dataClass) : "Forecast unavailable"}</small></div><div className="fixture-quality"><span>{formatQuality(fixture.feq, "FEQ")}</span><small>{formatQuality(fixture.baq, "BAQ")}</small></div><div className="fixture-states"><Badge value={fixture.whState} /><Badge value={fixture.decisionState} /><Badge value={fixture.xiState} /><Badge value={fixture.contextState} /></div><div className="fixture-reason"><span>{opportunity ? `${formatEdgePp(opportunity.edgePp)} · EV ${formatEv(opportunity.expectedValue)}` : reasonLabel(reason)}</span><b aria-hidden="true">↗</b></div></Link>;
}

export function QualityBar({ label, value, kind }: { label: string; value: number | null; kind: "FEQ" | "BAQ" }) {
  const normalized = value === null ? 0 : Math.max(0, Math.min(100, value));
  return <div className="quality-block"><div><span>{label}</span><strong>{qualityScore(value, kind)}</strong></div><div className={`quality-track quality-${kind.toLowerCase()}`} role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={normalized} aria-valuetext={value === null ? "Unavailable" : undefined}><i style={{ width: `${normalized}%` }} /></div></div>;
}

export function CompactEvidenceMeter({ label, value, kind }: { label: string; value: number | null; kind: "FEQ" | "BAQ" }) {
  const normalized = value === null ? 0 : Math.max(0, Math.min(100, value));
  return <div className="compact-evidence-meter">
    <span>{label}</span>
    <strong>{value === null ? "—" : Math.round(value)} <small>{qualityLabel(value, kind)}</small></strong>
    <i className={`quality-track quality-${kind.toLowerCase()}`} role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={normalized} aria-valuetext={value === null ? "Unavailable" : undefined}><b style={{ width: `${normalized}%` }} /></i>
  </div>;
}
