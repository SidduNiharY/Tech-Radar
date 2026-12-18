import type { Metadata, Viewport } from "next";
import Link from "next/link";
import React from "react";
import "./globals.css";
import { Nav } from "@/components/nav";
import { Orb } from "@/components/orb";

export const metadata: Metadata = {
  title: "TechRadar Brain",
  description: "Local-first learning system and grounded personal second brain",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <html lang="en" className="dark">
      <body className="flex min-h-screen flex-col overflow-x-hidden bg-[#09090b] text-[#f4f4f5] antialiased selection:bg-emerald-500/30 selection:text-emerald-200 md:flex-row">
        <Nav />

        <div className="flex min-h-screen min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-white/10 bg-[#09090b]/90 px-4 backdrop-blur-md sm:px-6">
            <Link
              href="/"
              className="flex min-w-0 items-center gap-2 text-sm font-semibold tracking-wide text-zinc-100"
            >
              <span className="truncate">TechRadar Brain</span>
            </Link>

            <div className="flex shrink-0 items-center gap-3">
              <Link
                href="/ask"
                className="hidden rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 transition-colors hover:border-zinc-700 hover:text-zinc-100 sm:inline-flex"
              >
                Ask Vault
              </Link>
              <Link
                href="/jarvis"
                aria-label="Open Jarvis voice assistant"
                className="flex items-center"
              >
                <Orb state="idle" size={34} label="Open Jarvis" />
              </Link>
            </div>
          </header>

          <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-5 pb-24 sm:px-6 md:pb-8">
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
