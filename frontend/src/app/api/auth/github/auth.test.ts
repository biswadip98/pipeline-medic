import { beforeEach, describe, expect, it, vi } from "vitest";

const jar = vi.hoisted(() => ({
  values: {} as Record<string, string>,
  set: vi.fn(),
  deleted: [] as unknown[],
}));

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name in jar.values ? { name, value: jar.values[name] } : undefined),
    set: jar.set,
    delete: (arg: unknown) => jar.deleted.push(arg),
  }),
}));

const SESSION = "pms_" + "s".repeat(40);
const GITHUB_TOKEN = "gho_" + "g".repeat(36);

function setEnv(on: boolean) {
  vi.stubEnv("GITHUB_OAUTH_CLIENT_ID", on ? "client-id-1" : "");
  vi.stubEnv("GITHUB_OAUTH_CLIENT_SECRET", on ? "client-secret-1" : "");
}

beforeEach(() => {
  vi.restoreAllMocks();
  jar.values = {};
  jar.set.mockClear();
  jar.deleted = [];
  setEnv(true);
});

async function start() {
  const { GET } = await import("./login/route");
  return GET();
}

describe("starting the sign-in", () => {
  it("goes to GitHub with state, PKCE (S256) and no scope, and keeps the secrets in a cookie", async () => {
    const response = await start();
    const url = new URL(response.headers.get("location") ?? "");
    expect(url.origin + url.pathname).toBe("https://github.com/login/oauth/authorize");
    const query = url.searchParams;
    expect(query.get("client_id")).toBe("client-id-1");
    expect(query.get("redirect_uri")).toBe("http://127.0.0.1:3000/api/auth/github/callback");
    expect(query.get("code_challenge_method")).toBe("S256");
    expect(query.has("scope")).toBe(false);
    expect(query.get("state")?.length).toBeGreaterThanOrEqual(40);

    const cookie = response.headers.get("set-cookie") ?? "";
    expect(cookie).toMatch(/HttpOnly/i);
    expect(cookie).toMatch(/SameSite=lax/i);
    const [state, verifier] = decodeURIComponent(cookie.split(";")[0].split("=")[1]).split(".");
    expect(state).toBe(query.get("state"));
    // The challenge is the SHA-256 of the verifier, so only the starter can redeem the code
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    expect(Buffer.from(digest).toString("base64url")).toBe(query.get("code_challenge"));
    // The secret never goes to GitHub's address
    expect(url.toString()).not.toContain("client-secret-1");
    expect(url.toString()).not.toContain(verifier);
  });

  it("does not start when the OAuth app is not set up", async () => {
    setEnv(false);
    const response = await start();
    expect(response.headers.get("location")).toContain("/login?error=not_configured");
  });
});

async function callback(query: string) {
  const { GET } = await import("./callback/route");
  return GET(new Request(`http://127.0.0.1:3000/api/auth/github/callback?${query}`));
}

function github(token: unknown = GITHUB_TOKEN) {
  return vi.fn(async (url: string | URL | Request, ...rest: [RequestInit?]) => {
    void rest;
    const address = String(url);
    if (address === "https://github.com/login/oauth/access_token") {
      return new Response(JSON.stringify(token ? { access_token: token } : { error: "bad_code" }));
    }
    if (address === "http://127.0.0.1:8000/auth/github") {
      return new Response(JSON.stringify({ session_token: SESSION, name: "ada", role: "approver" }), {
        status: 201,
      });
    }
    throw new Error(`unexpected ${address}`);
  });
}

describe("the callback", () => {
  beforeEach(() => {
    jar.values = { pm_oauth: "state123.verifier456" };
  });

  it("trades the code (with the PKCE verifier), lets the API check it, and keeps only the session", async () => {
    const fetchMock = github();
    vi.spyOn(globalThis, "fetch").mockImplementation(fetchMock as typeof fetch);
    const response = await callback("code=abc&state=state123");
    expect(response.status).toBe(200);
    expect(await response.text()).toContain('http-equiv="refresh"');
    expect(response.headers.get("cache-control")).toBe("no-store");

    const [exchange, toApi] = fetchMock.mock.calls;
    const sent = JSON.parse(String(exchange[1]?.body));
    expect(sent).toMatchObject({ code: "abc", code_verifier: "verifier456", client_secret: "client-secret-1" });
    // The API gets only GitHub's token. No name, no role: the API finds out itself
    expect(JSON.parse(String(toApi[1]?.body))).toEqual({ access_token: GITHUB_TOKEN });

    expect(jar.set).toHaveBeenCalledWith(
      "pm_token",
      SESSION,
      expect.objectContaining({ httpOnly: true, sameSite: "strict", maxAge: 8 * 60 * 60 }),
    );
    // GitHub's token is not kept anywhere, nor sent to the browser
    expect(JSON.stringify(jar.set.mock.calls)).not.toContain(GITHUB_TOKEN);
    expect(JSON.stringify([...response.headers])).not.toContain(GITHUB_TOKEN);
    expect(jar.deleted).toHaveLength(1);
  });

  it.each([
    ["a different state", "code=abc&state=other"],
    ["no state", "code=abc"],
    ["no code", "state=state123"],
  ])("refuses %s without calling GitHub", async (_name, query) => {
    const spy = vi.spyOn(globalThis, "fetch");
    const response = await callback(query);
    expect(response.headers.get("location")).toContain("/login?error=state");
    expect(spy).not.toHaveBeenCalled();
    expect(jar.set).not.toHaveBeenCalled();
  });

  it("refuses when this browser never started a sign-in", async () => {
    jar.values = {};
    const spy = vi.spyOn(globalThis, "fetch");
    const response = await callback("code=abc&state=state123");
    expect(response.headers.get("location")).toContain("/login?error=state");
    expect(spy).not.toHaveBeenCalled();
  });

  it("reports a cancelled sign-in", async () => {
    const response = await callback("error=access_denied&state=state123");
    expect(response.headers.get("location")).toContain("/login?error=denied");
  });

  it("stops when GitHub refuses the code", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(github(null) as typeof fetch);
    const response = await callback("code=abc&state=state123");
    expect(response.headers.get("location")).toContain("/login?error=github");
    expect(jar.set).not.toHaveBeenCalled();
  });

  it("shows the refusal for a GitHub account that is not linked, and sets no cookie", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((async (url: string | URL | Request) =>
      String(url).includes("github.com")
        ? new Response(JSON.stringify({ access_token: GITHUB_TOKEN }))
        : new Response("{}", { status: 403 })) as typeof fetch);
    const response = await callback("code=abc&state=state123");
    expect(response.headers.get("location")).toContain("/login?error=refused");
    expect(jar.set).not.toHaveBeenCalled();
  });

  it("reports an API that is down", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((async (url: string | URL | Request) => {
      if (String(url).includes("github.com")) {
        return new Response(JSON.stringify({ access_token: GITHUB_TOKEN }));
      }
      throw new TypeError("fetch failed");
    }) as typeof fetch);
    const response = await callback("code=abc&state=state123");
    expect(response.headers.get("location")).toContain("/login?error=unreachable");
  });

  it("sends people back to the configured address, not to the request's Host", async () => {
    const response = await callback("error=x");
    expect(new URL(response.headers.get("location") ?? "").origin).toBe("http://127.0.0.1:3000");
  });
});
