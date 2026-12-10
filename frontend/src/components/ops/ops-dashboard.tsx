import { StatusBadge } from "@/components/status-badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatCost, formatCount, formatDuration, formatRate } from "@/lib/format";
import type { DurationStat, OpsSummary } from "@/lib/types";

// Charts here are plain HTML: no chart library to patch, and every bar has its
// number next to it, so nothing depends on colour or on seeing the bar.

function Panel({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2 className="text-base">{title}</h2>
        </CardTitle>
        {description ? <CardDescription>{description}</CardDescription> : null}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

function Figure({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
      {note ? <dd className="text-xs text-muted-foreground tabular-nums">{note}</dd> : null}
    </div>
  );
}

// A horizontal bar for each status. The bar is a hint; the number is the answer
export function StatusBars({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts).filter(([, n]) => n > 0);
  const max = Math.max(1, ...entries.map(([, n]) => n));
  if (entries.length === 0) {
    return <p className="text-sm text-muted-foreground">No incidents yet.</p>;
  }
  return (
    <ul className="space-y-2" aria-label="Incidents by status">
      {entries.map(([status, count]) => (
        <li key={status} className="grid grid-cols-[10rem_1fr_3rem] items-center gap-3 text-sm">
          <StatusBadge status={status} />
          <div className="h-3 rounded-full bg-muted" aria-hidden="true">
            <div
              className="h-3 rounded-full bg-primary"
              style={{ width: `${Math.max(2, (count / max) * 100)}%` }}
            />
          </div>
          <span className="text-right tabular-nums">{formatCount(count)}</span>
        </li>
      ))}
    </ul>
  );
}

function DurationFigure({
  title,
  stat,
  description,
}: {
  title: string;
  stat: DurationStat;
  description: string;
}) {
  return (
    <Panel title={title} description={description}>
      {stat.count === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing measured yet.</p>
      ) : (
        <dl className="grid grid-cols-3 gap-3">
          <Figure label="Median" value={formatDuration(stat.median)} />
          <Figure label="Slowest 10%" value={formatDuration(stat.p90)} />
          <Figure label="Incidents" value={formatCount(stat.count)} />
        </dl>
      )}
    </Panel>
  );
}

// Calls today against the daily cap. role="meter" says it in words to a screen reader
export function CapMeter({ used, cap }: { used: number; cap: number }) {
  const share = cap > 0 ? Math.min(1, used / cap) : 0;
  const tone = share >= 0.9 ? "bg-red-500" : share >= 0.7 ? "bg-amber-500" : "bg-primary";
  return (
    <div className="space-y-2">
      <p className="text-2xl font-semibold tabular-nums">
        {formatCount(used)} <span className="text-base font-normal text-muted-foreground">of {formatCount(cap)} calls</span>
      </p>
      <div
        role="meter"
        aria-label="Model calls today"
        aria-valuemin={0}
        aria-valuemax={cap}
        aria-valuenow={Math.min(used, cap)}
        className="h-3 rounded-full bg-muted"
      >
        <div className={`h-3 rounded-full ${tone}`} style={{ width: `${share * 100}%` }} />
      </div>
    </div>
  );
}

type Day = OpsSummary["model"]["tokens_per_day"][number];

// Tokens in and out for each of the last days, stacked, with the table underneath
export function TokensPerDay({ days }: { days: Day[] }) {
  const max = Math.max(1, ...days.map((d) => d.prompt_tokens + d.completion_tokens));
  return (
    <div className="space-y-3">
      <div className="flex h-32 items-end gap-1" role="img" aria-label="Tokens per day, as a table below">
        {days.map((day) => {
          const total = day.prompt_tokens + day.completion_tokens;
          return (
            <div
              key={day.date}
              className="flex h-full flex-1 flex-col justify-end"
              title={`${day.date}: ${formatCount(total)} tokens`}
            >
              <div className="bg-sky-500/70" style={{ height: `${(day.completion_tokens / max) * 100}%` }} />
              <div className="bg-primary" style={{ height: `${(day.prompt_tokens / max) * 100}%` }} />
            </div>
          );
        })}
      </div>
      <p className="flex gap-4 text-xs text-muted-foreground">
        <span><span className="mr-1 inline-block size-2 bg-primary" aria-hidden="true" />In (prompt)</span>
        <span><span className="mr-1 inline-block size-2 bg-sky-500/70" aria-hidden="true" />Out (reply)</span>
        <span>Last {days.length} days, UTC</span>
      </p>
      <details>
        <summary className="cursor-pointer text-sm underline-offset-4 hover:underline">Show as a table</summary>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Day (UTC)</TableHead>
              <TableHead className="text-right">Calls</TableHead>
              <TableHead className="text-right">Tokens in</TableHead>
              <TableHead className="text-right">Tokens out</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {[...days].reverse().map((day) => (
              <TableRow key={day.date} className="tabular-nums">
                <TableCell>{day.date}</TableCell>
                <TableCell className="text-right">{formatCount(day.calls)}</TableCell>
                <TableCell className="text-right">{formatCount(day.prompt_tokens)}</TableCell>
                <TableCell className="text-right">{formatCount(day.completion_tokens)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </details>
    </div>
  );
}

export function OpsDashboard({ summary }: { summary: OpsSummary }) {
  const { incidents, durations_seconds: times, rates, model } = summary;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <Panel title="Incidents by Status" description={`${formatCount(incidents.total)} in all`}>
          <StatusBars counts={incidents.by_status} />
        </Panel>
        <Panel
          title="Outcomes"
          description="Fix rate: resolved of the incidents that are over. Escalation rate: escalated of the incidents the agent has finished with."
        >
          <dl className="grid grid-cols-2 gap-3">
            <Figure
              label="Fix rate"
              value={formatRate(rates.fix_rate)}
              note={`${rates.resolved} of ${rates.over} over`}
            />
            <Figure
              label="Escalation rate"
              value={formatRate(rates.escalation_rate)}
              note={`${rates.escalated} of ${rates.diagnosed} diagnosed`}
            />
          </dl>
        </Panel>
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        <DurationFigure
          title="MTTR"
          stat={times.mttr}
          description="From the incident being reported to its CI being green after the merge."
        />
        <DurationFigure
          title="Waiting for Approval"
          stat={times.approval_wait}
          description="From the proposal being stored to a person's decision."
        />
        <DurationFigure
          title="Approval to Resolved"
          stat={times.approval_to_resolved}
          description="From an approval to the resolved state."
        />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Panel
          title="Model Calls Today"
          description={`UTC day. The cap is ${model.daily_cap} a day and ${model.per_incident_cap} for each incident.`}
        >
          <CapMeter used={model.calls_today} cap={model.daily_cap} />
        </Panel>
        <Panel title="Model Use, All Time" description="Cost is estimated from the price table in the agent.">
          <dl className="grid grid-cols-2 gap-3">
            <Figure label="Calls" value={formatCount(model.totals.calls)} />
            <Figure
              label="Est. cost"
              value={formatCost(model.totals.cost_usd, model.totals.unpriced_calls)}
            />
            <Figure label="Tokens in" value={formatCount(model.totals.prompt_tokens)} />
            <Figure label="Tokens out" value={formatCount(model.totals.completion_tokens)} />
          </dl>
        </Panel>
      </div>
      <Panel title="Tokens per Day">
        <TokensPerDay days={model.tokens_per_day} />
      </Panel>
    </div>
  );
}
