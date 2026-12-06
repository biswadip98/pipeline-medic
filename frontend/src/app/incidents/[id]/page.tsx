import { StatusBadge } from "@/components/status-badge";
import {
  Approvals,
  AuditTimeline,
  ExecutionPanel,
  Guardrail,
  Matches,
  ProposedFix,
  RootCause,
} from "@/components/incident/sections";
import { apiGet } from "@/lib/api";
import { formatTime, shortHash } from "@/lib/format";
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
  const [incident, audit] = await Promise.all([
    apiGet<IncidentDetail>(`/incidents/${encoded}`),
    apiGet<AuditEntry[]>(`/incidents/${encoded}/audit`),
  ]);
  // The newest proposal is the one in force
  const proposal = incident.proposals.at(-1);
  return (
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
          <StatusBadge status={incident.status} />
        </div>
        <p className="break-words text-sm text-muted-foreground">{incident.reason}</p>
        <p className="text-xs text-muted-foreground tabular-nums">
          Started by <span translate="no">{incident.created_by ?? "–"}</span> at{" "}
          <time dateTime={incident.created_at}>{formatTime(incident.created_at)}</time>, PR
          commit <span className="font-mono" translate="no">{shortHash(incident.head_sha)}</span>
        </p>
      </div>
      <RootCause proposal={proposal} />
      <Matches matches={proposal?.matches ?? []} />
      <ProposedFix proposal={proposal} />
      <Guardrail proposal={proposal} />
      <Approvals decisions={incident.decisions} />
      <ExecutionPanel execution={incident.execution} />
      <AuditTimeline entries={audit} />
    </div>
  );
}
