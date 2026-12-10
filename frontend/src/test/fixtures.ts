import type { IncidentDetail, IncidentSummary } from "@/lib/types";

// Not a real token: only a recognisable value for tests that look for leaks
export const FAKE_TOKEN = "pm_TESTONLY_not_a_real_token_0123456789abcdef";

export const DIFF = [
  "--- a/services/orders/config.py",
  "+++ b/services/orders/config.py",
  "@@ -1,2 +1,2 @@",
  " import os",
  '-ORDER_CURRENCY = os.environ["ORDER_CURRENCY"]',
  '+ORDER_CURRENCY = os.getenv("ORDER_CURRENCY", "USD")',
  "",
].join("\n");

export const SUMMARY: IncidentSummary = {
  id: "11111111-1111-4111-8111-111111111111",
  pr_number: 13,
  head_sha: "2ae20704aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  status: "verified",
  reason: "fix verified by CI",
  created_by: "bagha",
  runbook_id: "RB-006",
  created_at: "2026-12-05T05:36:07Z",
  updated_at: "2026-12-05T06:10:00Z",
};

export const DETAIL: IncidentDetail = {
  ...SUMMARY,
  proposals: [
    {
      id: "22222222-2222-4222-8222-222222222222",
      outcome: "proposed",
      status: "approved",
      reason: "ok",
      runbook_id: "RB-006",
      head_sha: SUMMARY.head_sha ?? "",
      proposal: {
        root_cause: "ORDER_CURRENCY is not set in CI.",
        runbook_id: "RB-006",
        fix_diff: DIFF,
        files_changed: ["services/orders/config.py"],
        confidence: 0.9,
        escalate: false,
        reason: "Read it with a default.",
      },
      diff_sha256: "a".repeat(64),
      guardrail_failures: [],
      matches: [
        { runbook_id: "RB-006", section: "Symptoms", score: 0.82, similarity: 0.7, signature: true },
      ],
      files_read: ["services/orders/config.py"],
      past_incidents: [],
      created_at: "2026-12-05T05:36:30Z",
      expires_at: "2026-12-05T06:06:30Z",
      expired: false,
    },
  ],
  decisions: [
    {
      id: "33333333-3333-4333-8333-333333333333",
      proposal_id: "22222222-2222-4222-8222-222222222222",
      decision: "approved",
      approver: "jetha",
      approver_role: "approver",
      proposal_hash: "a".repeat(64),
      head_sha: SUMMARY.head_sha ?? "",
      reason: "",
      created_at: "2026-12-05T05:47:27Z",
    },
  ],
  model_calls: [
    {
      id: 1,
      proposal_id: "22222222-2222-4222-8222-222222222222",
      provider: "Groq",
      model: "openai/gpt-oss-20b",
      attempt: 1,
      ok: true,
      prompt_tokens: 2000,
      completion_tokens: 500,
      latency_ms: 2100,
      cost_usd: 0,
      created_at: "2026-12-05T05:37:00Z",
    },
  ],
  usage: {
    calls: 1,
    prompt_tokens: 2000,
    completion_tokens: 500,
    latency_ms: 2100,
    cost_usd: 0,
    unpriced_calls: 0,
  },
  execution: {
    id: "44444444-4444-4444-8444-444444444444",
    status: "verified",
    branch: "fix/incident-11111111-1111-4111-8111-111111111111",
    pr_number: 14,
    pr_url: "https://github.com/biswadip98/shoplite/pull/14",
    fix_sha: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    ci_state: "success",
    error_code: null,
    merge_sha: null,
    target_ci_state: null,
    created_at: "2026-12-05T05:47:30Z",
    updated_at: "2026-12-05T06:10:00Z",
  },
};
