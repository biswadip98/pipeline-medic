import "server-only";

// Server only (D33): the browser never learns this address, so the name has no public prefix.
export function apiUrl(): string {
  return (process.env.MEDIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

// Set to "true" when the dashboard is served over HTTPS
export function cookieSecure(): boolean {
  return process.env.COOKIE_SECURE === "true";
}
