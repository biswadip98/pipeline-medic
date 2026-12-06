import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ role: "admin", answer: [] as unknown, fail: 0 }));

vi.mock("@/app/actions", () => ({ deleteMemory: vi.fn() }));
vi.mock("@/lib/api", () => {
  class ApiError extends Error {
    constructor(
      readonly kind: string,
      readonly status = 0,
    ) {
      super(kind);
    }
  }
  return {
    ApiError,
    getMe: async () => ({ name: "root", role: api.role, via: "token" }),
    apiGet: vi.fn(async () => {
      if (api.fail) throw new ApiError("failed", api.fail);
      return api.answer;
    }),
  };
});

const MEMORY = {
  id: "44444444-4444-4444-8444-444444444444",
  text: "service: orders\nfailure:\n  KeyError ORDER_CURRENCY",
  incident_id: "33333333-3333-4333-8333-333333333333",
  runbook_id: "RB-006",
  service: "orders",
  approver: "jetha",
  created_at: null,
};

async function show() {
  const { default: Page } = await import("./page");
  render(await Page());
}

beforeEach(() => {
  api.role = "admin";
  api.answer = [MEMORY];
  api.fail = 0;
});

describe("the memories page", () => {
  it("lists memories for an admin, each with a delete button", async () => {
    await show();
    expect(screen.getByText(/KeyError ORDER_CURRENCY/)).toBeInTheDocument();
    expect(screen.getByText(/approved by/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(document.querySelector('input[name="memory_id"]')).toHaveValue(MEMORY.id);
  });

  it.each(["viewer", "investigator", "approver"])(
    "shows %s nothing and does not ask the API",
    async (role) => {
      api.role = role;
      const { apiGet } = await import("@/lib/api");
      vi.mocked(apiGet).mockClear();
      await show();
      expect(screen.getByText(/Only admins/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
      expect(apiGet).not.toHaveBeenCalled();
    },
  );

  it("says when memory is down instead of failing", async () => {
    api.fail = 503;
    await show();
    expect(screen.getByRole("alert")).toHaveTextContent("Memory is not available");
  });

  it("says when there is nothing yet", async () => {
    api.answer = [];
    await show();
    expect(screen.getByText("No memories yet.")).toBeInTheDocument();
  });
});
