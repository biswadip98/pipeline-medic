"use client";

import { useEffect, useState, type ReactNode } from "react";

// The longest a timer can wait; an approval window is minutes, so it never matters
const MAX_WAIT_MS = 2 ** 31 - 1;

// Shows its children until the approval window ends, then the expired view. The
// server decides the first answer (the API's clock); the timer only keeps an
// open page from offering Approve after the window has closed. The API refuses
// an expired approval anyway.
export function ExpiryGate({
  expiresAt,
  expired,
  expiredView,
  children,
}: {
  expiresAt: string | null;
  expired: boolean;
  expiredView: ReactNode;
  children: ReactNode;
}) {
  const [late, setLate] = useState(expired);
  useEffect(() => {
    if (late || !expiresAt) return;
    const wait = Math.min(Math.max(Date.parse(expiresAt) - Date.now(), 0), MAX_WAIT_MS);
    const timer = setTimeout(() => setLate(true), wait);
    return () => clearTimeout(timer);
  }, [late, expiresAt]);
  return late ? expiredView : children;
}
