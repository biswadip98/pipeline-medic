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

  it("explains an empty list", () => {
    render(<IncidentList incidents={[]} />);
    expect(screen.getByText(/No incidents yet/)).toBeInTheDocument();
  });
});
