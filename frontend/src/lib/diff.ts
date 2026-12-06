export type DiffKind = "file" | "hunk" | "add" | "del" | "context";

export interface DiffLine {
  kind: DiffKind;
  text: string;
}

const FILE_HEADER = /^(\+\+\+|---) (a\/|b\/|\/dev\/null)/;

// A unified diff, one entry per line, so that the view can colour it
export function parseDiff(diff: string): DiffLine[] {
  return diff
    .replace(/\n$/, "")
    .split("\n")
    .map((text): DiffLine => {
      // "--- a/" only: a deleted SQL comment also starts with "---"
      if (FILE_HEADER.test(text)) return { kind: "file", text };
      if (text.startsWith("@@")) return { kind: "hunk", text };
      if (text.startsWith("+")) return { kind: "add", text };
      if (text.startsWith("-")) return { kind: "del", text };
      return { kind: "context", text };
    });
}
