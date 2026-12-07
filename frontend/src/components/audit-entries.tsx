"use client";

import { useState } from "react";

import { LocalTime } from "@/components/local-time";
import { Button } from "@/components/ui/button";
import type { AuditEntry } from "@/lib/types";

// Someone looking at the incident: real audit rows, but not part of its story
export const READING_ACTIONS: readonly string[] = [
  "incident.viewed",
  "incident.audit_viewed",
  "incident.events_opened",
];

// details are small key/value facts; they are shown as text, cut short
function summarise(details: Record<string, unknown>): string {
  const text = Object.entries(details)
    .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(", ");
  return text.length > 240 ? `${text.slice(0, 240)}…` : text;
}

// Hides the "someone looked" rows by default. They stay in the audit log; this
// only keeps the timeline readable, and "Show all" brings them back.
export function AuditEntries({ entries }: { entries: AuditEntry[] }) {
  const [all, setAll] = useState(false);
  const hidden = entries.filter((entry) => READING_ACTIONS.includes(entry.action)).length;
  const shown = all ? entries : entries.filter((entry) => !READING_ACTIONS.includes(entry.action));
  return (
    <div className="space-y-3">
      {hidden > 0 ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-pressed={all}
          onClick={() => setAll((now) => !now)}
        >
          {all ? "Hide Views" : `Show All (${hidden} Hidden)`}
        </Button>
      ) : null}
      <ol className="space-y-3 border-l pl-4">
        {shown.map((entry) => (
          <li key={entry.id} className="text-sm">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium" translate="no">
                {entry.action}
              </span>
              <span className="text-muted-foreground" translate="no">
                by {entry.actor}
              </span>
              <span className="text-xs text-muted-foreground tabular-nums">
                <LocalTime iso={entry.time} />
              </span>
            </div>
            {Object.keys(entry.details).length > 0 ? (
              <p className="break-words font-mono text-xs text-muted-foreground" translate="no">
                {summarise(entry.details)}
              </p>
            ) : null}
          </li>
        ))}
      </ol>
    </div>
  );
}
