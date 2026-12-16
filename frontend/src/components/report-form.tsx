"use client";

import Link from "next/link";
import { useActionState } from "react";

import { reportIncident } from "@/app/actions";
import { LocalTime } from "@/components/local-time";
import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { IDLE } from "@/lib/action-state";

// The agent runs while this waits (up to about a minute), so the button stays
// locked until the answer comes back: one click, one incident.
// If an incident for the same PR and commit exists, the first click only shows it;
// a second click ("Report Anyway") makes the new one.
export function ReportForm() {
  const [state, action, pending] = useActionState(reportIncident, IDLE);
  const duplicates = state.duplicates ?? [];
  const held = duplicates.length > 0;
  return (
    <form action={action} className="flex flex-wrap items-end gap-3 rounded-lg border p-4">
      <div className="space-y-2">
        <Label htmlFor="pr">Pull Request Number</Label>
        <Input
          id="pr"
          name="pr"
          type="number"
          inputMode="numeric"
          min={1}
          step={1}
          required
          autoComplete="off"
          placeholder="13…"
          // A form resets after an action: keep the number the warning is about
          defaultValue={state.pr}
          className="w-40"
        />
      </div>
      {/* The warning is for this PR only: another number is checked again */}
      {held ? <input type="hidden" name="confirm_pr" value={state.pr} /> : null}
      <Button type="submit" disabled={pending}>
        {pending
          ? "Diagnosing… (up to a minute)"
          : held
            ? "Report Anyway"
            : "Report Incident"}
      </Button>
      {held ? (
        <div
          role="alert"
          className="w-full space-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm"
        >
          <p className="font-medium">
            PR #{state.pr} already has {duplicates.length === 1 ? "an incident" : "incidents"}{" "}
            for its current commit.
          </p>
          <ul className="space-y-1">
            {duplicates.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-2">
                <Link
                  href={`/incidents/${item.id}`}
                  className="underline underline-offset-4"
                >
                  Open it
                </Link>
                <StatusBadge status={item.status} />
                <span className="tabular-nums text-muted-foreground">
                  <LocalTime iso={item.created_at} />
                </span>
              </li>
            ))}
          </ul>
          <p className="text-muted-foreground">
            A second report runs the agent again on the same code. Use Run Again on the
            existing incident if you only need a new proposal.
          </p>
        </div>
      ) : null}
      <p role="status" aria-live="polite" className="w-full min-h-5 text-sm text-destructive">
        {state.error}
      </p>
    </form>
  );
}
