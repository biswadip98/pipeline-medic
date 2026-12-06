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
  merge_sha: null,
  target_ci_state: null,
  ...over,
});

const MERGED = { merge_sha: "c".repeat(40) };
const OPEN = { pr_number: 14, ci_state: "success" };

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
      "approved:done", "executing:active", "pr:pending", "ci:pending",
      "verified:pending", "merge:pending", "result:pending",
    ]);
  });

  it("follows execution, the fix PR and CI", () => {
    expect(states("executing", run())).toEqual([
      "approved:done", "executing:active", "pr:pending", "ci:pending",
      "verified:pending", "merge:pending", "result:pending",
    ]);
    const open = run({ status: "fix_pr_opened", pr_number: 14, ci_state: "pending" });
    expect(states("fix_pr_opened", open)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:active",
      "verified:pending", "merge:pending", "result:pending",
    ]);
  });

  it("goes on to the merge once the fix PR's CI is green", () => {
    expect(states("verified", run({ status: "verified", ...OPEN }))).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done",
      "verified:done", "merge:active", "result:pending",
    ]);
    expect(states("merging", run({ status: "merging", ...OPEN }))).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done",
      "verified:done", "merge:active", "result:pending",
    ]);
  });

  it("then watches the broken PR's CI on its new head", () => {
    const watching = run({ status: "merging", ...OPEN, ...MERGED, target_ci_state: "pending" });
    expect(states("merging", watching)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done",
      "verified:done", "merge:done", "result:active",
    ]);
    expect(progressSteps("merging", watching)?.[6].label).toBe("Checking CI after merge");
    const slow = run({ status: "merging", ...OPEN, ...MERGED, target_ci_state: "timeout" });
    expect(progressSteps("merging", slow)?.[6]).toMatchObject({
      label: "CI after merge timed out",
      state: "failed",
    });
  });

  it("ends resolved", () => {
    const done = run({ status: "resolved", ...OPEN, ...MERGED, target_ci_state: "success" });
    expect(states("resolved", done)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done",
      "verified:done", "merge:done", "result:done",
    ]);
  });

  it("says failed after merge, without hiding that the merge happened", () => {
    const bad = run({ status: "failed_after_merge", ...OPEN, ...MERGED, target_ci_state: "failure" });
    expect(states("failed_after_merge", bad)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done",
      "verified:done", "merge:done", "result:failed",
    ]);
    expect(progressSteps("failed_after_merge", bad)?.[6].label).toBe("Failed after merge");
  });

  it("shows where it failed: before a PR, at CI, or at the merge", () => {
    expect(states("failed", run({ status: "failed", error_code: "push_failed" }))).toEqual([
      "approved:done", "executing:failed", "pr:pending", "ci:pending",
      "verified:pending", "merge:pending", "result:pending",
    ]);
    const red = run({ status: "failed", pr_number: 14, ci_state: "failure" });
    expect(states("failed", red)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done",
      "verified:failed", "merge:pending", "result:pending",
    ]);
    expect(progressSteps("failed", red)?.[4].label).toBe("Failed");
    const refused = run({ status: "failed", ...OPEN, error_code: "merge_refused_405" });
    expect(states("failed", refused)).toEqual([
      "approved:done", "executing:done", "pr:done", "ci:done",
      "verified:done", "merge:failed", "result:pending",
    ]);
    expect(progressSteps("failed", refused)?.[5].label).toBe("Merge failed");
  });

  it("says when CI never ended", () => {
    const slow = run({ status: "fix_pr_opened", pr_number: 14, ci_state: "timeout" });
    const steps = progressSteps("fix_pr_opened", slow);
    expect(steps?.[3]).toMatchObject({ label: "CI timed out", state: "failed" });
  });
});

describe("isTerminal", () => {
  it("is true only for states where nothing moves by itself", () => {
    expect(
      ["resolved", "failed_after_merge", "failed", "declined", "escalated", "rejected"].every(isTerminal),
    ).toBe(true);
    expect(
      ["running", "proposed", "approved", "executing", "fix_pr_opened", "verified", "merging"].some(isTerminal),
    ).toBe(false);
  });
});
