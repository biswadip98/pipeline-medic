// Fixed to UTC so that the same time reads the same everywhere
const TIME = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "UTC",
});

export function formatTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : `${TIME.format(date)} UTC`;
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
