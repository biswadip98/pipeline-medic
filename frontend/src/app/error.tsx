"use client";

import { Button } from "@/components/ui/button";

// Shows nothing from the error itself: it could carry details we should not print
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="mx-auto max-w-md space-y-4 pt-12 text-center">
      <h1 className="text-balance text-xl font-semibold">The API Did Not Answer</h1>
      <p className="text-sm text-muted-foreground">
        Check that it is running (<code translate="no">make api</code>), then try again.
      </p>
      <Button type="button" onClick={reset}>
        Try Again
      </Button>
    </div>
  );
}
