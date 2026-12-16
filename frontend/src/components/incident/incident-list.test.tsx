import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { IncidentList } from "@/components/incident/incident-list";
import { SUMMARY } from "@/test/fixtures";

describe("IncidentList", () => {
  it("shows PR, status, runbook, creator and time, and links to the incident", () => {
    render(<IncidentList incidents={[SUMMARY]} />);
    expect(screen.getByRole("link", { name: "PR #13" })).toHaveAttribute(
      "href",
      `/incidents/${SUMMARY.id}`,
    );
    expect(screen.getByText("Verified")).toBeInTheDocument();
    expect(screen.getByText("RB-006")).toBeInTheDocument();
    expect(screen.getByText("bagha")).toBeInTheDocument();
    expect(screen.getByText("5 Dec 2026, 05:36:07 UTC")).toBeInTheDocument();
  });

  it("shows why an escalated incident has no fix, and a dash for the others", () => {
    const escalated = {
      ...SUMMARY,
      id: "33333333-3333-4333-8333-333333333333",
      status: "escalated",
      reason_code: "cap",
      reason_label: "The model call limit for this incident was reached",
    };
    render(<IncidentList incidents={[SUMMARY, escalated]} />);
    expect(screen.getByText("cap")).toBeInTheDocument();
    expect(screen.getByText(/call limit/)).toBeInTheDocument();
    expect(screen.getAllByText("–").length).toBeGreaterThan(0);
  });

  it("explains an empty list", () => {
    render(<IncidentList incidents={[]} />);
    expect(screen.getByText(/No incidents yet/)).toBeInTheDocument();
  });
});
