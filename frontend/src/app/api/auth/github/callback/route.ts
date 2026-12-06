import { NextResponse } from "next/server";
import { cookies } from "next/headers";

import { signInWithGitHub } from "@/lib/api";
import { dashboardUrl } from "@/lib/config";
import { exchangeCode, OAUTH_COOKIE, sameState, unpackCookie } from "@/lib/oauth";
import { saveToken } from "@/lib/session";

export const dynamic = "force-dynamic";

function fail(code: string): NextResponse {
  const response = NextResponse.redirect(dashboardUrl(`/login?error=${code}`));
  response.cookies.delete({ name: OAUTH_COOKIE, path: "/api/auth/github" });
  return response;
}

// The page that follows a cross-site redirect does not get the Strict session
// cookie, so the last hop is a page of our own that moves on by itself (D38)
function done(): Response {
  const html =
    '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=/"><title>Signing in</title><p>Signing in…</p>';
  return new Response(html, {
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
  });
}

export async function GET(request: Request): Promise<Response> {
  const query = new URL(request.url).searchParams;
  const store = await cookies();
  const saved = unpackCookie(store.get(OAUTH_COOKIE)?.value);
  const state = query.get("state");
  const code = query.get("code");

  if (query.get("error")) return fail("denied");
  // Checked before anything is exchanged: no saved state, or a different one, is a forged callback
  if (!saved || !state || !sameState(saved.state, state)) return fail("state");
  if (!code || code.length > 200) return fail("state");

  const accessToken = await exchangeCode(code, saved.verifier);
  if (!accessToken) return fail("github");

  // The API asks GitHub who this is. What the browser or this server believes does not count
  const result = await signInWithGitHub(accessToken);
  if (result.kind !== "ok") return fail(result.kind);

  await saveToken(result.sessionToken);
  store.delete({ name: OAUTH_COOKIE, path: "/api/auth/github" });
  return done();
}
