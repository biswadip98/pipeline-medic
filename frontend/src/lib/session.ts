import "server-only";

import { cookies } from "next/headers";

import { cookieSecure } from "@/lib/config";

export const TOKEN_COOKIE = "pm_token";
const EIGHT_HOURS = 8 * 60 * 60;

// The token (a GitHub-login session or a dev API token) lives only in this cookie. httpOnly: page scripts cannot read it.
// sameSite strict: other sites cannot make the browser send it.
export async function saveToken(token: string): Promise<void> {
  const store = await cookies();
  store.set(TOKEN_COOKIE, token, {
    httpOnly: true,
    sameSite: "strict",
    secure: cookieSecure(),
    path: "/",
    maxAge: EIGHT_HOURS,
  });
}

export async function readToken(): Promise<string | null> {
  const store = await cookies();
  return store.get(TOKEN_COOKIE)?.value ?? null;
}

export async function clearToken(): Promise<void> {
  const store = await cookies();
  store.delete(TOKEN_COOKIE);
}
