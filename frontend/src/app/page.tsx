import { IncidentList } from "@/components/incident/incident-list";
import { ReportForm } from "@/components/report-form";
import { apiGet, getMe } from "@/lib/api";
import { canReport } from "@/lib/roles";
import type { IncidentSummary } from "@/lib/types";

export const metadata = { title: "Incidents · PipelineMedic" };

export default async function IncidentsPage() {
  const [incidents, me] = await Promise.all([
    apiGet<IncidentSummary[]>("/incidents?limit=100"),
    getMe(),
  ]);
  return (
    <div className="space-y-4">
      <h1 className="text-balance text-2xl font-semibold">Incidents</h1>
      {canReport(me.role) ? <ReportForm /> : null}
      <IncidentList incidents={incidents} />
    </div>
  );
}
