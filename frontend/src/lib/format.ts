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
