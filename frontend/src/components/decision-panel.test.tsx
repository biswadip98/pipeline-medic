import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DecisionPanel } from "@/components/decision-panel";

const approve = vi.hoisted(() => vi.fn());
const reject = vi.hoisted(() => vi.fn());

vi.mock("@/app/actions", () => ({ approveProposal: approve, rejectProposal: reject }));

const PROPS = {
  incidentId: "11111111-1111-4111-8111-111111111111",
  proposalId: "22222222-2222-4222-8222-222222222222",
  proposalHash: "a".repeat(64),
};

beforeEach(() => {
  approve.mockReset();
  reject.mockReset();
});

describe("DecisionPanel", () => {
  it("sends the proposal id and the hash that is on the page", async () => {
    approve.mockResolvedValue({ error: null, done: true });
    render(<DecisionPanel {...PROPS} />);
    await userEvent.click(screen.getByRole("button", { name: "Approve This Change" }));
    const sent = approve.mock.calls[0][1] as FormData;
    expect(sent.get("proposal_id")).toBe(PROPS.proposalId);
    expect(sent.get("proposal_hash")).toBe(PROPS.proposalHash);
    expect(sent.get("incident_id")).toBe(PROPS.incidentId);
  });

  it("approves only once, even on a double click, and stays locked", async () => {
    approve.mockResolvedValue({ error: null, done: true });
    render(<DecisionPanel {...PROPS} />);
    const button = screen.getByRole("button", { name: "Approve This Change" });
    await userEvent.dblClick(button);
    await waitFor(() => expect(screen.getByText(/Decision recorded/)).toBeInTheDocument());
    expect(approve).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Approve This Change" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
  });

  it("shows a refusal and lets the person look again", async () => {
    approve.mockResolvedValue({ error: "You started this incident, so someone else must approve it.", done: false });
    render(<DecisionPanel {...PROPS} />);
    await userEvent.click(screen.getByRole("button", { name: "Approve This Change" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/someone else must approve/);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Approve This Change" })).toBeEnabled(),
    );
  });

  it("sends the reason when rejecting", async () => {
    reject.mockResolvedValue({ error: null, done: true });
    render(<DecisionPanel {...PROPS} />);
    await userEvent.type(screen.getByLabelText("Reason for Rejecting"), "wrong file");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect((reject.mock.calls[0][1] as FormData).get("reason")).toBe("wrong file");
    expect(approve).not.toHaveBeenCalled();
  });
});
