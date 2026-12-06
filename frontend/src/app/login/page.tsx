import Link from "next/link";

import { LoginForm } from "@/components/login-form";
import { buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { devTokenLogin } from "@/lib/config";
import { loginError } from "@/lib/login-errors";
import { cn } from "@/lib/utils";

export const metadata = { title: "Sign In · PipelineMedic" };

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ expired?: string; error?: string; token?: string }>;
}) {
  const { expired, error, token } = await searchParams;
  const tokenMode = token === "1" && devTokenLogin();
  const message = loginError(error);
  return (
    <div className="mx-auto w-full max-w-sm pt-12">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1 className="text-lg">Sign In</h1>
          </CardTitle>
          <CardDescription>
            {tokenMode ? (
              <>
                Paste the API token from <code translate="no">medic-admin</code>. It is kept
                in a secure cookie on the server, and this page never sees it again.
              </>
            ) : (
              "Use the GitHub account an admin linked to your user. Your session lasts 8 hours."
            )}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {tokenMode ? (
            <>
              <LoginForm expired={expired === "1"} />
              <p className="text-center text-xs">
                <Link href="/login" className="text-muted-foreground underline underline-offset-4">
                  Back to GitHub sign-in
                </Link>
              </p>
            </>
          ) : (
            <>
              {/* A plain link, not next/link: this must be a real navigation to a route handler */}
              <p role="status" aria-live="polite" className="min-h-5 text-sm text-destructive">
                {message ?? (expired === "1" ? "Your session ended. Sign in again." : null)}
              </p>
              <a
                href="/api/auth/github/login"
                className={cn(buttonVariants(), "w-full")}
              >
                Sign In With GitHub
              </a>
              {devTokenLogin() ? (
                <p className="text-center text-xs">
                  <Link
                    href="/login?token=1"
                    className="text-muted-foreground underline underline-offset-4"
                  >
                    Use a token (dev only)
                  </Link>
                </p>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
