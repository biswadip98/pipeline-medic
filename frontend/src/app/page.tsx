import { IncidentList } from "@/components/incident/incident-list";
import { apiGet } from "@/lib/api";
import type { IncidentSummary } from "@/lib/types";

export const metadata = { title: "Incidents · PipelineMedic" };

export default async function IncidentsPage() {
  const incidents = await apiGet<IncidentSummary[]>("/incidents?limit=100");
  return (
    <div className="space-y-4">
      <h1 className="text-balance text-2xl font-semibold">Incidents</h1>
      <IncidentList incidents={incidents} />
    </div>
  );
}
