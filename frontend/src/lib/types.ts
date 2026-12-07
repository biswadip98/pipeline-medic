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
  runbook_id: string | null;
  head_sha: string;
  proposal: FixProposal | null;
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

export interface IncidentDetail extends IncidentSummary {
  proposals: ProposalRecord[];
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
