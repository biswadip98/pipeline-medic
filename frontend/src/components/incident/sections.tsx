import { DecisionPanel } from "@/components/decision-panel";
import { AuditEntries } from "@/components/audit-entries";
import { DiffView } from "@/components/diff-view";
import { ExpiryGate } from "@/components/expiry-gate";
import { RerunButton } from "@/components/rerun-button";
import { ReasonBadge, StatusBadge, ToneBadge } from "@/components/status-badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import Link from "next/link";

import { LocalTime } from "@/components/local-time";
import {
  formatCost,
  formatCount,
  formatMillis,
  githubUrl,
  percent,
  shortHash,
} from "@/lib/format";
import { canDecide, canRerun } from "@/lib/roles";
import type {
  AuditEntry,
  Decision,
  Execution,
  ModelCall,
  ProposalRecord,
  RunbookMatch,
  Usage,
} from "@/lib/types";

function Section({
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
          <h2>{title}</h2>
        </CardTitle>
        {description ? <CardDescription>{description}</CardDescription> : null}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

const EMPTY = <p className="text-sm text-muted-foreground">{"Nothing here yet."}</p>;

export function RootCause({ proposal }: { proposal: ProposalRecord | undefined }) {
  const fix = proposal?.proposal;
  return (
    <Section title="Root Cause">
      {!proposal ? (
        EMPTY
      ) : fix ? (
        <div className="space-y-3 text-sm">
          <p className="text-pretty break-words">{fix.root_cause}</p>
          <p className="text-muted-foreground tabular-nums">
            Model confidence {percent(fix.confidence)}. {fix.reason}
          </p>
        </div>
      ) : (
        <div className="space-y-2 text-sm">
          <ToneBadge tone="warning">Escalated to a human</ToneBadge>
          <p>
            <ReasonBadge code={proposal.reason_code} label={proposal.reason_label} />
          </p>
          <p className="break-words text-muted-foreground">{proposal.reason}</p>
        </div>
      )}
    </Section>
  );
}

export function Matches({ matches }: { matches: RunbookMatch[] }) {
  return (
    <Section
      title="Runbook Matches"
      description="Found by searching the runbooks; a higher score is a closer match."
    >
      {matches.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No runbook matched, so the agent had to escalate instead of inventing a fix.
        </p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Runbook</TableHead>
              <TableHead>Section</TableHead>
              <TableHead className="text-right">Score</TableHead>
              <TableHead className="text-right">Similarity</TableHead>
              <TableHead>Log Signature</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {matches.map((match, index) => (
              <TableRow key={`${match.runbook_id}-${match.section ?? index}`}>
                <TableCell className="font-medium" translate="no">
                  {match.runbook_id}
                </TableCell>
                <TableCell className="max-w-64 truncate">{match.section ?? "–"}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {match.score.toFixed(3)}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {match.similarity === undefined ? "–" : match.similarity.toFixed(3)}
                </TableCell>
                <TableCell>
                  {match.signature === undefined ? "–" : match.signature ? "Found in log" : "Not found"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Section>
  );
}

export function ProposedFix({ proposal }: { proposal: ProposalRecord | undefined }) {
  const fix = proposal?.proposal;
  return (
    <Section
      title="Proposed Fix"
      description="An approval is for exactly this change. If it changes, it needs a new approval."
    >
      {!proposal || !fix ? (
        <p className="text-sm text-muted-foreground">No fix was proposed.</p>
      ) : (
        <div className="space-y-3">
          <DiffView diff={fix.fix_diff} />
          <dl className="grid gap-x-4 gap-y-1 text-xs sm:grid-cols-[auto_1fr]">
            <dt className="text-muted-foreground">Files</dt>
            <dd className="break-words font-mono" translate="no">
              {fix.files_changed.join(", ")}
            </dd>
            <dt className="text-muted-foreground">Proposal Hash</dt>
            <dd className="break-all font-mono" translate="no">
              {proposal.diff_sha256 ?? "–"}
            </dd>
            <dt className="text-muted-foreground">For Commit</dt>
            <dd className="font-mono" translate="no">
              {shortHash(proposal.head_sha)}
            </dd>
          </dl>
        </div>
      )}
    </Section>
  );
}

export function Guardrail({ proposal }: { proposal: ProposalRecord | undefined }) {
  let body: React.ReactNode = EMPTY;
  if (proposal) {
    if (proposal.outcome === "escalated" || !proposal.proposal) {
      body = (
        <p className="text-sm text-muted-foreground">
          Not applicable: there was no fix to check.
        </p>
      );
    } else if (proposal.guardrail_failures.length > 0) {
      body = (
        <div className="space-y-2 text-sm">
          <ToneBadge tone="danger">Blocked</ToneBadge>
          <ul className="list-disc space-y-1 pl-5">
            {proposal.guardrail_failures.map((failure) => (
              <li key={failure} className="break-words">
                {failure}
              </li>
            ))}
          </ul>
        </div>
      );
    } else {
      body = (
        <div className="space-y-2 text-sm">
          <ToneBadge tone="success">Passed</ToneBadge>
          <p className="text-muted-foreground">
            Same runbook, existing files under services/ only, small enough, and it applies
            to the PR’s code.
          </p>
        </div>
      );
    }
  }
  return <Section title="Guardrail Result">{body}</Section>;
}

// Buttons only for approvers, and only while a proposal waits. This is a
// convenience: the API refuses anyone else and every stale approval itself.
function Expired({
  incidentId,
  expiresAt,
  role,
}: {
  incidentId: string;
  expiresAt: string | null;
  role: string;
}) {
  return (
    <div className="space-y-3 text-sm">
      <p className="tabular-nums">
        <ToneBadge tone="warning">
          Expired{expiresAt ? <> at <LocalTime iso={expiresAt} /></> : null}
        </ToneBadge>
      </p>
      <p className="text-muted-foreground">
        This proposal can no longer be approved. Running the agent again checks the
        pull request&apos;s current commit and makes a new proposal.
      </p>
      <RunAgain incidentId={incidentId} role={role} />
    </div>
  );
}

function RunAgain({ incidentId, role }: { incidentId: string; role: string }) {
  return canRerun(role) ? (
    <RerunButton incidentId={incidentId} />
  ) : (
    <p className="text-sm text-muted-foreground">
      An investigator or approver can run it again. Your role (
      <span translate="no">{role}</span>) cannot.
    </p>
  );
}

export function Decision({
  incidentId,
  incidentStatus,
  proposal,
  role,
  executed = false,
}: {
  incidentId: string;
  incidentStatus: string;
  proposal: ProposalRecord | undefined;
  role: string;
  // True once a fix was approved and run: then nothing can be run again (D42)
  executed?: boolean;
}) {
  // The agent run itself failed and nothing was executed: it is safe to try again
  if (incidentStatus === "failed" && !executed) {
    return (
      <Section title="Decision" description="The agent run failed, so there is no proposal.">
        <div className="space-y-3 text-sm">
          <RunAgain incidentId={incidentId} role={role} />
        </div>
      </Section>
    );
  }
  // A person said no: there is nothing to approve, but the agent can look again
  if (incidentStatus === "declined" && proposal?.status === "rejected") {
    return (
      <Section title="Decision" description="This proposal was declined.">
        <div className="space-y-3 text-sm">
          <p className="text-muted-foreground">
            Running the agent again makes a new proposal for the pull request&apos;s
            current commit. It needs its own approval.
          </p>
          <RunAgain incidentId={incidentId} role={role} />
        </div>
      </Section>
    );
  }
  if (
    incidentStatus !== "proposed" ||
    !proposal?.proposal ||
    !proposal.diff_sha256 ||
    proposal.status !== "proposed"
  ) {
    return null;
  }
  return (
    <Section
      title="Decision"
      description="Approving is for exactly the change and hash shown above."
    >
      <ExpiryGate
        expiresAt={proposal.expires_at}
        expired={proposal.expired}
        expiredView={
          <Expired incidentId={incidentId} expiresAt={proposal.expires_at} role={role} />
        }
      >
        {canDecide(role) ? (
          <DecisionPanel
            incidentId={incidentId}
            proposalId={proposal.id}
            proposalHash={proposal.diff_sha256}
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            Waiting for an approver. Your role (<span translate="no">{role}</span>) cannot
            approve or reject.
          </p>
        )}
      </ExpiryGate>
    </Section>
  );
}

export function Approvals({ decisions }: { decisions: Decision[] }) {
  return (
    <Section title="Approvals" description="Who decided, on which exact proposal.">
      {decisions.length === 0 ? (
        <p className="text-sm text-muted-foreground">No one has decided yet.</p>
      ) : (
        <ul className="space-y-3">
          {decisions.map((decision) => (
            <li key={decision.id} className="space-y-1 rounded-lg border p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <ToneBadge tone={decision.decision === "approved" ? "success" : "danger"}>
                  {decision.decision === "approved" ? "Approved" : "Rejected"}
                </ToneBadge>
                <span translate="no">
                  {decision.approver} ({decision.approver_role})
                </span>
                <span className="text-muted-foreground tabular-nums"><LocalTime iso={decision.created_at} /></span>
              </div>
              <p className="break-all font-mono text-xs text-muted-foreground" translate="no">
                hash {decision.proposal_hash}, commit {shortHash(decision.head_sha)}
              </p>
              {decision.reason ? <p className="break-words">{decision.reason}</p> : null}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// What memory offered the agent (D41). Hints only: the runbook decides
export function PastIncidents({ proposal }: { proposal: ProposalRecord | undefined }) {
  if (!proposal) return null;
  const past = proposal.past_incidents ?? [];
  return (
    <Section
      title="Past Similar Incidents"
      description="Earlier resolved incidents shown to the agent as hints. The runbook always wins."
    >
      {past.length === 0 ? (
        <p className="text-sm text-muted-foreground">No similar past incident.</p>
      ) : (
        <ul className="space-y-3">
          {past.map((item) => (
            <li key={item.memory_id} className="space-y-1 rounded-lg border p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <ToneBadge tone="neutral">Score {item.score.toFixed(2)}</ToneBadge>
                {item.runbook_id ? <span translate="no">{item.runbook_id}</span> : null}
                {item.service ? <span translate="no">{item.service}</span> : null}
                {item.incident_id && UUID.test(item.incident_id) ? (
                  <Link
                    href={`/incidents/${item.incident_id}`}
                    className="rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                  >
                    Incident {shortHash(item.incident_id)}
                  </Link>
                ) : null}
              </div>
              <pre className="whitespace-pre-wrap break-words font-mono text-xs text-muted-foreground">
                {item.text}
              </pre>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

// What the agent's model calls used (D54). The cost is an estimate from a price table
export function ModelUsage({ usage, calls }: { usage: Usage; calls: ModelCall[] }) {
  return (
    <Section
      title="Model Usage"
      description="Calls the agent made to the model for this incident. Cost is estimated from the price table in the agent."
    >
      {calls.length === 0 ? (
        <p className="text-sm text-muted-foreground">No model call was made.</p>
      ) : (
        <div className="space-y-3">
          <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
            <Figure label="Calls" value={formatCount(usage.calls)} />
            <Figure label="Tokens In" value={formatCount(usage.prompt_tokens)} />
            <Figure label="Tokens Out" value={formatCount(usage.completion_tokens)} />
            <Figure label="Time" value={formatMillis(usage.latency_ms)} />
            <Figure label="Est. Cost" value={formatCost(usage.cost_usd, usage.unpriced_calls)} />
          </dl>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Model</TableHead>
                <TableHead>Try</TableHead>
                <TableHead>Result</TableHead>
                <TableHead className="text-right">In</TableHead>
                <TableHead className="text-right">Out</TableHead>
                <TableHead className="text-right">Time</TableHead>
                <TableHead className="text-right">Cost</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {calls.map((call) => (
                <TableRow key={call.id} className="tabular-nums">
                  <TableCell translate="no">{call.model}</TableCell>
                  <TableCell>{call.attempt}</TableCell>
                  <TableCell>{call.ok ? "Answered" : "Failed"}</TableCell>
                  <TableCell className="text-right">
                    {call.prompt_tokens === null ? "–" : formatCount(call.prompt_tokens)}
                  </TableCell>
                  <TableCell className="text-right">
                    {call.completion_tokens === null ? "–" : formatCount(call.completion_tokens)}
                  </TableCell>
                  <TableCell className="text-right">{formatMillis(call.latency_ms)}</TableCell>
                  <TableCell className="text-right">{formatCost(call.cost_usd, 0)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </Section>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-base font-medium tabular-nums">{value}</dd>
    </div>
  );
}

export function ExecutionPanel({ execution }: { execution: Execution | null }) {
  const link = githubUrl(execution?.pr_url);
  return (
    <Section title="Execution" description="Done by the application after an approval, never by the AI.">
      {!execution ? (
        <p className="text-sm text-muted-foreground">Not executed: it needs an approval first.</p>
      ) : (
        <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="text-muted-foreground">Status</dt>
          <dd>
            <StatusBadge status={execution.status} />
          </dd>
          <dt className="text-muted-foreground">Fix PR</dt>
          <dd>
            {link ? (
              <a
                href={link}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                PR #{execution.pr_number} on GitHub
              </a>
            ) : (
              "Not opened yet"
            )}
          </dd>
          <dt className="text-muted-foreground">CI</dt>
          <dd>{execution.ci_state ?? "Not started"}</dd>
          <dt className="text-muted-foreground">CI After Merge</dt>
          <dd>{execution.merge_sha ? (execution.target_ci_state ?? "Not started") : "Not merged yet"}</dd>
          <dt className="text-muted-foreground">Merge Commit</dt>
          <dd className="font-mono text-xs" translate="no">
            {shortHash(execution.merge_sha)}
          </dd>
          <dt className="text-muted-foreground">Branch</dt>
          <dd className="break-all font-mono text-xs" translate="no">
            {execution.branch}
          </dd>
          <dt className="text-muted-foreground">Fix Commit</dt>
          <dd className="font-mono text-xs" translate="no">
            {shortHash(execution.fix_sha)}
          </dd>
          {execution.error_code ? (
            <>
              <dt className="text-muted-foreground">Error</dt>
              <dd className="font-mono text-xs" translate="no">
                {execution.error_code}
              </dd>
            </>
          ) : null}
        </dl>
      )}
    </Section>
  );
}

export function AuditTimeline({ entries }: { entries: AuditEntry[] }) {
  return (
    <Section title="Audit Timeline" description="Every action on this incident, oldest first.">
      {entries.length === 0 ? EMPTY : <AuditEntries entries={entries} />}
    </Section>
  );
}
