import { afterEach, describe, expect, it, vi } from "vitest";

import { FAKE_TOKEN } from "@/test/fixtures";

const revalidatePath = vi.hoisted(() => vi.fn());

vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name === "pm_token" ? { name, value: FAKE_TOKEN } : undefined),
    set: vi.fn(),
    delete: vi.fn(),
  }),
}));
vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`NEXT_REDIRECT ${url}`);
  },
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

const ID = "44444444-4444-4444-8444-444444444444";
const IDLE = { error: null, done: false };

function form(id: string): FormData {
  const data = new FormData();
  data.set("memory_id", id);
  return data;
}

afterEach(() => {
  vi.restoreAllMocks();
  revalidatePath.mockClear();
});

describe("deleteMemory", () => {
  it("sends one DELETE with the cookie's token, from the server", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    const { deleteMemory } = await import("@/app/actions");
    expect(await deleteMemory(IDLE, form(ID))).toEqual({ error: null, done: true });
    const [url, init] = spy.mock.calls[0];
    expect(String(url)).toBe(`http://127.0.0.1:8000/memories/${ID}`);
    expect(init?.method).toBe("DELETE");
    expect(init?.headers).toMatchObject({ Authorization: `Bearer ${FAKE_TOKEN}` });
    expect(revalidatePath).toHaveBeenCalledWith("/memories");
  });

  it.each(["", "../incidents", `${ID}/../x`, "not-an-id"])(
    "refuses %j without calling the API",
    async (id) => {
      const spy = vi.spyOn(globalThis, "fetch");
      const { deleteMemory } = await import("@/app/actions");
      const state = await deleteMemory(IDLE, form(id));
      expect(state.error).toMatch(/out of date/);
      expect(spy).not.toHaveBeenCalled();
    },
  );

  it("shows the API's refusal for a role that may not delete", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "your role cannot do this" }), { status: 403 }),
    );
    const { deleteMemory } = await import("@/app/actions");
    expect((await deleteMemory(IDLE, form(ID))).error).toBe("Your role is not allowed to do this.");
  });

  it("says when memory is down", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 503 }));
    const { deleteMemory } = await import("@/app/actions");
    expect((await deleteMemory(IDLE, form(ID))).error).toMatch(/not available/);
  });
});
