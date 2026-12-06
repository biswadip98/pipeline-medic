import { beforeEach, describe, expect, it, vi } from "vitest";

import { FAKE_TOKEN } from "@/test/fixtures";

const jar = vi.hoisted(() => ({ token: undefined as string | undefined }));

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) =>
      name === "pm_token" && jar.token ? { name, value: jar.token } : undefined,
    set: vi.fn(),
    delete: vi.fn(),
  }),
}));

const ID = "11111111-1111-4111-8111-111111111111";
const call = async (query = "", headers: Record<string, string> = {}, id = ID) => {
  const { GET } = await import("./route");
  return GET(new Request(`http://127.0.0.1:3000/incidents/${id}/events${query}`, { headers }), {
    params: Promise.resolve({ id }),
  });
};

const BODY = 'event: state\ndata: {"status":"executing","execution":null}\n\n';

beforeEach(() => {
  vi.restoreAllMocks();
  jar.token = FAKE_TOKEN;
});

describe("the events route", () => {
  it("adds the token on the server and passes the stream through untouched", async () => {
    const upstream = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(BODY, { status: 200 }));
    const response = await call("?after=7", { "Last-Event-ID": "9" });
    expect(response.headers.get("content-type")).toBe("text/event-stream");
    expect(response.headers.get("cache-control")).toContain("no-cache");
    expect(await response.text()).toBe(BODY);
    const [url, init] = upstream.mock.calls[0];
    expect(String(url)).toBe(`http://127.0.0.1:8000/incidents/${ID}/events?after=7`);
    expect(init?.headers).toMatchObject({
      Authorization: `Bearer ${FAKE_TOKEN}`,
      "Last-Event-ID": "9",
    });
  });

  it("never puts the token in what the browser receives", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(BODY, { status: 200 }));
    const response = await call();
    expect(JSON.stringify([...response.headers])).not.toContain(FAKE_TOKEN);
    expect(await response.text()).not.toContain(FAKE_TOKEN);
  });

  it("answers 401 without calling the API when nobody is signed in", async () => {
    jar.token = undefined;
    const upstream = vi.spyOn(globalThis, "fetch");
    expect((await call()).status).toBe(401);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("refuses an id that is not a UUID, and passes on only numbers", async () => {
    const upstream = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(BODY, { status: 200 }));
    expect((await call("", {}, "../admin")).status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
    await call("?after=1;DROP", { "Last-Event-ID": "abc" });
    const [url, init] = upstream.mock.calls[0];
    expect(String(url)).not.toContain("after");
    expect(init?.headers).not.toHaveProperty("Last-Event-ID");
  });

  it("turns API trouble into plain statuses", async () => {
    const upstream = vi.spyOn(globalThis, "fetch");
    upstream.mockResolvedValueOnce(new Response("{}", { status: 401 }));
    expect((await call()).status).toBe(401);
    upstream.mockResolvedValueOnce(new Response("{}", { status: 404 }));
    expect((await call()).status).toBe(404);
    upstream.mockResolvedValueOnce(new Response("{}", { status: 500 }));
    expect((await call()).status).toBe(502);
    upstream.mockRejectedValueOnce(new TypeError("fetch failed"));
    expect((await call()).status).toBe(502);
  });
});
