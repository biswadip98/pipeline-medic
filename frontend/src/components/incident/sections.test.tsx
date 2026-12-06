import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  Approvals,
  Decision,
  ExecutionPanel,
  Guardrail,
  Matches,
  RootCause,
} from "@/components/incident/sections";
import { DETAIL } from "@/test/fixtures";
import { vi } from "vitest";

vi.mock("@/app/actions", () => ({ approveProposal: vi.fn(), rejectProposal: vi.fn() }));

const proposal = DETAIL.proposals[0];

describe("incident sections", () => {
  it("shows the root cause and the runbook scores", () => {
    render(
      <>
        <RootCause proposal={proposal} />
        <Matches matches={proposal.matches} />
      </>,
    );
    expect(screen.getByText("ORDER_CURRENCY is not set in CI.")).toBeInTheDocument();
    expect(screen.getByText("0.820")).toBeInTheDocument();
  });

  it("says escalated when there is no fix, and that nothing was invented", () => {
    const escalated = { ...proposal, outcome: "escalated", proposal: null, matches: [] };
    render(
      <>
        <RootCause proposal={escalated} />
        <Matches matches={[]} />
        <Guardrail proposal={escalated} />
      </>,
    );
    expect(screen.getByText("Escalated to a human")).toBeInTheDocument();
    expect(screen.getByText(/instead of inventing a fix/)).toBeInTheDocument();
    expect(screen.getByText(/no fix to check/)).toBeInTheDocument();
  });

  it("shows why the guardrail blocked a fix", () => {
    render(<Guardrail proposal={{ ...proposal, guardrail_failures: ["too long"] }} />);
    expect(screen.getByText("Blocked")).toBeInTheDocument();
    expect(screen.getByText("too long")).toBeInTheDocument();
  });

  it("lists approvals with who, role and hash", () => {
    render(<Approvals decisions={DETAIL.decisions} />);
    expect(screen.getByText("jetha (approver)")).toBeInTheDocument();
    expect(screen.getByText(/hash a{64}/)).toBeInTheDocument();
  });

  it("links the fix PR and shows the CI state", () => {
    render(<ExecutionPanel execution={DETAIL.execution} />);
    expect(screen.getByRole("link", { name: /PR #14/ })).toHaveAttribute(
      "href",
      "https://github.com/biswadip98/shoplite/pull/14",
    );
    expect(screen.getByText("success")).toBeInTheDocument();
  });

  it("does not link a PR URL that is not on GitHub", () => {
    const execution = DETAIL.execution && {
      ...DETAIL.execution,
      pr_url: "javascript:alert(1)",
    };
    render(<ExecutionPanel execution={execution} />);
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("Decision (who sees the buttons)", () => {
  const waiting = { ...proposal, status: "proposed" };
  const show = (role: string, status = "proposed", p = waiting) =>
    render(<Decision incidentId={DETAIL.id} incidentStatus={status} proposal={p} role={role} />);

  it("shows Approve and Reject to an approver", () => {
    show("approver");
    expect(screen.getByRole("button", { name: "Approve This Change" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  });

  it.each(["viewer", "investigator", "admin"])("hides the buttons from %s", (role) => {
    show(role);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText(/Waiting for an approver/)).toBeInTheDocument();
  });

  it("shows nothing once the proposal has been decided, or when it was blocked", () => {
    const { container } = show("approver", "approved", { ...waiting, status: "approved" });
    expect(container).toBeEmptyDOMElement();
    const blocked = show("approver", "rejected", { ...waiting, status: "blocked" });
    expect(blocked.container).toBeEmptyDOMElement();
  });
});
