"use client";

import { useActionState } from "react";

import { reportIncident } from "@/app/actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { IDLE } from "@/lib/action-state";

// The agent runs while this waits (up to about a minute), so the button stays
// locked until the answer comes back: one click, one incident.
export function ReportForm() {
  const [state, action, pending] = useActionState(reportIncident, IDLE);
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
          className="w-40"
        />
      </div>
      <Button type="submit" disabled={pending}>
        {pending ? "Diagnosing… (up to a minute)" : "Report Incident"}
      </Button>
      <p role="status" aria-live="polite" className="w-full min-h-5 text-sm text-destructive">
        {state.error}
      </p>
    </form>
  );
}
