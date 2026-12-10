import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CapMeter, OpsDashboard, StatusBars, TokensPerDay } from "@/components/ops/ops-dashboard";
import {
  formatCost,
  formatDuration,
  formatMillis,
  formatRate,
} from "@/lib/format";
import type { OpsSummary } from "@/lib/types";

const EMPTY_STAT = { count: 0, mean: null, median: null, p90: null };

const SUMMARY: OpsSummary = {
  generated_at: "2026-12-10T06:00:00Z",
  incidents: { total: 5, by_status: { resolved: 3, escalated: 1, proposed: 1, failed: 0 } },
  durations_seconds: {
    mttr: { count: 3, mean: 700, median: 725, p90: 4000 },
    approval_wait: { count: 3, mean: 100, median: 90, p90: 200 },
    approval_to_resolved: EMPTY_STAT,
  },
  rates: { resolved: 3, over: 4, fix_rate: 0.75, escalated: 1, diagnosed: 5, escalation_rate: 0.2 },
  model: {
    calls_today: 12,
    daily_cap: 50,
    per_incident_cap: 3,
    totals: { calls: 40, prompt_tokens: 80000, completion_tokens: 9000, cost_usd: 0, unpriced_calls: 0 },
    tokens_per_day: [
      { date: "2026-12-09", prompt_tokens: 1000, completion_tokens: 200, calls: 4 },
      { date: "2026-12-10", prompt_tokens: 3000, completion_tokens: 500, calls: 8 },
    ],
  },
};

describe("formatting", () => {
  it("writes durations in at most two parts", () => {
    expect(formatDuration(0)).toBe("0s");
    expect(formatDuration(59.4)).toBe("59s");
    expect(formatDuration(725)).toBe("12m 5s");
    expect(formatDuration(3 * 3600 + 120)).toBe("3h 2m");
    expect(formatDuration(2 * 86400 + 5 * 3600)).toBe("2d 5h");
  });

  it("shows nothing measured as a dash, never as zero", () => {
    expect(formatDuration(null)).toBe("–");
    expect(formatDuration(Number.NaN)).toBe("–");
    expect(formatRate(null)).toBe("–");
    expect(formatRate(0)).toBe("0%");
    expect(formatRate(0.756)).toBe("76%");
  });

  it("tells free from unpriced", () => {
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(0.0135)).toBe("$0.01");
    expect(formatCost(0.0004)).toBe("$0.0004");
    expect(formatCost(null, 2)).toBe("unpriced");
    expect(formatCost(1.5, 1)).toBe("$1.50 + 1 unpriced");
    expect(formatCost(null, 0)).toBe("–");
  });

  it("writes milliseconds as seconds from one second up", () => {
    expect(formatMillis(900)).toBe("900 ms");
    expect(formatMillis(2100)).toBe("2.1 s");
  });
});

describe("charts", () => {
  it("lists only the statuses that have incidents, each with its number", () => {
    render(<StatusBars counts={SUMMARY.incidents.by_status} />);
    const list = screen.getByRole("list", { name: "Incidents by status" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(3);
    expect(within(list).getByText("Resolved")).toBeInTheDocument();
    expect(within(list).getByText("3")).toBeInTheDocument();
    expect(within(list).queryByText("Failed")).not.toBeInTheDocument();
  });

  it("says so when there are no incidents", () => {
    render(<StatusBars counts={{ resolved: 0 }} />);
    expect(screen.getByText("No incidents yet.")).toBeInTheDocument();
  });

  it("the meter says calls used against the cap, and never goes past it", () => {
    render(<CapMeter used={60} cap={50} />);
    const meter = screen.getByRole("meter", { name: "Model calls today" });
    expect(meter).toHaveAttribute("aria-valuenow", "50");
    expect(meter).toHaveAttribute("aria-valuemax", "50");
    expect(screen.getByText(/60/)).toBeInTheDocument();
  });

  it("has the tokens of every day in a table too", () => {
    render(<TokensPerDay days={SUMMARY.model.tokens_per_day} />);
    expect(screen.getByText("Show as a table")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "2026-12-10" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "3,000" })).toBeInTheDocument();
  });

  it("does not divide by zero on a quiet system", () => {
    const quiet = [{ date: "2026-12-10", prompt_tokens: 0, completion_tokens: 0, calls: 0 }];
    render(<TokensPerDay days={quiet} />);
    expect(screen.getByRole("img")).toBeInTheDocument();
  });
});

describe("the Ops page", () => {
  it("shows every number the task asks for", () => {
    render(<OpsDashboard summary={SUMMARY} />);
    expect(screen.getByText("MTTR")).toBeInTheDocument();
    expect(screen.getByText("12m 5s")).toBeInTheDocument();
    expect(screen.getByText("Waiting for Approval")).toBeInTheDocument();
    expect(screen.getByText("Approval to Resolved")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText("3 of 4 over")).toBeInTheDocument();
    expect(screen.getByText("20%")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Model calls today" })).toHaveAttribute("aria-valuenow", "12");
    expect(screen.getByText(/50 a day/)).toBeInTheDocument();
    expect(screen.getByText("$0.00")).toBeInTheDocument();
  });

  it("an empty measure says nothing measured, not 0s", () => {
    render(<OpsDashboard summary={SUMMARY} />);
    expect(screen.getAllByText("Nothing measured yet.")).toHaveLength(1);
  });

  it("a system with no incidents shows dashes for the rates", () => {
    const none: OpsSummary = {
      ...SUMMARY,
      incidents: { total: 0, by_status: {} },
      rates: { resolved: 0, over: 0, fix_rate: null, escalated: 0, diagnosed: 0, escalation_rate: null },
    };
    render(<OpsDashboard summary={none} />);
    expect(screen.getAllByText("–").length).toBeGreaterThanOrEqual(2);
  });
});
