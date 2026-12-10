import {
  LiveAlert,
  LiveAuditTimeline,
  LiveConnection,
  LiveIncident,
  LiveProgress,
  LiveStatusBadge,
} from "@/components/live-incident";
import {
  Approvals,
  Decision,
  ExecutionPanel,
  Guardrail,
  Matches,
  ModelUsage,
  PastIncidents,
  ProposedFix,
  RootCause,
} from "@/components/incident/sections";
import { apiGet, getMe } from "@/lib/api";
import { LocalTime } from "@/components/local-time";
import { phoenixUrl } from "@/lib/config";
import { shortHash, traceUrl } from "@/lib/format";
import type { AuditEntry, IncidentDetail } from "@/lib/types";
import Link from "next/link";

export const metadata = { title: "Incident · PipelineMedic" };

export default async function IncidentPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const encoded = encodeURIComponent(id);
  const [incident, audit, me] = await Promise.all([
    apiGet<IncidentDetail>(`/incidents/${encoded}`),
    apiGet<AuditEntry[]>(`/incidents/${encoded}/audit`),
    getMe(),
  ]);
  // The newest proposal is the one in force
  const proposal = incident.proposals.at(-1);
  // Root Cause already shows the model's reason; show this one only when it
  // says something else (for example, why an execution failed)
  const modelReason = proposal?.proposal?.reason ?? proposal?.reason;
  const trace = traceUrl(phoenixUrl(), proposal?.trace_id);
  const showReason = incident.reason !== "" && incident.reason !== modelReason;
  return (
    <LiveIncident
      incidentId={incident.id}
      initial={{ status: incident.status, execution: incident.execution, audit }}
    >
    <div className="space-y-6">
      <div className="space-y-2">
        <Link
          href="/"
          className="rounded-sm text-sm text-muted-foreground underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          ← All Incidents
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-balance text-2xl font-semibold tabular-nums">
            PR #{incident.pr_number}
          </h1>
          <LiveStatusBadge />
          <LiveConnection />
        </div>
        <LiveProgress />
        <LiveAlert />
        {showReason ? (
          <p className="break-words text-sm text-muted-foreground">{incident.reason}</p>
        ) : null}
        <p className="text-xs text-muted-foreground tabular-nums">
          Started by <span translate="no">{incident.created_by ?? "–"}</span> at{" "}
          <LocalTime iso={incident.created_at} />, PR
          commit <span className="font-mono" translate="no">{shortHash(incident.head_sha)}</span>
          {trace ? (
            <>
              {" · "}
              <a
                href={trace}
                target="_blank"
                rel="noreferrer"
                className="rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                View trace
              </a>
            </>
          ) : null}
        </p>
      </div>
      <RootCause proposal={proposal} />
      <Matches matches={proposal?.matches ?? []} />
      <PastIncidents proposal={proposal} />
      <ProposedFix proposal={proposal} />
      <Guardrail proposal={proposal} />
      <ModelUsage usage={incident.usage} calls={incident.model_calls} />
      <Decision
        incidentId={incident.id}
        incidentStatus={incident.status}
        proposal={proposal}
        role={me.role}
        executed={incident.execution !== null}
      />
      <Approvals decisions={incident.decisions} />
      <ExecutionPanel execution={incident.execution} />
      <LiveAuditTimeline />
    </div>
    </LiveIncident>
  );
}
