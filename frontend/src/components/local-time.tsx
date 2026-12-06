"use client";

import { useSyncExternalStore } from "react";

import { formatLocal, formatUtc } from "@/lib/format";

const subscribe = () => () => {};

// Server and first paint show UTC; the browser then switches to local time.
// useSyncExternalStore keeps the two renders from disagreeing (no hydration error).
// Only the time text comes in here, never anything secret.
export function LocalTime({ iso }: { iso: string }) {
  const text = useSyncExternalStore(
    subscribe,
    () => formatLocal(iso),
    () => formatUtc(iso),
  );
  return (
    <time dateTime={iso} suppressHydrationWarning>
      {text}
    </time>
  );
}
