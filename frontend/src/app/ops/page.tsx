import { OpsDashboard } from "@/components/ops/ops-dashboard";
import { LocalTime } from "@/components/local-time";
import { apiGet } from "@/lib/api";
import type { OpsSummary } from "@/lib/types";

export const metadata = { title: "Ops · PipelineMedic" };

// Every signed-in role may read it: counts and times only, no log or code
export default async function OpsPage() {
  const summary = await apiGet<OpsSummary>("/ops/summary");
  return (
    <div className="space-y-4">
      <div className="space-y-1">
        <h1 className="text-balance text-2xl font-semibold">Ops</h1>
        <p className="text-sm text-muted-foreground tabular-nums">
          How PipelineMedic is doing. Read from the database at <LocalTime iso={summary.generated_at} />.
          Reload to refresh.
        </p>
      </div>
      <OpsDashboard summary={summary} />
    </div>
  );
}
