"use client";

import { useActionState } from "react";

import { login, type LoginState } from "@/app/actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const START: LoginState = { error: null };

// The token goes to the server action and nowhere else. The state that comes
// back holds only an error message.
export function LoginForm({ expired }: { expired: boolean }) {
  const [state, action, pending] = useActionState(login, START);
  const message = state.error ?? (expired ? "Your session ended. Paste your token again." : null);
  return (
    <form action={action} className="space-y-4">
      <div className="space-y-2">
        <Label htmlFor="token">API Token</Label>
        <Input
          id="token"
          name="token"
          type="password"
          autoComplete="off"
          spellCheck={false}
          required
          aria-invalid={state.error ? true : undefined}
          aria-describedby="token-message"
          placeholder="pm_…"
        />
      </div>
      <p id="token-message" role="status" aria-live="polite" className="min-h-5 text-sm text-destructive">
        {message}
      </p>
      <Button type="submit" disabled={pending} className="w-full">
        {pending ? "Signing In…" : "Sign In"}
      </Button>
    </form>
  );
}
