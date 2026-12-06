import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DiffView } from "@/components/diff-view";
import { parseDiff } from "@/lib/diff";
import { DIFF } from "@/test/fixtures";

describe("parseDiff", () => {
  it("tells headers, hunks, additions and removals apart", () => {
    expect(parseDiff(DIFF).map((line) => line.kind)).toEqual([
      "file", "file", "hunk", "context", "del", "add",
    ]);
  });

  it("does not take a deleted SQL comment for a file header", () => {
    expect(parseDiff("--- a comment")[0].kind).toBe("del");
  });
});

describe("DiffView", () => {
  it("shows added and removed lines in words, not only colour", () => {
    render(<DiffView diff={DIFF} />);
    expect(screen.getByText(/Added:/)).toBeInTheDocument();
    expect(screen.getByText(/Removed:/)).toBeInTheDocument();
  });

  it("shows HTML in a diff as text", () => {
    const { container } = render(<DiffView diff={'+<img src=x onerror="alert(1)">'} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x");
  });
});
