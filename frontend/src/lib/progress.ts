import type { Execution } from "@/lib/types";

export type LiveExecution = Pick<
  Execution,
  | "status"
  | "branch"
  | "pr_number"
  | "pr_url"
  | "fix_sha"
  | "ci_state"
  | "error_code"
  | "merge_sha"
  | "target_ci_state"
>;

export type StepState = "done" | "active" | "pending" | "failed";

export interface Step {
  key: string;
  label: string;
  state: StepState;
}

// After these the incident does not move by itself, so the stream can stop.
// "verified" is not one of them: the merge follows it (D40)
const TERMINAL = ["resolved", "failed_after_merge", "failed", "declined", "escalated", "rejected"];
export const isTerminal = (status: string): boolean => TERMINAL.includes(status);

const STARTED = [
  "approved",
  "executing",
  "fix_pr_opened",
  "verified",
  "merging",
  "resolved",
  "failed_after_merge",
  "failed",
];

// approved → executing → fix PR opened → CI running → verified → merging → resolved.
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
  const merged = execution?.merge_sha != null;
  const steps: Step[] = [
    { key: "approved", label: "Approved", state: "done" },
    { key: "executing", label: "Executing", state: "pending" },
    { key: "pr", label: "Fix PR opened", state: "pending" },
    { key: "ci", label: "CI running", state: "pending" },
    { key: "verified", label: "Verified", state: "pending" },
    { key: "merge", label: "Merging", state: "pending" },
    { key: "result", label: "Resolved", state: "pending" },
  ];
  const set = (index: number, state: StepState, label?: string) => {
    steps[index] = { ...steps[index], state, label: label ?? steps[index].label };
  };
  const doneThrough = (last: number) => {
    for (let i = 1; i <= last; i++) set(i, "done");
  };

  if (status === "approved" || status === "executing") {
    set(1, "active");
  } else if (status === "fix_pr_opened") {
    doneThrough(2);
    if (ci === "timeout") set(3, "failed", "CI timed out");
    else set(3, "active");
  } else if (status === "verified") {
    doneThrough(4);
    set(5, "active");
  } else if (status === "merging") {
    doneThrough(merged ? 5 : 4);
    if (!merged) set(5, "active");
    else if (execution?.target_ci_state === "pending" || execution?.target_ci_state == null) {
      set(6, "active", "Checking CI after merge");
    } else {
      set(6, "failed", "CI after merge timed out");
    }
  } else if (status === "resolved") {
    doneThrough(6);
  } else if (status === "failed_after_merge") {
    doneThrough(5);
    set(6, "failed", "Failed after merge");
  } else if (!opened) {
    // failed before a PR existed: it stopped while executing
    set(1, "failed");
  } else if (ci === "success") {
    // the fix was green, so it stopped at the merge
    doneThrough(4);
    set(5, "failed", "Merge failed");
  } else {
    doneThrough(2);
    set(3, ci === "failure" ? "done" : "failed");
    set(4, "failed", "Failed");
  }
  return steps;
}
