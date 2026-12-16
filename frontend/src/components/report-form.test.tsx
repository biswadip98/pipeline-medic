import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ value: { error: null, done: false } as Record<string, unknown> }));

vi.mock("@/app/actions", () => ({ reportIncident: vi.fn() }));
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useActionState: () => [state.value, vi.fn(), false],
}));

import { ReportForm } from "@/components/report-form";

describe("ReportForm", () => {
  it("is a plain report form until there is something to warn about", () => {
    state.value = { error: null, done: false };
    render(<ReportForm />);
    expect(screen.getByRole("button", { name: "Report Incident" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("warns about an incident for the same PR and commit before making another", () => {
    state.value = {
      error: null,
      done: false,
      pr: 28,
      duplicates: [
        {
          id: "44444444-4444-4444-8444-444444444444",
          status: "resolved",
          created_at: "2026-12-16T09:21:14Z",
        },
      ],
    };
    const { container } = render(<ReportForm />);
    expect(screen.getByRole("alert")).toHaveTextContent("PR #28 already has an incident");
    expect(screen.getByText("Resolved")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open it" })).toHaveAttribute(
      "href",
      "/incidents/44444444-4444-4444-8444-444444444444",
    );
    expect(screen.getByRole("button", { name: "Report Anyway" })).toBeInTheDocument();
    // The confirmation is for this PR only
    expect(container.querySelector('input[name="confirm_pr"]')).toHaveValue("28");
    expect(screen.getByLabelText("Pull Request Number")).toHaveValue(28);
  });
});
