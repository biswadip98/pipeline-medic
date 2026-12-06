import { describe, expect, it } from "vitest";

import nextConfig from "../../next.config";

const EVENTS = "/incidents/11111111-1111-4111-8111-111111111111/events";

async function headersFor(path: string): Promise<string[]> {
  const rules = (await nextConfig.headers?.()) ?? [];
  return rules
    // Same shape as the regex Next builds from these sources (checked on a real build)
    .filter((rule) => new RegExp(`^${rule.source}$`).test(path))
    .flatMap((rule) => rule.headers.map((header) => header.key));
}

describe("response headers", () => {
  it("sets no-store on pages and the sign-in routes", async () => {
    expect(await headersFor("/login")).toContain("Cache-Control");
    expect(await headersFor("/api/auth/github/callback")).toContain("Cache-Control");
  });

  it("leaves the event stream's own Cache-Control alone, but keeps the security headers", async () => {
    const keys = await headersFor(EVENTS);
    expect(keys).not.toContain("Cache-Control");
    expect(keys).toEqual(expect.arrayContaining(["X-Frame-Options", "X-Content-Type-Options"]));
  });

  it("sets nothing on built files", async () => {
    expect(await headersFor("/_next/static/a.js")).toEqual([]);
  });
});
