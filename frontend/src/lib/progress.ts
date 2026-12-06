import type { Execution } from "@/lib/types";

export type LiveExecution = Pick<
  Execution,
  "status" | "branch" | "pr_number" | "pr_url" | "fix_sha" | "ci_state" | "error_code"
>;

export type StepState = "done" | "active" | "pending" | "failed";

export interface Step {
  key: string;
  label: string;
  state: StepState;
}

// After these the incident does not move by itself, so the stream can stop
const TERMINAL = ["verified", "failed", "declined", "escalated", "rejected"];
export const isTerminal = (status: string): boolean => TERMINAL.includes(status);

const STARTED = ["approved", "executing", "fix_pr_opened", "verified", "failed"];

// approved → executing → fix PR opened → CI running → verified / failed.
// Null when the incident never reached an approval (nothing to show).
export function progressSteps(
  status: string,
  execution: LiveExecution | null,
): Step[] | null {
  if (!STARTED.includes(status)) return null;
  // A failed diagnosis is "failed" too, but it has no execution to follow
  if (status === "failed" && !execution) return null;

  const opened = execution?.pr_number != null;
  const ci = execution?.ci_state ?? null;
  const steps: Step[] = [
    { key: "approved", label: "Approved", state: "done" },
    { key: "executing", label: "Executing", state: "pending" },
    { key: "pr", label: "Fix PR opened", state: "pending" },
    { key: "ci", label: "CI running", state: "pending" },
    { key: "result", label: "Verified", state: "pending" },
  ];
  const set = (index: number, state: StepState) => {
    steps[index] = { ...steps[index], state };
  };

  if (status === "approved") {
    set(1, "active");
  } else if (status === "executing") {
    set(1, "active");
  } else if (status === "fix_pr_opened") {
    set(1, "done");
    set(2, "done");
    if (ci === "timeout") {
      steps[3] = { key: "ci", label: "CI timed out", state: "failed" };
    } else {
      set(3, "active");
    }
  } else if (status === "verified") {
    for (let i = 1; i < steps.length; i++) set(i, "done");
  } else if (!opened) {
    // failed before a PR existed: it stopped while executing
    set(1, "failed");
    steps[4] = { key: "result", label: "Failed", state: "pending" };
  } else {
    set(1, "done");
    set(2, "done");
    set(3, ci === "failure" ? "done" : "failed");
    steps[4] = { key: "result", label: "Failed", state: "failed" };
  }
  return steps;
}
