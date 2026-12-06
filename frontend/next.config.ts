import { readFileSync } from "node:fs";
import { parseEnv } from "node:util";

import type { NextConfig } from "next";

// The settings live in the one .env at the repo root. Only these names are
// copied, so the dashboard never sees the model or GitHub App keys.
const WANTED = [
  "MEDIC_API_URL",
  "COOKIE_SECURE",
  "DEV_TOKEN_LOGIN",
  "GITHUB_OAUTH_CLIENT_ID",
  "GITHUB_OAUTH_CLIENT_SECRET",
  "GITHUB_OAUTH_REDIRECT_URI",
];
try {
  const file = parseEnv(readFileSync(new URL("../.env", import.meta.url), "utf8"));
  for (const name of WANTED) {
    if (file[name] && process.env[name] === undefined) process.env[name] = file[name];
  }
} catch {
  // No .env: the defaults apply
}

const nextConfig: NextConfig = {
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"] },
    },
  },
  async headers() {
    return [
      {
        // Not for /_next/: built files are named by content and may be cached
        source: "/((?!_next/).*)",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
      {
        // Not for the event stream: it sets its own Cache-Control, and a second
        // no-store would be sent beside it
        source: "/((?!_next/|incidents/[^/]+/events$).*)",
        headers: [{ key: "Cache-Control", value: "no-store" }],
      },
    ];
  },
};

export default nextConfig;
