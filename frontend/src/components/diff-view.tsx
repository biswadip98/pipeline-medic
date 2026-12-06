import { parseDiff, type DiffKind } from "@/lib/diff";
import { cn } from "@/lib/utils";

const STYLES: Record<DiffKind, string> = {
  file: "bg-muted text-muted-foreground font-medium",
  hunk: "bg-sky-500/10 text-sky-700 dark:text-sky-300",
  add: "bg-emerald-500/15 text-emerald-800 dark:text-emerald-200",
  del: "bg-red-500/15 text-red-800 dark:text-red-200",
  context: "text-foreground",
};

const MARKS: Record<DiffKind, string> = {
  file: "",
  hunk: "",
  add: "+",
  del: "−",
  context: "",
};

// Text only: the diff comes from a model, so it is never treated as HTML
export function DiffView({ diff }: { diff: string }) {
  const lines = parseDiff(diff);
  return (
    <div
      role="region"
      aria-label="Proposed change"
      tabIndex={0}
      className="overflow-x-auto rounded-lg border font-mono text-xs leading-6 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((line, index) => (
            <tr key={index} className={cn(STYLES[line.kind])} data-kind={line.kind}>
              <td
                aria-hidden="true"
                className="w-10 select-none px-2 text-right tabular-nums opacity-50"
              >
                {index + 1}
              </td>
              <td aria-hidden="true" className="w-4 select-none text-center">
                {MARKS[line.kind]}
              </td>
              <td className="whitespace-pre pr-4">
                <span className="sr-only">
                  {line.kind === "add" ? "Added: " : line.kind === "del" ? "Removed: " : ""}
                </span>
                {line.kind === "add" || line.kind === "del"
                  ? line.text.slice(1)
                  : line.text}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
