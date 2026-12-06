import { describe, expect, it } from "vitest";

import { isTerminal, progressSteps, type LiveExecution } from "@/lib/progress";

const run = (over: Partial<LiveExecution> = {}): LiveExecution => ({
  status: "executing",
  branch: "fix/incident-x",
  pr_number: null,
  pr_url: null,
  fix_sha: null,
  ci_state: null,
  error_code: null,
  ...over,
});

const states = (status: string, execution: LiveExecution | null) =>
  progressSteps(status, execution)?.map((step) => `${step.key}:${step.state}`);

describe("progressSteps", () => {
  it("has nothing to show before an approval", () => {
    for (const status of ["running", "proposed", "escalated", "rejected", "declined"]) {
      expect(progressSteps(status, null)).toBeNull();
    }
    // a failed diagnosis never executed anything
    expect(progressSteps("failed", null)).toBeNull();
  });

  it("waits for the executor after an approval", () => {
    expect(states("approved", null)).toEqual([
      "approved:done", "executing:active", "pr:pending", "ci:pending", "result:pending",
    ]);
  });

  it("follows execution, the fix PR and CI", () => {
    expect(states("executing", run())).toEqual([
      "approved:done", "executing:active", "pr:pending", "ci:pending", "result:pending",
    ]);
    const open = run({ status: "fix_pr_opened", pr_number: 14, ci_state: "pending" });
    expect(states("fix_pr_opened", open)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:active", "result:pending",
    ]);
  });

  it("ends green", () => {
    const green = run({ status: "verified", pr_number: 14, ci_state: "success" });
    expect(states("verified", green)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done", "result:done",
    ]);
  });

  it("shows where it failed: before a PR, or at CI", () => {
    expect(states("failed", run({ status: "failed", error_code: "push_failed" }))).toEqual([
      "approved:done", "executing:failed", "pr:pending", "ci:pending", "result:pending",
    ]);
    const red = run({ status: "failed", pr_number: 14, ci_state: "failure" });
    expect(states("failed", red)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done", "result:failed",
    ]);
    expect(progressSteps("failed", red)?.[4].label).toBe("Failed");
  });

  it("says when CI never ended", () => {
    const slow = run({ status: "fix_pr_opened", pr_number: 14, ci_state: "timeout" });
    const steps = progressSteps("fix_pr_opened", slow);
    expect(steps?.[3]).toMatchObject({ label: "CI timed out", state: "failed" });
  });
});

describe("isTerminal", () => {
  it("is true only for states where nothing moves by itself", () => {
    expect(["verified", "failed", "declined", "escalated", "rejected"].every(isTerminal)).toBe(true);
    expect(["running", "proposed", "approved", "executing", "fix_pr_opened"].some(isTerminal)).toBe(false);
  });
});
