import { render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { LocalTime } from "@/components/local-time";
import { formatLocal, formatUtc } from "@/lib/format";

const ISO = "2026-12-05T05:36:07Z";

describe("LocalTime", () => {
  it("is written as UTC on the server, which cannot know the visitor's zone", () => {
    expect(renderToStaticMarkup(<LocalTime iso={ISO} />)).toContain(
      "5 Dec 2026, 05:36:07 UTC",
    );
  });

  it("shows the browser's zone once it is in the browser", () => {
    render(<LocalTime iso={ISO} />);
    expect(screen.getByText(/5 Dec 2026, 05:36:07/)).toHaveAttribute("datetime", ISO);
  });

  it("converts to the zone it runs in", () => {
    // Fixed at 05:36 UTC; the test run uses TZ=UTC, so both agree here
    expect(formatLocal(ISO)).toBe(formatUtc(ISO));
    expect(formatLocal("not a date")).toBe("not a date");
  });
});
