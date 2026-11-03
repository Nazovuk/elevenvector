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

export function displayDateRange(start: string, end: string): string {
  if (!start || !end) return "Date range unavailable";
  return `${displayDate(start)} → ${displayDate(end)}`;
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

export function nextCanonicalSchedule(value = new Date()): string {
  const next = new Date(value);
  next.setUTCSeconds(0, 0);
  if (next.getUTCMinutes() >= 23) next.setUTCHours(next.getUTCHours() + 1);
  next.setUTCMinutes(23);
  return next.toISOString();
}

export function formatPercent(value: number | null, digits = 1): string {
  return value === null ? "—" : `${(value * 100).toFixed(digits)}%`;
}

export function formatCoveragePercent(value: number | null): string {
  return value === null ? "No governed fixtures" : `${value.toFixed(value % 1 ? 1 : 0)}%`;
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
  NO_GOVERNED_FIXTURES: "No governed fixtures in this horizon",
  UNKNOWN_FRESHNESS: "Freshness is unknown",
  FRESHNESS_UNAVAILABLE: "Freshness metadata unavailable",
  INSUFFICIENT_SUPPORT: "Finite-support evidence is insufficient",
  FORECAST_UNAVAILABLE: "Forecast unavailable",
  MARKET_UNAVAILABLE: "Market evidence unavailable",
  DECISION_UNAVAILABLE: "Decision state unavailable",
  EVIDENCE_PENDING: "Evidence pending",
  OUTCOME_PENDING: "Outcome pending",
  STALE: "Persisted evidence is stale",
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
  TEAM_HISTORY_UNAVAILABLE_BOTH: "History unavailable · Both teams",
  TEAM_HISTORY_UNAVAILABLE_HOME: "History unavailable · Home team",
  TEAM_HISTORY_UNAVAILABLE_AWAY: "History unavailable · Away team",
  TEAM_HISTORY_INSUFFICIENT: "History insufficient",
  ARTIFACT_COMPETITION_SCOPE_INCOMPATIBLE: "Competition outside certified model scope",
  ARTIFACT_TEAM_SCOPE_INCOMPATIBLE: "Team outside certified model scope",
  FINITE_SUPPORT_COMPETITION_EXCLUDED: "Competition evidence insufficient",
  HISTORY_STATE_UNAVAILABLE: "History assessment unavailable",
  STAGE_WINDOW_CLOSED: "Pre-match window closed",
  TEAM_HISTORY_UNAVAILABLE: "Required team history is not yet available",
  EARLY_WINDOW_NOT_OPEN: "Shadow forecast window has not opened",
  FEATURE_SNAPSHOT_UNAVAILABLE: "Football feature snapshot is unavailable",
  NO_COMPATIBLE_SHADOW_ARTIFACT: "No compatible shadow model route",
  FORECAST_NOT_CAPTURED: "Shadow forecast has not been captured",
  PREDICTION_INCOMPATIBLE: "Prediction incompatible with decision policy",
  ARTIFACT_SCOPE_INCOMPATIBLE: "Fixture outside certified artifact scope",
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
        ? "Strong"
        : value >= 70
          ? "Good"
          : value >= 55
            ? "Fair"
            : "Weak";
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
  if (value >= 55) return "Fair";
  return "Weak";
}

export function qualityScore(value: number | null, kind: "FEQ" | "BAQ"): string {
  return value === null ? "Unavailable" : `${Math.round(value)} / 100 · ${qualityLabel(value, kind)}`;
}

export function decisionLabel(value: string | null): string {
  if (!value || value === "NO_DECISION") return "Not assessed";
  const labels: Record<string, string> = {
    PASS_DATA: "Pass · Football evidence insufficient",
    PASS_MARKET: "Pass · Market evidence insufficient",
    PASS_NO_EDGE: "Pass · No meaningful disagreement",
    PASS_UNCERTAINTY: "Pass · Model uncertainty not validated",
    WATCH: "Watch",
    CANDIDATE: "Candidate",
    ACTIONABLE: "Actionable",
  };
  return labels[value] ?? humanize(value);
}

export function decisionHeading(value: string | null): string {
  if (value?.startsWith("PASS")) return "PASS";
  if (value === "WATCH") return "WATCH";
  if (value === "CANDIDATE") return "CANDIDATE";
  if (value === "ACTIONABLE") return "ACTIONABLE";
  return "NOT ASSESSED";
}

export function decisionDetail(value: string | null): string {
  const labels: Record<string, string> = {
    PASS_DATA: "Football evidence insufficient",
    PASS_MARKET: "Market evidence insufficient",
    PASS_NO_EDGE: "No meaningful disagreement",
    PASS_UNCERTAINTY: "Model uncertainty not validated",
    WATCH: "Monitor for stronger evidence",
    CANDIDATE: "Meets current candidate semantics",
    ACTIONABLE: "Production policy gates passed",
  };
  return labels[value ?? ""] ?? "No decision snapshot";
}

export function decisionReadinessLabel(value: string | null): string {
  if (value?.startsWith("PASS") || !value || value === "NO_DECISION") return "Not decision-ready";
  if (value === "WATCH") return "Monitor";
  if (value === "CANDIDATE") return "Candidate only";
  return value === "ACTIONABLE" ? "Decision-ready" : "Not decision-ready";
}

export function decisionReasonSentence(args: {
  decisionState: string | null;
  edgePp: number | null;
  feq: number | null;
  baq: number | null;
  forecastUnavailableReason?: string | null;
}): string {
  const { decisionState, edgePp, feq, baq, forecastUnavailableReason } = args;
  if (forecastUnavailableReason) return `Forecast unavailable because ${reasonLabel(forecastUnavailableReason).toLowerCase()}.`;
  const magnitude = disagreementLabel(edgePp);
  if (decisionState === "PASS_DATA") {
    if (edgePp !== null && Math.abs(edgePp) < 3) return `Model is close to William Hill; football evidence is ${qualityLabel(feq, "FEQ").toLowerCase()}.`;
    if (edgePp !== null) return `${magnitude}, but football evidence is ${qualityLabel(feq, "FEQ").toLowerCase()}.`;
    return "Football evidence is insufficient for a decision.";
  }
  if (decisionState === "PASS_MARKET") return `${magnitude}; market evidence is ${qualityLabel(baq, "BAQ").toLowerCase()}.`;
  if (decisionState === "PASS_NO_EDGE") return "Model is close to William Hill; no qualifying disagreement.";
  if (decisionState === "PASS_UNCERTAINTY") return "The discrepancy is observational because forecast uncertainty is not validated.";
  if (decisionState === "WATCH") return `${magnitude}; monitor for stronger or fresher evidence.`;
  if (decisionState === "CANDIDATE") return `${magnitude}; current persisted policy marks this as a candidate.`;
  return "No persisted decision assessment is available.";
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
