import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  LiveAlert,
  LiveAuditTimeline,
  LiveConnection,
  LiveIncident,
  LiveProgress,
  LiveStatusBadge,
  type LiveInitial,
} from "@/components/live-incident";
import type { AuditEntry } from "@/lib/types";

// Stable, like the real router: a new object each render would reconnect each time
const router = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/app/actions", () => ({ approveProposal: vi.fn(), rejectProposal: vi.fn() }));

class FakeSource {
  static all: FakeSource[] = [];
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  readyState = 0;
  closed = false;
  private listeners = new Map<string, ((event: Event) => void)[]>();
  constructor(readonly url: string) {
    FakeSource.all.push(this);
  }
  addEventListener(type: string, listener: (event: Event) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }
  close() {
    this.closed = true;
    this.readyState = 2;
  }
  emit(type: string, data?: unknown) {
    const event = new MessageEvent(type, { data: JSON.stringify(data) });
    for (const listener of this.listeners.get(type) ?? []) listener(event);
  }
  open() {
    this.readyState = 1;
    this.emit("open");
  }
  fail(state: 0 | 2) {
    this.readyState = state;
    this.emit("error");
  }
}

const entry = (id: number, action: string): AuditEntry => ({
  id,
  time: "2026-12-05T05:36:07Z",
  actor: "app",
  action,
  details: {},
});

const INITIAL: LiveInitial = {
  status: "approved",
  execution: null,
  audit: [entry(3, "approval.approved"), entry(5, "execution.started")],
};

function show(initial: LiveInitial = INITIAL) {
  return render(
    <LiveIncident incidentId="inc-1" initial={initial}>
      <LiveStatusBadge />
      <LiveConnection />
      <LiveProgress />
      <LiveAlert />
      <LiveAuditTimeline />
    </LiveIncident>,
  );
}

const latest = () => FakeSource.all[FakeSource.all.length - 1];

beforeEach(() => {
  vi.useFakeTimers();
  FakeSource.all = [];
  router.refresh.mockClear();
  vi.stubGlobal("EventSource", FakeSource);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("LiveIncident", () => {
  it("opens the stream through this site, after the newest row it already has", () => {
    show();
    expect(FakeSource.all).toHaveLength(1);
    expect(latest().url).toBe("/incidents/inc-1/events?after=5");
    expect(screen.queryByText("● Live")).toBeNull();
    act(() => latest().open());
    expect(screen.getByText("● Live")).toBeInTheDocument();
  });

  it("does not open a stream for an incident that has finished", () => {
    show({ ...INITIAL, status: "resolved" });
    expect(FakeSource.all).toHaveLength(0);
  });

  it("moves the badge and the progress line when the state changes", () => {
    show();
    act(() => latest().open());
    expect(screen.getAllByText("Approved").length).toBeGreaterThan(0);
    act(() =>
      latest().emit("state", {
        status: "fix_pr_opened",
        execution: { status: "fix_pr_opened", pr_number: 14, ci_state: "pending" },
      }),
    );
    expect(screen.getByText("Fix PR open")).toBeInTheDocument();
    const items = screen.getAllByRole("listitem").filter((li) => li.dataset.state);
    expect(items.map((li) => li.dataset.state)).toEqual(["done", "done", "done", "active", "pending", "pending", "pending"]);
    act(() => latest().emit("state", { status: "merging", execution: { status: "merging", pr_number: 14, ci_state: "success", merge_sha: null, target_ci_state: null } }));
    expect(screen.getAllByText("Merging").length).toBeGreaterThan(0);
    act(() => latest().emit("state", { status: "resolved", execution: { status: "resolved", pr_number: 14, ci_state: "success", merge_sha: "c".repeat(40), target_ci_state: "success" } }));
    expect(screen.getAllByText("Resolved").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("listitem").filter((li) => li.dataset.state === "done")).toHaveLength(7);
  });

  it("shows a clear alert, and no revert, when CI is red after the merge", () => {
    show();
    act(() => latest().open());
    expect(screen.queryByRole("alert")).toBeNull();
    act(() =>
      latest().emit("state", {
        status: "failed_after_merge",
        execution: { status: "failed_after_merge", pr_number: 14, ci_state: "success", merge_sha: "c".repeat(40), target_ci_state: "failure" },
      }),
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Failed after merge: needs a person");
    expect(alert).toHaveTextContent("does not revert");
    expect(alert).toHaveTextContent("ccccccc");
    expect(screen.queryByRole("button", { name: /revert/i })).toBeNull();
  });

  it("adds new audit rows once, in order", () => {
    show();
    act(() => latest().open());
    act(() => {
      latest().emit("audit", entry(7, "execution.pr_opened"));
      latest().emit("audit", entry(7, "execution.pr_opened"));
      latest().emit("audit", entry(6, "execution.pushed"));
    });
    const names = screen.getAllByText(/^(approval|execution)\./).map((node) => node.textContent);
    expect(names).toEqual([
      "approval.approved",
      "execution.started",
      "execution.pushed",
      "execution.pr_opened",
    ]);
  });

  it("refreshes the server-rendered parts once for a burst of events", () => {
    show();
    act(() => latest().open());
    // the reconnect refresh (see "whatever happened while we were away")
    act(() => vi.advanceTimersByTime(10));
    router.refresh.mockClear();
    act(() => {
      latest().emit("state", { status: "executing", execution: null });
      latest().emit("state", { status: "fix_pr_opened", execution: null });
    });
    expect(router.refresh).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(400));
    expect(router.refresh).toHaveBeenCalledTimes(1);
  });

  it("lets the browser retry by itself, and says so", () => {
    show();
    act(() => latest().open());
    act(() => latest().fail(0));
    expect(screen.getByText("Reconnecting…")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(20000));
    expect(FakeSource.all).toHaveLength(1);
  });

  it("opens a new stream by itself when the old one is closed, with a growing wait", () => {
    show();
    act(() => latest().fail(2));
    expect(FakeSource.all).toHaveLength(1);
    act(() => vi.advanceTimersByTime(999));
    expect(FakeSource.all).toHaveLength(1);
    act(() => vi.advanceTimersByTime(1));
    expect(FakeSource.all).toHaveLength(2);
    act(() => latest().fail(2));
    act(() => vi.advanceTimersByTime(1999));
    expect(FakeSource.all).toHaveLength(2);
    act(() => vi.advanceTimersByTime(1));
    expect(FakeSource.all).toHaveLength(3);
    // after a good connection the wait starts again from one second
    act(() => latest().open());
    act(() => latest().fail(2));
    act(() => vi.advanceTimersByTime(1000));
    expect(FakeSource.all).toHaveLength(4);
  });

  it("asks the server to look again when a stream is refused (for example, signed out)", () => {
    show();
    router.refresh.mockClear();
    act(() => latest().fail(2));
    expect(router.refresh).toHaveBeenCalled();
  });

  it("closes the stream when the page goes away, and stops retrying", () => {
    const view = show();
    act(() => latest().fail(2));
    view.unmount();
    act(() => vi.advanceTimersByTime(30000));
    expect(FakeSource.all).toHaveLength(1);
    expect(FakeSource.all[0].closed).toBe(true);
  });

  it("starts watching again if a failed incident is approved again", () => {
    const view = show({ ...INITIAL, status: "failed", execution: null });
    expect(FakeSource.all).toHaveLength(0);
    view.rerender(
      <LiveIncident incidentId="inc-1" initial={{ ...INITIAL, status: "approved" }}>
        <LiveStatusBadge />
      </LiveIncident>,
    );
    expect(FakeSource.all).toHaveLength(1);
  });
});
