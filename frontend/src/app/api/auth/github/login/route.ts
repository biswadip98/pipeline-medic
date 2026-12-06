import { NextResponse } from "next/server";

import { cookieSecure, dashboardUrl, githubApp } from "@/lib/config";
import { authorizeUrl, newChallenge, OAUTH_COOKIE, packCookie } from "@/lib/oauth";

export const dynamic = "force-dynamic";

// Starts "Sign in with GitHub": remember state + PKCE secret, then go to GitHub
export async function GET(): Promise<NextResponse> {
  const app = githubApp();
  if (!app) return NextResponse.redirect(dashboardUrl("/login?error=not_configured"));
  const challenge = await newChallenge();
  const response = NextResponse.redirect(authorizeUrl(app.clientId, challenge));
  response.cookies.set(OAUTH_COOKIE, packCookie(challenge), {
    httpOnly: true,
    // Lax, not Strict: the browser comes back from github.com, and Strict
    // cookies are not sent on a request that starts on another site
    sameSite: "lax",
    secure: cookieSecure(),
    path: "/api/auth/github",
    maxAge: 600,
  });
  return response;
}
