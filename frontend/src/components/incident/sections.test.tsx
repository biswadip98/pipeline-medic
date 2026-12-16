import { act, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  Approvals,
  Decision,
  ExecutionPanel,
  Guardrail,
  Matches,
  ModelUsage,
  PastIncidents,
  RootCause,
} from "@/components/incident/sections";
import { DETAIL } from "@/test/fixtures";
import { vi } from "vitest";

vi.mock("@/app/actions", () => ({
  approveProposal: vi.fn(),
  rejectProposal: vi.fn(),
  rerunIncident: vi.fn(),
}));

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

  it("shows the reason code and its words for an escalation", () => {
    const escalated = {
      ...proposal,
      outcome: "escalated",
      proposal: null,
      reason: "No failed CI job found for PR #28.",
      reason_code: "no_failed_run",
      reason_label: "The PR has no failed CI run (already fixed, or CI has not run)",
    };
    render(<RootCause proposal={escalated} />);
    expect(screen.getByText("no_failed_run")).toBeInTheDocument();
    expect(screen.getByText(/already fixed/)).toBeInTheDocument();
    expect(screen.getByText("No failed CI job found for PR #28.")).toBeInTheDocument();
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

describe("Decision (expired or declined)", () => {
  const expired = {
    ...proposal,
    status: "proposed",
    expired: true,
    expires_at: "2026-12-05T06:06:30Z",
  };
  const show = (role: string, status = "proposed", p = expired) =>
    render(<Decision incidentId={DETAIL.id} incidentStatus={status} proposal={p} role={role} />);

  it.each(["approver", "investigator"])(
    "says when it expired and offers Run Again, not Approve, to %s",
    (role) => {
      show(role);
      expect(screen.getByText(/Expired at/)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Run Again" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Approve This Change" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
    },
  );

  it("does not offer Run Again to a viewer", () => {
    show("viewer");
    expect(screen.getByText(/Expired at/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers Run Again after a person declined", () => {
    show("investigator", "declined", { ...expired, status: "rejected", expired: false });
    expect(screen.getByRole("button", { name: "Run Again" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve This Change" })).toBeNull();
  });

  it("offers Run Again after a failed agent run only if nothing was executed", () => {
    const failed = render(
      <Decision incidentId={DETAIL.id} incidentStatus="failed" proposal={undefined} role="investigator" />,
    );
    expect(screen.getByRole("button", { name: "Run Again" })).toBeInTheDocument();
    failed.unmount();
    const ran = render(
      <Decision
        incidentId={DETAIL.id}
        incidentStatus="failed"
        proposal={undefined}
        role="investigator"
        executed
      />,
    );
    expect(ran.container).toBeEmptyDOMElement();
  });

  it("flips to Expired when the window ends while the page is open", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-05T06:06:00Z"));
    try {
      show("approver", "proposed", { ...expired, expired: false });
      expect(screen.getByRole("button", { name: "Approve This Change" })).toBeInTheDocument();
      act(() => {
        vi.advanceTimersByTime(31_000);
      });
      expect(screen.getByText(/Expired at/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Approve This Change" })).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
});

const PAST = {
  memory_id: "m1",
  score: 0.4123,
  incident_id: "33333333-3333-4333-8333-333333333333",
  runbook_id: "RB-006",
  service: "orders",
  text: "service: orders\nfailure:\n  KeyError ORDER_CURRENCY",
};

describe("PastIncidents", () => {
  it("lists the recalled incidents with scores and a link to each", () => {
    render(<PastIncidents proposal={{ ...proposal, past_incidents: [PAST] }} />);
    expect(screen.getByText("Past Similar Incidents")).toBeInTheDocument();
    expect(screen.getByText("Score 0.41")).toBeInTheDocument();
    expect(screen.getByText(/KeyError ORDER_CURRENCY/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Incident 33333333/ })).toHaveAttribute(
      "href",
      "/incidents/33333333-3333-4333-8333-333333333333",
    );
    expect(screen.getByText(/runbook always wins/)).toBeInTheDocument();
  });

  it("says so when nothing similar was found", () => {
    render(<PastIncidents proposal={proposal} />);
    expect(screen.getByText("No similar past incident.")).toBeInTheDocument();
  });

  it("shows nothing before the agent has run, and never links an odd id", () => {
    const { container } = render(<PastIncidents proposal={undefined} />);
    expect(container).toBeEmptyDOMElement();
    render(
      <PastIncidents
        proposal={{ ...proposal, past_incidents: [{ ...PAST, incident_id: "../../admin" }] }}
      />,
    );
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("shows memory text as plain text, never as markup", () => {
    const text = "<img src=x onerror=alert(1)>";
    const { container } = render(
      <PastIncidents proposal={{ ...proposal, past_incidents: [{ ...PAST, text }] }} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it("shows the model calls of an incident with tokens, time and cost", () => {
    render(<ModelUsage usage={DETAIL.usage} calls={DETAIL.model_calls} />);
    expect(screen.getByText("openai/gpt-oss-20b")).toBeInTheDocument();
    expect(screen.getAllByText("2,000").length).toBeGreaterThan(0);
    expect(screen.getAllByText("$0.00").length).toBeGreaterThan(0);
    expect(screen.getByText("Answered")).toBeInTheDocument();
  });

  it("says no call was made, and marks a model with no price as unpriced", () => {
    const empty = { ...DETAIL.usage, calls: 0, cost_usd: null };
    const { unmount } = render(<ModelUsage usage={empty} calls={[]} />);
    expect(screen.getByText("No model call was made.")).toBeInTheDocument();
    unmount();
    const unpriced = { ...DETAIL.usage, cost_usd: null, unpriced_calls: 1 };
    render(<ModelUsage usage={unpriced} calls={DETAIL.model_calls} />);
    expect(screen.getByText("unpriced")).toBeInTheDocument();
  });
});
