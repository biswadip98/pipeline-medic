import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

type Tone = "success" | "info" | "warning" | "danger" | "neutral";

const TONES: Record<Tone, string> = {
  success: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  info: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  warning: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  danger: "bg-red-500/15 text-red-700 dark:text-red-300",
  neutral: "bg-muted text-muted-foreground",
};

const STATUS: Record<string, { label: string; tone: Tone }> = {
  running: { label: "Running", tone: "info" },
  proposed: { label: "Awaiting approval", tone: "info" },
  escalated: { label: "Escalated", tone: "warning" },
  rejected: { label: "Blocked by guardrail", tone: "danger" },
  declined: { label: "Declined", tone: "neutral" },
  approved: { label: "Approved", tone: "info" },
  executing: { label: "Executing", tone: "info" },
  fix_pr_opened: { label: "Fix PR open", tone: "info" },
  verified: { label: "Verified", tone: "info" },
  merging: { label: "Merging", tone: "info" },
  resolved: { label: "Resolved", tone: "success" },
  failed_after_merge: { label: "Failed after merge", tone: "danger" },
  failed: { label: "Failed", tone: "danger" },
};

// The words matter as much as the colour: colour alone is not enough to read it
export function StatusBadge({ status }: { status: string }) {
  const known = STATUS[status] ?? { label: status, tone: "neutral" as Tone };
  return <Badge className={cn(TONES[known.tone])}>{known.label}</Badge>;
}

// Why a run ended without a fix (D61): the words first, the code for searching and charts
export function ReasonBadge({
  code,
  label,
}: {
  code: string | null | undefined;
  label?: string | null;
}) {
  if (!code) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-sm">
      <span>{label ?? code}</span>
      <code translate="no" className="rounded bg-muted px-1.5 py-0.5 text-xs">
        {code}
      </code>
    </span>
  );
}

export function ToneBadge({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return <Badge className={cn(TONES[tone])}>{children}</Badge>;
}
