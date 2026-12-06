import { Check, Circle, Loader2, X } from "lucide-react";

import { type Step, type StepState } from "@/lib/progress";
import { cn } from "@/lib/utils";

const WORDS: Record<StepState, string> = {
  done: "done",
  active: "in progress",
  pending: "waiting",
  failed: "failed",
};

function Icon({ state }: { state: StepState }) {
  const base = "size-4 shrink-0";
  if (state === "done") return <Check aria-hidden="true" className={cn(base, "text-emerald-600 dark:text-emerald-400")} />;
  if (state === "failed") return <X aria-hidden="true" className={cn(base, "text-red-600 dark:text-red-400")} />;
  if (state === "active")
    return <Loader2 aria-hidden="true" className={cn(base, "text-sky-600 dark:text-sky-400 motion-safe:animate-spin")} />;
  return <Circle aria-hidden="true" className={cn(base, "text-muted-foreground")} />;
}

// Words as well as icons and colours, so that nothing depends on colour alone
export function ProgressLine({ steps }: { steps: Step[] }) {
  return (
    <ol aria-label="Execution progress" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      {steps.map((step, index) => (
        <li
          key={step.key}
          data-state={step.state}
          className={cn(
            "flex items-center gap-1.5",
            step.state === "pending" && "text-muted-foreground",
            step.state === "failed" && "font-medium text-red-700 dark:text-red-300",
          )}
        >
          <Icon state={step.state} />
          <span>{step.label}</span>
          <span className="sr-only">: {WORDS[step.state]}</span>
          {index < steps.length - 1 ? (
            <span aria-hidden="true" className="ml-1 text-muted-foreground">
              →
            </span>
          ) : null}
        </li>
      ))}
    </ol>
  );
}
