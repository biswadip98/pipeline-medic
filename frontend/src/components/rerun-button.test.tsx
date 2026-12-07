import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RerunButton } from "@/components/rerun-button";

const rerun = vi.hoisted(() => vi.fn());
vi.mock("@/app/actions", () => ({ rerunIncident: rerun }));

const ID = "11111111-1111-4111-8111-111111111111";

beforeEach(() => rerun.mockReset());

describe("RerunButton", () => {
  it("sends the incident id and locks after it is accepted", async () => {
    rerun.mockResolvedValue({ error: null, done: true });
    render(<RerunButton incidentId={ID} />);
    await userEvent.click(screen.getByRole("button", { name: "Run Again" }));
    expect((rerun.mock.calls[0][1] as FormData).get("incident_id")).toBe(ID);
    await waitFor(() => expect(screen.getByRole("button")).toBeDisabled());
  });

  it("shows a refusal and can be tried again", async () => {
    rerun.mockResolvedValue({ error: "Not allowed.", done: false });
    render(<RerunButton incidentId={ID} />);
    await userEvent.click(screen.getByRole("button", { name: "Run Again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Not allowed.");
    expect(screen.getByRole("button", { name: "Run Again" })).toBeEnabled();
  });
});
