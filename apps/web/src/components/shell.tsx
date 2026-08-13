import Link from "next/link";
import type { Route } from "next";
import type { ReactNode } from "react";

import { Badge } from "@/components/badge";
import { displayDate, isoDateInLondon } from "@/lib/format";
import type { SystemStatus } from "@/lib/types";

const navigation = [
  ["Today", "/"],
  ["Top", "/top"],
  ["Decisions", "/decisions"],
  ["Markets", "/markets"],
  ["Performance", "/performance"],
  ["Cost / Quota", "/cost"],
  ["System", "/system"],
] as const;

export function ProductShell({ children, system }: { children: ReactNode; system: SystemStatus }) {
  const today = isoDateInLondon();
  const championAvailable = system.champion.availability === "CHAMPION_AVAILABLE";
  return <div className="product-shell"><header className="topbar"><Link href="/" className="wordmark" aria-label="ElevenVector home"><span className="brand-mark"><i /><i /><i /></span><span>Eleven<span>Vector</span></span></Link><nav aria-label="Primary navigation">{navigation.map(([label, href]) => <Link href={href as Route} key={href}>{label}</Link>)}</nav><div className="header-status"><div><span>Default mode</span><strong>Production</strong></div><div className="header-date"><span>London</span><strong>{displayDate(today)}</strong></div></div></header><div className="system-ribbon"><div><Badge value="PRODUCTION_GATE" /><span className="ribbon-separator" /><span className="champion-copy"><i className="status-dot" />{championAvailable ? "Production Champion Available" : "No Production Champion"} <small>{system.champion.reason}</small></span></div><div><span className="connection-state"><i className={`status-dot status-${system.databaseState.toLowerCase()}`} />Database {system.databaseState === "CONNECTED" ? "connected" : system.databaseState === "NOT_CONFIGURED" ? "not connected" : "unavailable"}</span><span className="ribbon-separator" /><span className="paid-block">Paid operations blocked</span></div></div><main>{children}</main><footer><span>ElevenVector internal intelligence</span><span>Read-only persisted evidence · Europe/London</span></footer></div>;
}
