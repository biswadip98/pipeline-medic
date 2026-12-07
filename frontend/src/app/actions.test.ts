import { beforeEach, describe, expect, it, vi } from "vitest";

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

const INCIDENT = "11111111-1111-4111-8111-111111111111";
const PROPOSAL = "22222222-2222-4222-8222-222222222222";
const HASH = "a".repeat(64);
const IDLE = { error: null, done: false };

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}

function answer(status: number, body: unknown) {
  return vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValue(new Response(JSON.stringify(body), { status }));
}

const APPROVE = { incident_id: INCIDENT, proposal_id: PROPOSAL, proposal_hash: HASH };

beforeEach(() => {
  vi.restoreAllMocks();
  revalidatePath.mockClear();
});

describe("approveProposal", () => {
  it("sends the exact proposal id and hash, with the token, from the server", async () => {
    const fetchMock = answer(201, { decision: "approved" });
    const { approveProposal } = await import("@/app/actions");
    const state = await approveProposal(IDLE, form(APPROVE));
    expect(state).toEqual({ error: null, done: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(`http://127.0.0.1:8000/incidents/${INCIDENT}/approve`);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      proposal_id: PROPOSAL,
      proposal_hash: HASH,
    });
    expect(init?.headers).toMatchObject({ Authorization: `Bearer ${FAKE_TOKEN}` });
    expect(revalidatePath).toHaveBeenCalledWith(`/incidents/${INCIDENT}`);
    expect(JSON.stringify(state)).not.toContain(FAKE_TOKEN);
  });

  it.each([
    [403, "own_incident", "you started this incident, so someone else must approve it", /someone else must approve/],
    [409, "expired", "this proposal is too old to approve; run the incident again", /too old to approve/],
    [409, "pr_changed", "the pull request has a new commit; run the incident again", /new commit/],
  ])("shows the backend's refusal (%s %s) clearly", async (status, code, message, shown) => {
    answer(status, { detail: { code, message } });
    const { approveProposal } = await import("@/app/actions");
    const state = await approveProposal(IDLE, form(APPROVE));
    expect(state.done).toBe(false);
    expect(state.error).toMatch(shown);
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("does not call the API with a malformed hash or id", async () => {
    const fetchMock = answer(201, {});
    const { approveProposal } = await import("@/app/actions");
    for (const bad of [
      { ...APPROVE, proposal_hash: "xyz" },
      { ...APPROVE, proposal_id: "not-a-uuid" },
      { ...APPROVE, incident_id: "../../x" },
    ]) {
      expect((await approveProposal(IDLE, form(bad))).error).toMatch(/out of date/);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("says so when the API is down", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    const { approveProposal } = await import("@/app/actions");
    expect((await approveProposal(IDLE, form(APPROVE))).error).toMatch(/Cannot reach the API/);
  });
});

describe("rejectProposal", () => {
  it("needs a reason", async () => {
    const fetchMock = answer(201, {});
    const { rejectProposal } = await import("@/app/actions");
    const state = await rejectProposal(IDLE, form({ incident_id: INCIDENT, reason: "   " }));
    expect(state.error).toMatch(/reason/);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sends the trimmed reason", async () => {
    const fetchMock = answer(201, {});
    const { rejectProposal } = await import("@/app/actions");
    const state = await rejectProposal(
      IDLE,
      form({ incident_id: INCIDENT, reason: "  wrong file  " }),
    );
    expect(state.done).toBe(true);
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ reason: "wrong file" });
  });

  it("tells a role that may not decide, in words", async () => {
    answer(403, { detail: "your role cannot do this" });
    const { rejectProposal } = await import("@/app/actions");
    const state = await rejectProposal(IDLE, form({ incident_id: INCIDENT, reason: "no" }));
    expect(state.error).toBe("Your role is not allowed to do this.");
  });
});

describe("reportIncident", () => {
  it("rejects a PR number that is not a positive whole number", async () => {
    const fetchMock = answer(201, {});
    const { reportIncident } = await import("@/app/actions");
    for (const pr of ["", "0", "-3", "1.5", "abc"]) {
      expect((await reportIncident(IDLE, form({ pr }))).error).toMatch(/pull request number/);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("opens the new incident", async () => {
    const fetchMock = answer(201, { id: INCIDENT });
    const { reportIncident } = await import("@/app/actions");
    await expect(reportIncident(IDLE, form({ pr: "13" }))).rejects.toThrow(
      `NEXT_REDIRECT /incidents/${INCIDENT}`,
    );
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ pr_number: 13 });
  });

  it("opens the incident even when the agent failed, so the failure is visible", async () => {
    answer(502, { detail: { incident_id: INCIDENT, status: "failed" } });
    const { reportIncident } = await import("@/app/actions");
    await expect(reportIncident(IDLE, form({ pr: "13" }))).rejects.toThrow(
      `NEXT_REDIRECT /incidents/${INCIDENT}`,
    );
  });

  it("shows a refusal for a role that may not report", async () => {
    answer(403, { detail: "your role cannot do this" });
    const { reportIncident } = await import("@/app/actions");
    expect((await reportIncident(IDLE, form({ pr: "13" }))).error).toBe(
      "Your role is not allowed to do this.",
    );
  });

  it("does not follow an id that is not a UUID", async () => {
    answer(201, { id: "https://evil.example" });
    const { reportIncident } = await import("@/app/actions");
    const state = await reportIncident(IDLE, form({ pr: "13" }));
    expect(state.error).not.toBeNull();
  });
});

describe("rerunIncident", () => {
  it("posts to the incident's rerun address and refreshes the page", async () => {
    const fetchMock = answer(200, {});
    const { rerunIncident } = await import("@/app/actions");
    const state = await rerunIncident(IDLE, form({ incident_id: INCIDENT }));
    expect(state).toEqual({ error: null, done: true });
    expect(String(fetchMock.mock.calls[0][0])).toBe(
      `http://127.0.0.1:8000/incidents/${INCIDENT}/rerun`,
    );
    expect(revalidatePath).toHaveBeenCalledWith(`/incidents/${INCIDENT}`);
  });

  it("refuses an id that is not a UUID without calling the API", async () => {
    const fetchMock = answer(200, {});
    const { rerunIncident } = await import("@/app/actions");
    const state = await rerunIncident(IDLE, form({ incident_id: "../approve" }));
    expect(state.error).toMatch(/out of date/);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the API's refusal in words", async () => {
    answer(409, { detail: { code: "not_rerunnable", message: "only an expired one can run again" } });
    const { rerunIncident } = await import("@/app/actions");
    const state = await rerunIncident(IDLE, form({ incident_id: INCIDENT }));
    expect(state.error).toBe("Only an expired one can run again.");
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("refreshes the page when the agent failed, since the incident says so", async () => {
    answer(502, { detail: { incident_id: INCIDENT, status: "failed" } });
    const { rerunIncident } = await import("@/app/actions");
    const state = await rerunIncident(IDLE, form({ incident_id: INCIDENT }));
    expect(state.error).toMatch(/agent failed/);
    expect(revalidatePath).toHaveBeenCalled();
  });
});
