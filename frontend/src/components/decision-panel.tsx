"use client";

import { useActionState, useEffect, useRef } from "react";

import { approveProposal, rejectProposal } from "@/app/actions";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { IDLE } from "@/lib/action-state";

interface Props {
  incidentId: string;
  proposalId: string;
  // The hash of the diff that is on the page, so that the approval is for exactly this
  proposalHash: string;
}

// Shown to approvers only, and only while the proposal waits for a decision.
// One decision per page: once either button is clicked, both stay locked until
// the API answers, and for good after it accepts.
export function DecisionPanel({ incidentId, proposalId, proposalHash }: Props) {
  const [approved, approve, approving] = useActionState(approveProposal, IDLE);
  const [rejected, reject, rejecting] = useActionState(rejectProposal, IDLE);
  const submitted = useRef(false);
  const locked = approving || rejecting || approved.done || rejected.done;

  // A refusal frees the buttons again; an acceptance never does
  const error = approved.error ?? rejected.error;
  useEffect(() => {
    if (error) submitted.current = false;
  }, [error, approved, rejected]);

  // Stops a second click before React has had time to disable the button
  function once(event: React.FormEvent): void {
    if (submitted.current) event.preventDefault();
    else submitted.current = true;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start gap-6">
        <form action={approve} onSubmit={once} className="space-y-2">
          <input type="hidden" name="incident_id" value={incidentId} />
          <input type="hidden" name="proposal_id" value={proposalId} />
          <input type="hidden" name="proposal_hash" value={proposalHash} />
          <Button type="submit" disabled={locked}>
            {approving ? "Approving…" : "Approve This Change"}
          </Button>
        </form>
        <form action={reject} onSubmit={once} className="min-w-64 flex-1 space-y-2">
          <input type="hidden" name="incident_id" value={incidentId} />
          <Label htmlFor="reason">Reason for Rejecting</Label>
          <textarea
            id="reason"
            name="reason"
            required
            maxLength={1000}
            rows={2}
            autoComplete="off"
            placeholder="Why is this fix not right…"
            className="w-full rounded-lg border border-input bg-transparent px-2.5 py-1.5 text-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          />
          <Button type="submit" variant="outline" disabled={locked}>
            {rejecting ? "Rejecting…" : "Reject"}
          </Button>
        </form>
      </div>
      <p role="alert" aria-live="polite" className="min-h-5 text-sm text-destructive">
        {error}
      </p>
      {approved.done || rejected.done ? (
        <p role="status" className="text-sm text-muted-foreground">
          Decision recorded. The page is updating…
        </p>
      ) : null}
    </div>
  );
}
