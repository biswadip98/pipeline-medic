// The shapes the backend returns (backend/src/backend/schemas.py).

export interface RunbookMatch {
  runbook_id: string;
  section?: string;
  score: number;
  similarity?: number;
  signature?: boolean;
}

export interface FixProposal {
  root_cause: string;
  runbook_id: string;
  fix_diff: string;
  files_changed: string[];
  confidence: number;
  escalate: boolean;
  reason: string;
}

export interface IncidentSummary {
  id: string;
  pr_number: number;
  head_sha: string | null;
  status: string;
  reason: string;
  // Why there is no fix (D61): a code and its words; null for a proposed fix
  reason_code?: string | null;
  reason_label?: string | null;
  created_by: string | null;
  runbook_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProposalRecord {
  id: string;
  outcome: string;
  status: string;
  reason: string;
  reason_code?: string | null;
  reason_label?: string | null;
  runbook_id: string | null;
  head_sha: string;
  proposal: FixProposal | null;
  // The agent run's trace in Phoenix; null for runs from before traces existed
  trace_id?: string | null;
  diff_sha256: string | null;
  guardrail_failures: string[];
  matches: RunbookMatch[];
  files_read: string[];
  past_incidents: PastIncident[];
  created_at: string;
  // The end of the window to approve it (the API's clock), and whether it has passed
  expires_at: string | null;
  expired: boolean;
}

// A hint from memory (D41): an earlier resolved incident the agent was shown
export interface PastIncident {
  memory_id: string;
  score: number;
  incident_id: string | null;
  runbook_id: string | null;
  service: string | null;
  text: string;
}

export interface MemoryRecord {
  id: string;
  text: string;
  incident_id: string | null;
  runbook_id: string | null;
  service: string | null;
  approver: string | null;
  created_at: string | null;
}

export interface Decision {
  id: string;
  proposal_id: string;
  decision: string;
  approver: string;
  approver_role: string;
  proposal_hash: string;
  head_sha: string;
  reason: string;
  created_at: string;
}

export interface Execution {
  id: string;
  status: string;
  branch: string;
  pr_number: number | null;
  pr_url: string | null;
  fix_sha: string | null;
  ci_state: string | null;
  error_code: string | null;
  merge_sha: string | null;
  target_ci_state: string | null;
  created_at: string;
  updated_at: string;
}

export interface ModelCall {
  id: number;
  proposal_id: string;
  provider: string;
  model: string;
  attempt: number;
  ok: boolean;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  latency_ms: number;
  // Estimated from the price table; null when the model has no price
  cost_usd: number | null;
  created_at: string;
}

export interface Usage {
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  latency_ms: number;
  cost_usd: number | null;
  unpriced_calls: number;
}

export interface DurationStat {
  count: number;
  mean: number | null;
  median: number | null;
  p90: number | null;
}

export interface OpsSummary {
  generated_at: string;
  incidents: { total: number; by_status: Record<string, number> };
  durations_seconds: {
    mttr: DurationStat;
    approval_wait: DurationStat;
    approval_to_resolved: DurationStat;
  };
  rates: {
    resolved: number;
    over: number;
    fix_rate: number | null;
    escalated: number;
    diagnosed: number;
    escalation_rate: number | null;
  };
  model: {
    calls_today: number;
    daily_cap: number;
    per_incident_cap: number;
    totals: {
      calls: number;
      prompt_tokens: number;
      completion_tokens: number;
      cost_usd: number | null;
      unpriced_calls: number;
    };
    tokens_per_day: {
      date: string;
      prompt_tokens: number;
      completion_tokens: number;
      calls: number;
    }[];
  };
}

export interface IncidentDetail extends IncidentSummary {
  proposals: ProposalRecord[];
  model_calls: ModelCall[];
  usage: Usage;
  decisions: Decision[];
  execution: Execution | null;
}

export interface AuditEntry {
  id: number;
  time: string;
  actor: string;
  action: string;
  details: Record<string, unknown>;
}

export interface Me {
  name: string;
  role: string;
  via: "github" | "token";
}

// The answer to "is there already an incident for this PR at its commit?"
export interface DuplicateCheck {
  pr_number: number;
  head_sha: string | null;
  incidents: IncidentSummary[];
  duplicates: IncidentSummary[];
}
