"use client";

import { useRouter } from "next/navigation";
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { AuditTimeline } from "@/components/incident/sections";
import { ProgressLine } from "@/components/progress-line";
import { StatusBadge } from "@/components/status-badge";
import { isTerminal, progressSteps, type LiveExecution } from "@/lib/progress";
import type { AuditEntry } from "@/lib/types";

export type Connection = "live" | "reconnecting" | "off";

export interface LiveInitial {
  status: string;
  execution: LiveExecution | null;
  audit: AuditEntry[];
}

interface LiveValue extends LiveInitial {
  connection: Connection;
}

const LiveContext = createContext<LiveValue | null>(null);

function useLive(): LiveValue {
  const value = useContext(LiveContext);
  if (!value) throw new Error("used outside LiveIncident");
  return value;
}

const RETRY_START_MS = 1000;
const RETRY_MAX_MS = 15000;
// Waits a moment so that a burst of events makes one refresh, not ten
const REFRESH_DELAY_MS = 300;

function merge(current: AuditEntry[], incoming: AuditEntry[]): AuditEntry[] {
  const byId = new Map(current.map((entry) => [entry.id, entry]));
  for (const entry of incoming) byId.set(entry.id, entry);
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

function parse<T>(event: Event): T | null {
  try {
    return JSON.parse((event as MessageEvent<string>).data) as T;
  } catch {
    return null;
  }
}

// Receives the page's own data first, then the stream's changes. The stream
// goes through this site's server, which adds the token: nothing secret is here.
export function LiveIncident({
  incidentId,
  initial,
  children,
}: {
  incidentId: string;
  initial: LiveInitial;
  children: ReactNode;
}) {
  const router = useRouter();
  const [state, setState] = useState<LiveInitial>(initial);
  const [connection, setConnection] = useState<Connection>("off");
  const lastId = useRef(Math.max(0, ...initial.audit.map((entry) => entry.id)));
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  // The page was refreshed from the server: its data is the newest we have
  const [seen, setSeen] = useState(initial);
  if (seen !== initial) {
    setSeen(initial);
    setState((now) => ({ ...initial, audit: merge(now.audit, initial.audit) }));
  }

  const watching = !isTerminal(state.status);

  useEffect(() => {
    if (!watching) return;
    let source: EventSource | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let delay = RETRY_START_MS;
    let stopped = false;

    const scheduleRefresh = (wait = REFRESH_DELAY_MS) => {
      clearTimeout(refreshTimer.current);
      refreshTimer.current = setTimeout(() => router.refresh(), wait);
    };

    const open = () => {
      source = new EventSource(`/incidents/${incidentId}/events?after=${lastId.current}`);
      source.addEventListener("open", () => {
        delay = RETRY_START_MS;
        setConnection("live");
        // Whatever happened while we were away
        scheduleRefresh(0);
      });
      source.addEventListener("state", (event) => {
        const data = parse<{ status: string; execution: LiveExecution | null }>(event);
        if (!data) return;
        setState((now) => ({ ...now, status: data.status, execution: data.execution }));
        // The execution box and approvals come from the server page
        scheduleRefresh(isTerminal(data.status) ? 1000 : REFRESH_DELAY_MS);
      });
      source.addEventListener("audit", (event) => {
        const entry = parse<AuditEntry>(event);
        if (!entry) return;
        lastId.current = Math.max(lastId.current, entry.id);
        setState((now) => ({ ...now, audit: merge(now.audit, [entry]) }));
      });
      source.addEventListener("error", () => {
        setConnection("reconnecting");
        // CONNECTING: the browser retries by itself. CLOSED (an error answer,
        // such as a sign-out): we open a new one, and a refresh sends a person
        // whose token ended to the login page
        if (source?.readyState === EventSource.CLOSED && !stopped) {
          source.close();
          router.refresh();
          retry = setTimeout(open, delay);
          delay = Math.min(delay * 2, RETRY_MAX_MS);
        }
      });
    };

    open();
    return () => {
      stopped = true;
      clearTimeout(retry);
      source?.close();
      setConnection("off");
    };
  }, [incidentId, watching, router]);

  useEffect(() => () => clearTimeout(refreshTimer.current), []);

  return (
    <LiveContext.Provider value={{ ...state, connection }}>{children}</LiveContext.Provider>
  );
}

export function LiveStatusBadge() {
  return <StatusBadge status={useLive().status} />;
}

export function LiveConnection() {
  const { connection } = useLive();
  return (
    <span role="status" aria-live="polite" className="text-xs text-muted-foreground">
      {connection === "live"
        ? "● Live"
        : connection === "reconnecting"
          ? "Reconnecting…"
          : ""}
    </span>
  );
}

export function LiveProgress() {
  const { status, execution } = useLive();
  const steps = progressSteps(status, execution);
  return steps ? <ProgressLine steps={steps} /> : null;
}

// The one outcome a person must act on: the fix is merged and CI is red. The app
// never reverts (D40), so this says so plainly and points at the PR
export function LiveAlert() {
  const { status, execution } = useLive();
  if (status !== "failed_after_merge") return null;
  return (
    <div
      role="alert"
      className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-800 dark:text-red-200"
    >
      <p className="font-medium">Failed after merge: needs a person.</p>
      <p>
        The approved fix was merged into{" "}
        <span className="font-mono" translate="no">
          the PR&apos;s branch
        </span>
        , but CI on it is red
        {execution?.merge_sha ? (
          <>
            {" "}
            (commit{" "}
            <span className="font-mono" translate="no">
              {execution.merge_sha.slice(0, 7)}
            </span>
            )
          </>
        ) : null}
        . Nothing was undone: PipelineMedic does not revert. Look at the PR on GitHub and
        decide whether to fix forward or revert.
      </p>
    </div>
  );
}

export function LiveAuditTimeline() {
  return <AuditTimeline entries={useLive().audit} />;
}
