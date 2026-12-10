import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";

import { logout } from "@/app/actions";
import { ThemeProvider } from "@/components/theme-provider";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { peekMe } from "@/lib/api";
import { canManageMemory } from "@/lib/roles";
import { WhoAmI } from "@/components/who-am-i";

import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "PipelineMedic",
  description: "Read-only dashboard for PipelineMedic incidents",
};

// Matches the page background, so the browser bar blends in
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0a0a" },
  ],
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const me = await peekMe();
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col">
        <ThemeProvider>
          <a
            href="#main"
            className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:ring-[3px] focus:ring-ring/50"
          >
            Skip to Content
          </a>
          <header className="border-b">
            <div className="mx-auto flex w-full max-w-5xl items-center justify-between gap-3 px-4 py-3">
              <Link
                href="/"
                translate="no"
                className="rounded-sm font-semibold focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                PipelineMedic
              </Link>
              <div className="flex items-center gap-2">
                {me ? (
                  <Link
                    href="/ops"
                    className="rounded-sm text-sm underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                  >
                    Ops
                  </Link>
                ) : null}
                {me && canManageMemory(me.role) ? (
                  <Link
                    href="/memories"
                    className="rounded-sm text-sm underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                  >
                    Memories
                  </Link>
                ) : null}
                <ThemeToggle />
                {me ? (
                  <form action={logout} className="flex items-center gap-3">
                    <WhoAmI me={me} />
                    <Button type="submit" variant="outline">
                      Sign Out
                    </Button>
                  </form>
                ) : null}
              </div>
            </div>
          </header>
          <main id="main" className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">
            {children}
          </main>
        </ThemeProvider>
      </body>
    </html>
  );
}
