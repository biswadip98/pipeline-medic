const OPTIONS: Intl.DateTimeFormatOptions = {
  dateStyle: "medium",
  timeStyle: "medium",
};

function parse(iso: string): Date | null {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

// The server cannot know the visitor's time zone, so it writes UTC
export function formatUtc(iso: string): string {
  const date = parse(iso);
  if (!date) return iso;
  return `${new Intl.DateTimeFormat("en-GB", { ...OPTIONS, timeZone: "UTC" }).format(date)} UTC`;
}

// In the browser: the visitor's own time zone, with its short name
export function formatLocal(iso: string): string {
  const date = parse(iso);
  if (!date) return iso;
  const zone = new Intl.DateTimeFormat("en-GB", { timeZoneName: "short" })
    .formatToParts(date)
    .find((part) => part.type === "timeZoneName")?.value;
  return `${new Intl.DateTimeFormat("en-GB", OPTIONS).format(date)} ${zone ?? ""}`.trim();
}

export function shortHash(value: string | null | undefined): string {
  return value ? value.slice(0, 8) : "–";
}

// Links from API data are only followed when they point at GitHub
export function githubUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "github.com"
      ? url.href
      : null;
  } catch {
    return null;
  }
}

export function percent(value: number): string {
  return new Intl.NumberFormat("en-GB", { style: "percent" }).format(value);
}

// 725 -> "12m 5s". Two parts at most, so a number stays readable at a glance
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "–";
  const total = Math.max(0, Math.round(seconds));
  if (total < 60) return `${total}s`;
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  return `${minutes}m ${rest}s`;
}

export function formatMillis(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function formatCount(value: number): string {
  return new Intl.NumberFormat("en-GB").format(value);
}

// A ratio as a percentage; null (nothing to divide) is a dash, not 0%
export function formatRate(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${(value * 100).toFixed(0)}%`;
}

// Free is $0.00; "unpriced" means the price table has no entry for the model
export function formatCost(usd: number | null, unpriced = 0): string {
  if (usd === null) return unpriced > 0 ? "unpriced" : "–";
  const text = usd === 0 ? "$0.00" : usd < 0.01 ? `$${usd.toFixed(4)}` : `$${usd.toFixed(2)}`;
  return unpriced > 0 ? `${text} + ${unpriced} unpriced` : text;
}

// Link to one trace in Phoenix. Null without a valid trace id (32 hex characters),
// so nothing odd from the database ends up in a URL
export function traceUrl(base: string, traceId: string | null | undefined): string | null {
  if (!traceId || !/^[0-9a-f]{32}$/.test(traceId)) return null;
  return `${base}/redirects/traces/${traceId}`;
}
