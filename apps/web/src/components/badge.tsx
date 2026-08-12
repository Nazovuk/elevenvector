import { humanize } from "@/lib/format";

function tone(value: string): string {
  if (["ACTIONABLE", "FRESH", "CONNECTED", "WH_CONFIRMED", "CHAMPION_AVAILABLE", "OK"].includes(value)) return "positive";
  if (["WATCH", "CANDIDATE", "AGING", "SHADOW", "RESEARCH", "RESERVE_PRESSURE"].includes(value)) return "attention";
  if (["UNAVAILABLE", "STALE", "CONFLICTED", "BLOCKED", "PASS_MARKET", "PASS_DATA"].some((part) => value.includes(part))) return "muted";
  return "neutral";
}

export function Badge({ value, label }: { value: string; label?: string }) {
  return <span className={`badge badge-${tone(value)}`}>{label ?? humanize(value)}</span>;
}
