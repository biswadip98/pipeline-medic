import { DeleteMemory } from "@/components/delete-memory";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, apiGet, getMe } from "@/lib/api";
import { shortHash } from "@/lib/format";
import { canManageMemory } from "@/lib/roles";
import type { MemoryRecord } from "@/lib/types";

export const metadata = { title: "Memories · PipelineMedic" };

export default async function MemoriesPage() {
  const me = await getMe();
  // Only a hint (the API refuses anyone else), but nobody else needs the page
  if (!canManageMemory(me.role)) {
    return (
      <div className="space-y-2">
        <h1 className="text-balance text-2xl font-semibold">Memories</h1>
        <p className="text-sm text-muted-foreground">Only admins can see and delete memories.</p>
      </div>
    );
  }
  let memories: MemoryRecord[] = [];
  let unavailable = false;
  try {
    memories = await apiGet<MemoryRecord[]>("/memories");
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) unavailable = true;
    else throw error;
  }
  return (
    <div className="space-y-4">
      <h1 className="text-balance text-2xl font-semibold">Memories</h1>
      <p className="text-sm text-muted-foreground">
        Resolved incidents kept for later diagnoses. Written by the application only, after an
        approved fix has green CI. Deleting one is recorded in the audit log.
      </p>
      {unavailable ? (
        <p role="alert" className="text-sm text-destructive">
          Memory is not available right now. Diagnosis works without it.
        </p>
      ) : memories.length === 0 ? (
        <p className="text-sm text-muted-foreground">No memories yet.</p>
      ) : (
        <ul className="space-y-3">
          {memories.map((memory) => (
            <li key={memory.id}>
              <Card>
                <CardHeader>
                  <CardTitle>
                    <h2 className="text-base">
                      <span translate="no">{memory.runbook_id ?? "No runbook"}</span>
                      {memory.service ? <> · <span translate="no">{memory.service}</span></> : null}
                    </h2>
                  </CardTitle>
                  <CardDescription>
                    Incident <span className="font-mono" translate="no">{shortHash(memory.incident_id)}</span>
                    {memory.approver ? <> · approved by <span translate="no">{memory.approver}</span></> : null}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <pre className="whitespace-pre-wrap break-words font-mono text-xs text-muted-foreground">
                    {memory.text}
                  </pre>
                  <DeleteMemory id={memory.id} />
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
