"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, RefreshCw } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type {
  HeartbeatOut,
  QuarantineOut,
  TodayResponse,
  WeekProgress,
} from "@/lib/api/types";
import { NAV_ITEMS } from "@/lib/nav-items";
import { ErrorState, PageHeader } from "@/components/ui/state-panels";

interface HomeSummary {
  today: TodayResponse | null;
  progress: WeekProgress | null;
  quarantine: QuarantineOut[] | null;
  heartbeat: HeartbeatOut | null;
  error: string | null;
}

export default function HomePage(): React.JSX.Element {
  const [summary, setSummary] = useState<HomeSummary>({
    today: null,
    progress: null,
    quarantine: null,
    heartbeat: null,
    error: null,
  });
  const [loading, setLoading] = useState(true);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    const [todayRes, progressRes, quarantineRes, heartbeatRes] =
      await Promise.allSettled([
        apiFetch<TodayResponse>("/api/today"),
        apiFetch<WeekProgress>("/api/progress"),
        apiFetch<QuarantineOut[]>("/api/quarantine"),
        apiFetch<HeartbeatOut>("/api/security/heartbeat"),
      ]);

    const errors: string[] = [];
    const pick = <T,>(r: PromiseSettledResult<T>): T | null => {
      if (r.status === "fulfilled") return r.value;
      const msg =
        r.reason instanceof BffClientError
          ? r.reason.detail
          : "Backend API unreachable";
      if (!errors.includes(msg)) errors.push(msg);
      return null;
    };

    setSummary({
      today: pick(todayRes),
      progress: pick(progressRes),
      quarantine: pick(quarantineRes),
      heartbeat: pick(heartbeatRes),
      error: errors.length > 0 ? errors[0] : null,
    });
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        subtitle="Live status from your local TechRadar Brain API."
        actions={
          <button
            type="button"
            onClick={() => void loadSummary()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {summary.error && (
        <ErrorState message={summary.error} onRetry={() => void loadSummary()} />
      )}

      {/* Honest live metrics (no fabricated numbers when API is empty or offline) */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Link href="/today" className="obsidian-panel p-4 transition-colors hover:border-zinc-700">
          <div className="font-mono text-[11px] uppercase text-zinc-400">
            Today&apos;s Stories
          </div>
          <div className="mt-1 text-2xl font-bold text-zinc-100">
            {summary.today ? summary.today.items.length : "—"}
          </div>
          <div className="mt-1 font-mono text-xs text-zinc-500">
            {summary.today ? summary.today.date : "Not loaded"}
          </div>
        </Link>

        <Link href="/progress" className="obsidian-panel p-4 transition-colors hover:border-zinc-700">
          <div className="font-mono text-[11px] uppercase text-zinc-400">
            Study Streak
          </div>
          <div className="mt-1 text-2xl font-bold text-zinc-100">
            {summary.progress ? `${summary.progress.streak_days}d` : "—"}
          </div>
          <div className="mt-1 font-mono text-xs text-zinc-500">
            {summary.progress
              ? `${summary.progress.cards_reviewed} cards this week`
              : "Not loaded"}
          </div>
        </Link>

        <Link href="/quarantine" className="obsidian-panel p-4 transition-colors hover:border-zinc-700">
          <div className="font-mono text-[11px] uppercase text-zinc-400">
            Quarantine Queue
          </div>
          <div className="mt-1 text-2xl font-bold text-zinc-100">
            {summary.quarantine ? summary.quarantine.length : "—"}
          </div>
          <div className="mt-1 font-mono text-xs text-zinc-500">
            {summary.quarantine
              ? summary.quarantine.length === 0
                ? "Clear"
                : "Awaiting confirmation"
              : "Not loaded"}
          </div>
        </Link>

        <Link href="/security" className="obsidian-panel p-4 transition-colors hover:border-zinc-700">
          <div className="font-mono text-[11px] uppercase text-zinc-400">
            Security Alerts (24h)
          </div>
          <div className="mt-1 text-2xl font-bold text-zinc-100">
            {summary.heartbeat
              ? `${summary.heartbeat.critical_24h} crit / ${summary.heartbeat.warnings_24h} warn`
              : "—"}
          </div>
          <div className="mt-1 font-mono text-xs text-zinc-500">
            {summary.heartbeat?.last_sent
              ? `Heartbeat: ${new Date(summary.heartbeat.last_sent).toLocaleString()}`
              : "No heartbeat recorded"}
          </div>
        </Link>
      </div>

      {/* All 14 Workspaces */}
      <section className="space-y-3">
        <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
          Workspaces
        </h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {NAV_ITEMS.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="obsidian-panel group flex items-center justify-between gap-3 p-4 transition-colors hover:border-emerald-500/40"
            >
              <div className="min-w-0">
                <div className="text-sm font-semibold text-zinc-100 group-hover:text-emerald-300">
                  {item.name}
                </div>
                <p className="mt-0.5 truncate text-xs text-zinc-400">
                  {item.description}
                </p>
              </div>
              <ArrowRight className="h-4 w-4 shrink-0 text-zinc-500 transition-transform group-hover:translate-x-0.5 group-hover:text-emerald-400" />
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
