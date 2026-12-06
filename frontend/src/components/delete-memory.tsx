"use client";

import { useActionState } from "react";

import { deleteMemory } from "@/app/actions";
import { Button } from "@/components/ui/button";
import { IDLE } from "@/lib/action-state";

// One memory, one delete. Asks first, because the memory cannot be brought back
export function DeleteMemory({ id }: { id: string }) {
  const [state, action, pending] = useActionState(deleteMemory, IDLE);
  return (
    <form
      action={action}
      onSubmit={(event) => {
        if (!window.confirm("Delete this memory? This cannot be undone.")) event.preventDefault();
      }}
      className="space-y-1"
    >
      <input type="hidden" name="memory_id" value={id} />
      <Button type="submit" variant="outline" size="sm" disabled={pending || state.done}>
        {pending ? "Deleting…" : state.done ? "Deleted" : "Delete"}
      </Button>
      <p role="status" aria-live="polite" className="text-xs text-destructive">
        {state.error}
      </p>
    </form>
  );
}
