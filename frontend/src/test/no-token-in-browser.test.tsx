// D33: the token lives in an httpOnly cookie and is used only on the server.
// Three checks: the source, the login action, and the HTML the pages produce.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DETAIL, FAKE_TOKEN, SUMMARY } from "@/test/fixtures";

const cookieStore = vi.hoisted(() => ({
  values: new Map<string, string>(),
  set: vi.fn(),
  delete: vi.fn(),
}));

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => {
      const value = cookieStore.values.get(name);
      return value === undefined ? undefined : { name, value };
    },
    set: cookieStore.set,
    delete: cookieStore.delete,
  }),
}));

vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`NEXT_REDIRECT ${url}`);
  },
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
  // Only used by client components, which do not run when rendering to a string
  useRouter: () => ({ refresh: () => {} }),
}));

const SRC = join(__dirname, "..");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "test" ? [] : sourceFiles(path);
    return /\.(ts|tsx)$/.test(name) && !/\.test\./.test(name) ? [path] : [];
  });
}

const SERVER_ONLY_MODULES = ["@/lib/session", "@/lib/api", "@/lib/config"];

describe("the source", () => {
  const files = sourceFiles(SRC).map((path) => ({
    path,
    text: readFileSync(path, "utf8"),
  }));

  it("has no NEXT_PUBLIC_ variable: those are copied into browser code", () => {
    expect(files.filter((f) => f.text.includes("NEXT_PUBLIC_")).map((f) => f.path)).toEqual([]);
  });

  it("never lets a client component import the modules that hold the token", () => {
    const clients = files.filter((f) => /^\s*["']use client["']/.test(f.text));
    expect(clients.length).toBeGreaterThan(0);
    for (const client of clients) {
      for (const name of SERVER_ONLY_MODULES) {
        expect(client.text, `${client.path} imports ${name}`).not.toContain(name);
      }
      expect(client.text).not.toContain("process.env");
      expect(client.text).not.toContain("pm_token");
    }
  });

  it("marks the modules that hold the token as server only", () => {
    for (const name of ["session", "api", "config"]) {
      const file = files.find((f) => f.path.endsWith(`lib/${name}.ts`));
      expect(file?.text).toContain('import "server-only"');
    }
  });

  it("sets the cookie httpOnly and sameSite strict", () => {
    const session = files.find((f) => f.path.endsWith("lib/session.ts"));
    expect(session?.text).toContain("httpOnly: true");
    expect(session?.text).toContain('sameSite: "strict"');
  });
});

describe("login", () => {
  beforeEach(() => {
    vi.stubEnv("DEV_TOKEN_LOGIN", "true");
    cookieStore.values.clear();
    cookieStore.set.mockClear();
    vi.restoreAllMocks();
  });

  function form(token: string): FormData {
    const data = new FormData();
    data.set("token", token);
    return data;
  }

  it("keeps an accepted token only in an httpOnly strict cookie, then redirects", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("[]", { status: 200 }),
    );
    const { login } = await import("@/app/actions");
    await expect(login({ error: null }, form(FAKE_TOKEN))).rejects.toThrow("NEXT_REDIRECT /");
    expect(cookieStore.set).toHaveBeenCalledTimes(1);
    const [name, value, options] = cookieStore.set.mock.calls[0];
    expect(name).toBe("pm_token");
    expect(value).toBe(FAKE_TOKEN);
    expect(options).toMatchObject({ httpOnly: true, sameSite: "strict", path: "/" });
    // The server, not the browser, asked the API
    expect(fetchMock.mock.calls[0][0]).toMatch(/^http:\/\/127\.0\.0\.1:8000\//);
  });

  it("stores nothing and does not echo the token when the token is refused", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 401 }));
    const { login } = await import("@/app/actions");
    const state = await login({ error: null }, form(FAKE_TOKEN));
    expect(cookieStore.set).not.toHaveBeenCalled();
    expect(state.error).toMatch(/not accepted/);
    expect(JSON.stringify(state)).not.toContain(FAKE_TOKEN);
  });

  it("says so when the API is down, without storing anything", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    const { login } = await import("@/app/actions");
    const state = await login({ error: null }, form(FAKE_TOKEN));
    expect(cookieStore.set).not.toHaveBeenCalled();
    expect(state.error).toMatch(/Cannot reach the API/);
  });
});

describe("the pages", () => {
  beforeEach(() => {
    cookieStore.values.clear();
    cookieStore.values.set("pm_token", FAKE_TOKEN);
    vi.restoreAllMocks();
  });

  let role = "viewer";

  function api() {
    return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const body = url.endsWith("/me")
        ? { name: "bagha", role }
        : url.includes("/audit")
        ? [{ id: 1, time: "2026-12-05T05:36:07Z", actor: "bagha", action: "incident.created", details: {} }]
        : url.includes("/incidents/")
          ? DETAIL
          : [SUMMARY];
      return new Response(JSON.stringify(body), { status: 200 });
    });
  }

  it("send the token to the API from the server, and not into the HTML", async () => {
    const fetchMock = api();
    const { default: IncidentsPage } = await import("@/app/page");
    const { default: IncidentPage } = await import("@/app/incidents/[id]/page");
    const list = renderToStaticMarkup(await IncidentsPage());
    const detail = renderToStaticMarkup(
      await IncidentPage({ params: Promise.resolve({ id: SUMMARY.id }) }),
    );
    expect(list).toContain("PR #13");
    expect(detail).toContain("ORDER_CURRENCY is not set in CI.");
    for (const html of [list, detail]) {
      expect(html).not.toContain(FAKE_TOKEN);
      expect(html).not.toContain("pm_token");
      expect(html).not.toContain("127.0.0.1:8000");
    }
    const headers = fetchMock.mock.calls.map((call) => call[1]?.headers);
    expect(headers.length).toBeGreaterThan(0);
    for (const sent of headers) {
      expect(sent).toEqual({ Authorization: `Bearer ${FAKE_TOKEN}` });
    }
  });

  it("show the reason once: the header repeats it only when it differs", async () => {
    const detail = { ...DETAIL, reason: DETAIL.proposals[0].proposal?.reason ?? "" };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const body = url.endsWith("/me")
        ? { name: "bagha", role }
        : url.includes("/audit")
          ? []
          : detail;
      return new Response(JSON.stringify(body), { status: 200 });
    });
    const { default: IncidentPage } = await import("@/app/incidents/[id]/page");
    const html = renderToStaticMarkup(
      await IncidentPage({ params: Promise.resolve({ id: SUMMARY.id }) }),
    );
    expect(html.split("Read it with a default.").length - 1).toBe(1);
  });

  it.each([
    ["viewer", false, false],
    ["investigator", true, false],
    ["approver", true, true],
    ["admin", true, false],
  ])("show %s the report form: %s, the decision buttons: %s", async (who, report, decide) => {
    role = who;
    const proposed = {
      ...DETAIL,
      status: "proposed",
      proposals: [{ ...DETAIL.proposals[0], status: "proposed" }],
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const body = url.endsWith("/me")
        ? { name: "x", role }
        : url.includes("/audit")
          ? []
          : url.includes("/incidents/")
            ? proposed
            : [SUMMARY];
      return new Response(JSON.stringify(body), { status: 200 });
    });
    const { default: IncidentsPage } = await import("@/app/page");
    const { default: IncidentPage } = await import("@/app/incidents/[id]/page");
    const list = renderToStaticMarkup(await IncidentsPage());
    const detail = renderToStaticMarkup(
      await IncidentPage({ params: Promise.resolve({ id: SUMMARY.id }) }),
    );
    expect(list.includes("Report Incident")).toBe(report);
    expect(detail.includes("Approve This Change")).toBe(decide);
    role = "viewer";
  });

  it("send a visitor without a cookie to the login page and never call the API", async () => {
    cookieStore.values.clear();
    const fetchMock = api();
    const { default: IncidentsPage } = await import("@/app/page");
    await expect(IncidentsPage()).rejects.toThrow("NEXT_REDIRECT /login");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
