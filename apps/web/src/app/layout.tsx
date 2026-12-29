import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import React from "react";
import { Search, Sparkles } from "lucide-react";
import "./globals.css";
import { Nav } from "@/components/nav";
import { GlobalOrbLauncher, Orb } from "@/components/orb";

// Dynamic rendering ensures Next.js attaches the per-request CSP nonce from proxy.ts
// to all framework hydration <script> tags on every page load (SEC-28).
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "TechRadar Brain",
  description: "Local-first learning system and grounded personal second brain",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}): Promise<React.JSX.Element> {
  const requestHeaders = await headers();
  const nonce = requestHeaders.get("x-nonce") ?? undefined;

  return (
    <html lang="en" className="dark" data-csp-nonce={nonce ? "active" : undefined}>
      <body className="flex min-h-screen flex-col overflow-x-hidden bg-[#060a14] text-slate-50 antialiased selection:bg-cyan-400/30 selection:text-cyan-100 md:flex-row">
        <Nav />

        <div className="flex min-h-screen min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-slate-800/70 bg-[#060a14]/75 px-4 backdrop-blur-xl sm:px-6">
            <Link
              href="/"
              className="flex min-w-0 items-center gap-2.5 text-sm font-semibold tracking-tight text-slate-100"
            >
              <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-400/25 to-indigo-500/30 text-cyan-300 ring-1 ring-cyan-400/30 md:hidden">
                <Sparkles className="h-3.5 w-3.5" />
              </span>
              <span className="truncate bg-gradient-to-r from-slate-50 via-cyan-100 to-indigo-200 bg-clip-text text-transparent">
                TechRadar Brain
              </span>
              <span className="hidden rounded-full border border-emerald-400/25 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] font-medium text-emerald-300 lg:inline-flex">
                100% Local · RTX 3060
              </span>
            </Link>

            <div className="flex shrink-0 items-center gap-2.5">
              <Link
                href="/ask"
                className="hidden items-center gap-2 rounded-xl border border-slate-700/70 bg-slate-900/70 px-3.5 py-1.5 text-xs font-medium text-slate-200 transition-all hover:border-cyan-400/50 hover:bg-slate-800/80 hover:text-cyan-100 sm:inline-flex"
              >
                <Search className="h-3.5 w-3.5 text-cyan-400" />
                <span>Ask Vault</span>
              </Link>
              <Link
                href="/jarvis"
                aria-label="Open Jarvis voice assistant"
                className="flex items-center gap-2 rounded-full border border-indigo-400/25 bg-slate-900/70 p-1 pr-3 text-xs font-medium text-slate-200 transition-all hover:border-cyan-400/50 hover:text-cyan-100"
              >
                <Orb state="idle" size={30} label="Open Jarvis" />
                <span className="hidden sm:inline">Jarvis</span>
              </Link>
            </div>
          </header>

          <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 pb-24 sm:px-6 md:pb-10">
            {children}
          </main>
        </div>

        <GlobalOrbLauncher />
      </body>
    </html>
  );
}
