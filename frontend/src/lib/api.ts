import "server-only";

import { cache } from "react";
import { notFound, redirect } from "next/navigation";

import { apiUrl } from "@/lib/config";
import { readToken } from "@/lib/session";
import type { Me } from "@/lib/types";

export class ApiError extends Error {
  constructor(
    readonly kind: "unreachable" | "failed",
    readonly status = 0,
  ) {
    super(kind);
  }
}

async function send(
  path: string,
  token: string,
  body?: unknown,
  method: "GET" | "POST" | "DELETE" = body === undefined ? "GET" : "POST",
): Promise<Response> {
  try {
    return await fetch(`${apiUrl()}${path}`, {
      method,
      headers:
        body === undefined
          ? { Authorization: `Bearer ${token}` }
          : { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError("unreachable");
  }
}

// Used on the login page: is this token accepted?
export async function checkToken(
  token: string,
): Promise<"ok" | "invalid" | "unreachable" | "error"> {
  try {
    const response = await send("/incidents?limit=1", token);
    if (response.ok) return "ok";
    return response.status === 401 ? "invalid" : "error";
  } catch {
    return "unreachable";
  }
}

export type GitHubSignIn =
  | { kind: "ok"; sessionToken: string }
  | { kind: "refused" | "invalid" | "unreachable" | "failed" };

// Hands GitHub's access token to the API, which checks it with GitHub itself.
// No Authorization header: nobody is signed in yet.
export async function signInWithGitHub(accessToken: string): Promise<GitHubSignIn> {
  try {
    const response = await fetch(`${apiUrl()}/auth/github`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ access_token: accessToken }),
      cache: "no-store",
    });
    if (response.status === 403) return { kind: "refused" };
    if (response.status === 401) return { kind: "invalid" };
    if (response.status !== 201) return { kind: "failed" };
    const data = (await response.json()) as { session_token?: unknown };
    return typeof data.session_token === "string"
      ? { kind: "ok", sessionToken: data.session_token }
      : { kind: "failed" };
  } catch {
    return { kind: "unreachable" };
  }
}

// Ends the session on the server as well, so a copied cookie stops working
export async function signOutOnServer(token: string): Promise<void> {
  try {
    await fetch(`${apiUrl()}/auth/logout`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
  } catch {
    // The cookie is deleted anyway; the session still ends by itself after 8 hours
  }
}

// The only way pages read the API. The token comes from the cookie, on the server.
export async function apiGet<T>(path: string): Promise<T> {
  const token = await readToken();
  if (!token) redirect("/login");
  const response = await send(path, token);
  if (response.status === 401) redirect("/login?expired=1");
  if (response.status === 404 || response.status === 422) notFound();
  if (!response.ok) throw new ApiError("failed", response.status);
  return (await response.json()) as T;
}

// Who is signed in. Used only to hide buttons: the API checks the role again
// Who is signed in. Used only to hide buttons: the API checks the role again
export const getMe = cache(() => apiGet<Me>("/me"));

// For the header: a missing or expired session gives null, never a redirect
// (the login page shows the header too)
export const peekMe = cache(async (): Promise<Me | null> => {
  const token = await readToken();
  if (!token) return null;
  try {
    const response = await send("/me", token);
    return response.ok ? ((await response.json()) as Me) : null;
  } catch {
    return null;
  }
});

export interface PostResult {
  status: number;
  data: unknown;
}

// For server actions. The caller decides what to show; a missing token or an
// expired one sends the person to the login page.
export async function apiPost(path: string, body: unknown): Promise<PostResult> {
  const token = await readToken();
  if (!token) redirect("/login");
  let response: Response;
  try {
    response = await send(path, token, body);
  } catch {
    return { status: 0, data: null };
  }
  if (response.status === 401) redirect("/login?expired=1");
  const data: unknown = await response.json().catch(() => null);
  return { status: response.status, data };
}

// For server actions that only look: same rules as apiPost, but a GET.
export async function apiLook(path: string): Promise<PostResult> {
  const token = await readToken();
  if (!token) redirect("/login");
  let response: Response;
  try {
    response = await send(path, token);
  } catch {
    return { status: 0, data: null };
  }
  if (response.status === 401) redirect("/login?expired=1");
  const data: unknown = await response.json().catch(() => null);
  return { status: response.status, data };
}

// For server actions that delete. Same rules as apiPost.
export async function apiDelete(path: string): Promise<PostResult> {
  const token = await readToken();
  if (!token) redirect("/login");
  let response: Response;
  try {
    response = await send(path, token, undefined, "DELETE");
  } catch {
    return { status: 0, data: null };
  }
  if (response.status === 401) redirect("/login?expired=1");
  const data: unknown = await response.json().catch(() => null);
  return { status: response.status, data };
}
