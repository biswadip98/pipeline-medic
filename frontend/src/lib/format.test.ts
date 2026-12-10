import { describe, expect, it } from "vitest";

import { traceUrl } from "@/lib/format";

const ID = "0123456789abcdef0123456789abcdef";

describe("traceUrl", () => {
  it("links to the trace in Phoenix", () => {
    expect(traceUrl("http://127.0.0.1:6006", ID)).toBe(
      `http://127.0.0.1:6006/redirects/traces/${ID}`,
    );
  });

  it("gives no link without a valid trace id", () => {
    expect(traceUrl("http://x", null)).toBeNull();
    expect(traceUrl("http://x", undefined)).toBeNull();
    expect(traceUrl("http://x", "")).toBeNull();
    expect(traceUrl("http://x", "../etc/passwd")).toBeNull();
  });
});
