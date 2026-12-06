import "server-only";

import { notFound, redirect } from "next/navigation";

import { apiUrl } from "@/lib/config";
import { readToken } from "@/lib/session";

export class ApiError extends Error {
  constructor(
    readonly kind: "unreachable" | "failed",
    readonly status = 0,
  ) {
    super(kind);
  }
}

async function send(path: string, token: string): Promise<Response> {
  try {
    return await fetch(`${apiUrl()}${path}`, {
      headers: { Authorization: `Bearer ${token}` },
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
