import { afterEach, describe, expect, it, vi } from "vitest";

import { FAKE_TOKEN } from "@/test/fixtures";

const set = vi.hoisted(() => vi.fn());

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => undefined, set, delete: vi.fn() }),
}));
vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`NEXT_REDIRECT ${url}`);
  },
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

function form(token: string): FormData {
  const data = new FormData();
  data.set("token", token);
  return data;
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  set.mockClear();
});

describe("the token login action", () => {
  it("refuses a valid token when DEV_TOKEN_LOGIN is off, without asking the API", async () => {
    const spy = vi.spyOn(globalThis, "fetch");
    const { login } = await import("@/app/actions");
    expect(await login({ error: null }, form(FAKE_TOKEN))).toEqual({
      error: "Token sign-in is turned off. Sign in with GitHub.",
    });
    expect(spy).not.toHaveBeenCalled();
    expect(set).not.toHaveBeenCalled();
  });

  it("signs in with a token when DEV_TOKEN_LOGIN is true", async () => {
    vi.stubEnv("DEV_TOKEN_LOGIN", "true");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("[]", { status: 200 }));
    const { login } = await import("@/app/actions");
    await expect(login({ error: null }, form(FAKE_TOKEN))).rejects.toThrow("NEXT_REDIRECT /");
    expect(set).toHaveBeenCalledWith("pm_token", FAKE_TOKEN, expect.anything());
  });
});
