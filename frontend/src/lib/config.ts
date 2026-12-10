import "server-only";

// Server only (D33): the browser never learns this address, so the name has no public prefix.
export function apiUrl(): string {
  return (process.env.MEDIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

// Set to "true" when the dashboard is served over HTTPS
export function cookieSecure(): boolean {
  return process.env.COOKIE_SECURE === "true";
}

// Pasting an API token is for development and the four-eyes demo (one GitHub
// account, two people). Off unless this is exactly "true" (D39)
export function devTokenLogin(): boolean {
  return process.env.DEV_TOKEN_LOGIN === "true";
}

const DEFAULT_REDIRECT = "http://127.0.0.1:3000/api/auth/github/callback";

// Fixed in settings, never taken from the request's Host header, so a forged
// header cannot send a person (or a code) somewhere else
export function oauthRedirectUri(): string {
  return process.env.GITHUB_OAUTH_REDIRECT_URI || DEFAULT_REDIRECT;
}

export function dashboardUrl(path: string): URL {
  return new URL(path, oauthRedirectUri());
}

export interface OAuthApp {
  clientId: string;
  clientSecret: string;
}

// null when GitHub sign-in is not set up: the button then says so instead of failing later
export function githubApp(): OAuthApp | null {
  const clientId = process.env.GITHUB_OAUTH_CLIENT_ID;
  const clientSecret = process.env.GITHUB_OAUTH_CLIENT_SECRET;
  return clientId && clientSecret ? { clientId, clientSecret } : null;
}

// Phoenix (trace viewer) runs on this machine only (D51). Server only, like the API address
export function phoenixUrl(): string {
  return (process.env.PHOENIX_URL ?? "http://127.0.0.1:6006").replace(/\/+$/, "");
}
