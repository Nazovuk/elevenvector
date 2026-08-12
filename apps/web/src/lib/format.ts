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

export function humanize(value: string | null): string {
  if (!value) return "Unavailable";
  return value.replaceAll("_", " ").toLowerCase().replace(/^./, (letter) => letter.toUpperCase());
}

export function shiftIsoDate(value: string, days: number): string {
  const date = new Date(`${value}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
