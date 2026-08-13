export const APP_TIME_ZONE = "Europe/London";

export function isoDateInLondon(value = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: APP_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(value);
}

export function displayDate(value: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: APP_TIME_ZONE,
    weekday: "short",
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(`${value}T12:00:00Z`));
}

export function displayTime(value: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: APP_TIME_ZONE,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));
}

export function displayTimestamp(value: string | null): string {
  if (!value) return "Not available";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: APP_TIME_ZONE,
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

export function formatPercent(value: number | null, digits = 1): string {
  return value === null ? "—" : `${(value * 100).toFixed(digits)}%`;
}

export function formatEdgePp(value: number | null, digits = 1): string {
  if (value === null) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(digits)} pp`;
}

export function formatEv(value: number | null, digits = 1): string {
  if (value === null) return "—";
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
}

export function formatDecimal(value: number | null, digits = 2): string {
  return value === null ? "—" : value.toFixed(digits);
}

export function formatQuota(value: number | null): string {
  return value === null ? "Unknown" : String(value);
}

const REASON_LABELS: Record<string, string> = {
  NO_PRODUCTION_CHAMPION: "Production model not promoted",
  LINEUP_EVIDENCE_REQUIRED: "Lineup evidence required",
  LINEUP_UNCERTAINTY_HIGH: "Lineup uncertainty is high",
  CONTEXT_EVIDENCE_REQUIRED: "Objective context evidence required",
  CONTEXT_INTEGRITY_FAILURE: "Context integrity check failed",
  CONTEXT_UNCERTAINTY_HIGH: "Context uncertainty is high",
  WH_NOT_CONFIRMED: "William Hill market not confirmed",
  MARKET_STALE: "William Hill quote is stale",
  MARKET_INCOMPLETE: "Market evidence is incomplete",
  MARKET_CONFLICTED: "Market evidence is conflicted",
  MARKET_MAPPING_UNRESOLVED: "Market identity is unresolved",
  MARKET_QUALITY_LOW: "Bookmaker evidence quality is too low",
  FEATURE_QUALITY_LOW: "Football evidence quality is too low",
  NO_POSITIVE_EDGE: "No positive model edge",
  EDGE_BELOW_POLICY: "Edge is below policy threshold",
  EV_BELOW_POLICY: "Expected value is below policy threshold",
  INSUFFICIENT_UNCERTAINTY_EVIDENCE: "Forecast uncertainty is not yet validated",
  ENRICHMENT_REQUIRED: "Further persisted evidence is required",
  PAID_OPERATION_BLOCKED: "Paid operation blocked",
  QUOTA_BLOCKED: "Provider reserve protects this request",
  FIXTURE_EXPIRED: "Fixture has expired",
  NO_DECISION_SNAPSHOT: "No decision snapshot",
  TEAM_HISTORY_UNAVAILABLE: "Required team history is not yet available",
  EARLY_WINDOW_NOT_OPEN: "Shadow forecast window has not opened",
  FEATURE_SNAPSHOT_UNAVAILABLE: "Football feature snapshot is unavailable",
  NO_COMPATIBLE_SHADOW_ARTIFACT: "No compatible shadow model route",
  FORECAST_NOT_CAPTURED: "Shadow forecast has not been captured",
  SHADOW_OBSERVATIONAL_ONLY: "Shadow opportunity is observational only",
};

export function reasonLabel(value: string | null): string {
  if (!value) return "No decision snapshot";
  return REASON_LABELS[value] ?? humanize(value);
}

export function resultLabel(goalsFor: number | null, goalsAgainst: number | null): string {
  if (goalsFor === null || goalsAgainst === null) return "—";
  return goalsFor > goalsAgainst ? "W" : goalsFor < goalsAgainst ? "L" : "D";
}

export function formatQuality(value: number | null, kind: "FEQ" | "BAQ"): string {
  if (value === null) return `${kind} unavailable`;
  const band =
    kind === "FEQ"
      ? value >= 85
        ? "Very high"
        : value >= 70
          ? "High"
          : value >= 55
            ? "Moderate"
            : value >= 40
              ? "Low"
              : "Very low"
      : value >= 85
        ? "Execution ready"
        : value >= 70
          ? "Good"
          : value >= 55
            ? "Watch only"
            : "Not actionable";
  return `${Math.round(value)} · ${band}`;
}

export function qualityLabel(value: number | null, kind: "FEQ" | "BAQ"): string {
  if (value === null) return "Unavailable";
  if (kind === "FEQ") {
    if (value >= 85) return "Very high";
    if (value >= 70) return "High";
    if (value >= 55) return "Moderate";
    if (value >= 40) return "Low";
    return "Very low";
  }
  if (value >= 85) return "Strong";
  if (value >= 70) return "Good";
  if (value >= 55) return "Watch only";
  return "Not actionable";
}

export function decisionLabel(value: string | null): string {
  if (!value || value === "NO_DECISION") return "Not assessed";
  const labels: Record<string, string> = {
    PASS_DATA: "Pass — evidence too weak",
    PASS_MARKET: "Pass — market evidence incomplete",
    PASS_NO_EDGE: "Pass — no qualifying disagreement",
    PASS_UNCERTAINTY: "Wait — uncertainty too high",
    WATCH: "Watch",
    CANDIDATE: "Candidate",
    ACTIONABLE: "Actionable",
  };
  return labels[value] ?? humanize(value);
}

export function probabilitySourceLabel(value: string | null): string {
  return value === "RAW" ? "Uncalibrated" : value === "CALIBRATED" ? "Calibrated" : "Unavailable";
}

export function evidenceRouteLabel(value: string | null): string {
  if (value === "MODEL_BASIC") return "Basic evidence route";
  if (value === "MODEL_DEGRADED") return "Limited evidence route";
  return humanize(value);
}

export function disagreementLabel(edgePp: number | null): string {
  if (edgePp === null) return "No comparison";
  const magnitude = Math.abs(edgePp);
  if (magnitude < 3) return "Close to market";
  if (magnitude < 8) return "Moderate disagreement";
  if (magnitude < 15) return "Clear disagreement";
  return "Large disagreement";
}

export function outcomeLabel(value: string | null): string {
  const labels: Record<string, string> = { HOME: "Home", DRAW: "Draw", AWAY: "Away" };
  return value ? labels[value] ?? humanize(value) : "Unavailable";
}

export function humanize(value: string | null): string {
  if (!value) return "Unavailable";
  return value.replaceAll("_", " ").toLowerCase().replace(/^./, (letter) => letter.toUpperCase());
}

export function shiftIsoDate(value: string, days: number): string {
  const date = new Date(`${value}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
