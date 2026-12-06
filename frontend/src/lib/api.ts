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

async function send(path: string, token: string, body?: unknown): Promise<Response> {
  try {
    return await fetch(`${apiUrl()}${path}`, {
      method: body === undefined ? "GET" : "POST",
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
export const getMe = cache(() => apiGet<Me>("/me"));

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
