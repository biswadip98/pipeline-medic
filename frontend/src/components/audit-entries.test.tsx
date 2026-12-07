import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AuditEntries } from "@/components/audit-entries";
import type { AuditEntry } from "@/lib/types";

const entry = (id: number, action: string): AuditEntry => ({
  id,
  time: "2026-12-05T08:45:32Z",
  actor: "bob",
  action,
  details: {},
});

const ENTRIES = [
  entry(1, "incident.created"),
  entry(2, "incident.viewed"),
  entry(3, "incident.audit_viewed"),
  entry(4, "incident.events_opened"),
  entry(5, "proposal.approved"),
];

describe("AuditEntries", () => {
  it("hides the rows of people looking, and Show All brings them back", async () => {
    render(<AuditEntries entries={ENTRIES} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByText("incident.viewed")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show All (3 Hidden)" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByText("incident.events_opened")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide Views" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("has no toggle when nothing is hidden", () => {
    render(<AuditEntries entries={[ENTRIES[0], ENTRIES[4]]} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
