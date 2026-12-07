"use client";

import { useActionState } from "react";

import { rerunIncident } from "@/app/actions";
import { Button } from "@/components/ui/button";
import { IDLE } from "@/lib/action-state";

// Starts the agent again on the same incident. Nothing is approved or executed by
// this: the new proposal waits for its own approval.
export function RerunButton({ incidentId }: { incidentId: string }) {
  const [state, run, running] = useActionState(rerunIncident, IDLE);
  return (
    <form action={run} className="space-y-2">
      <input type="hidden" name="incident_id" value={incidentId} />
      <Button type="submit" disabled={running || state.done}>
        {running ? "Running…" : "Run Again"}
      </Button>
      <p role="alert" aria-live="polite" className="min-h-5 text-sm text-destructive">
        {state.error}
      </p>
    </form>
  );
}
