import Link from "next/link";

import { StatusBadge } from "@/components/status-badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatTime } from "@/lib/format";
import type { IncidentSummary } from "@/lib/types";

export function IncidentList({ incidents }: { incidents: IncidentSummary[] }) {
  if (incidents.length === 0) {
    return (
      <p className="rounded-lg border border-dashed p-8 text-center text-sm text-muted-foreground">
        No incidents yet. Start one with <code translate="no">POST /incidents</code> and it
        will show up here.
      </p>
    );
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Pull Request</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Runbook</TableHead>
          <TableHead>Created By</TableHead>
          <TableHead>Created</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {incidents.map((incident) => (
          <TableRow key={incident.id}>
            <TableCell className="font-medium tabular-nums">
              <Link
                href={`/incidents/${incident.id}`}
                className="rounded-sm underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                PR #{incident.pr_number}
              </Link>
            </TableCell>
            <TableCell>
              <StatusBadge status={incident.status} />
            </TableCell>
            <TableCell translate="no">{incident.runbook_id ?? "–"}</TableCell>
            <TableCell translate="no">{incident.created_by ?? "–"}</TableCell>
            <TableCell className="tabular-nums text-muted-foreground">
              <time dateTime={incident.created_at}>{formatTime(incident.created_at)}</time>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
