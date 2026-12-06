import "server-only";

import { githubApp, oauthRedirectUri } from "@/lib/config";

export const OAUTH_COOKIE = "pm_oauth";
const AUTHORIZE = "https://github.com/login/oauth/authorize";
const TOKEN = "https://github.com/login/oauth/access_token";

function base64url(bytes: Uint8Array): string {
  return Buffer.from(bytes).toString("base64url");
}

function random(): string {
  return base64url(crypto.getRandomValues(new Uint8Array(32)));
}

export interface Challenge {
  state: string;
  verifier: string;
  challenge: string;
}

// state: proves the answer comes back to the browser that asked (against forged
// callbacks). PKCE: proves the code is redeemed by whoever started the sign-in.
export async function newChallenge(): Promise<Challenge> {
  const verifier = random();
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return { state: random(), verifier, challenge: base64url(new Uint8Array(digest)) };
}

export function authorizeUrl(clientId: string, challenge: Challenge): string {
  // No scope: the app only learns who the person is, nothing about their repositories
  const query = new URLSearchParams({
    client_id: clientId,
    redirect_uri: oauthRedirectUri(),
    state: challenge.state,
    code_challenge: challenge.challenge,
    code_challenge_method: "S256",
    allow_signup: "false",
  });
  return `${AUTHORIZE}?${query}`;
}

export function packCookie(challenge: Challenge): string {
  return `${challenge.state}.${challenge.verifier}`;
}

// The two parts are base64url, so a "." can only be the separator
export function unpackCookie(value: string | undefined): { state: string; verifier: string } | null {
  const parts = value?.split(".") ?? [];
  return parts.length === 2 && parts[0] && parts[1]
    ? { state: parts[0], verifier: parts[1] }
    : null;
}

export function sameState(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

// Trades the one-time code for GitHub's access token. The token is handed to the
// API once and then dropped: it is never stored or sent to the browser.
export async function exchangeCode(code: string, verifier: string): Promise<string | null> {
  const app = githubApp();
  if (!app) return null;
  try {
    const response = await fetch(TOKEN, {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({
        client_id: app.clientId,
        client_secret: app.clientSecret,
        code,
        redirect_uri: oauthRedirectUri(),
        code_verifier: verifier,
      }),
      cache: "no-store",
    });
    if (!response.ok) return null;
    const data: unknown = await response.json();
    const token = (data as { access_token?: unknown } | null)?.access_token;
    return typeof token === "string" && token.length > 0 && token.length <= 255 ? token : null;
  } catch {
    return null;
  }
}
