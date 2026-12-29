"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  Award,
  BookOpen,
  Calendar,
  Cpu,
  Dumbbell,
  Flame,
  Globe,
  MessageSquare,
  Mic,
  Radio,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
  Upload,
  User,
} from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type {
  HeartbeatOut,
  QuarantineOut,
  TodayResponse,
  WeekProgress,
} from "@/lib/api/types";
import { NAV_ITEMS, type NavIconKey } from "@/lib/nav-items";
import { ErrorState } from "@/components/ui/state-panels";

const WORKSPACE_ICONS: Record<NavIconKey, React.ComponentType<{ className?: string }>> = {
  calendar: Calendar,
  message: MessageSquare,
  book: BookOpen,
  dumbbell: Dumbbell,
  trending: TrendingUp,
  globe: Globe,
  award: Award,
  mic: Mic,
  radio: Radio,
  "shield-alert": ShieldAlert,
  cpu: Cpu,
  user: User,
  sliders: SlidersHorizontal,
  "shield-check": ShieldCheck,
};

interface HomeSummary {
  today: TodayResponse | null;
  progress: WeekProgress | null;
  quarantine: QuarantineOut[] | null;
  heartbeat: HeartbeatOut | null;
  error: string | null;
}

export default function HomePage(): React.JSX.Element {
  const router = useRouter();
  const [quickQuery, setQuickQuery] = useState("");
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

  const handleQuickAsk = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = quickQuery.trim();
    if (!cleaned) {
      router.push("/ask");
      return;
    }
    router.push(`/ask?q=${encodeURIComponent(cleaned)}`);
  };

  return (
    <div className="space-y-7">
      {/* Midnight Aurora Hero Command Deck */}
      <section className="aurora-hero relative overflow-hidden p-6 sm:p-8">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl space-y-2.5">
            <div className="inline-flex items-center gap-2 rounded-full border border-cyan-400/30 bg-cyan-500/10 px-3 py-1 text-xs font-medium text-cyan-200">
              <Sparkles className="h-3.5 w-3.5 text-cyan-300" />
              <span>Private Local-First Knowledge OS</span>
            </div>
            <h1 className="bg-gradient-to-r from-white via-cyan-100 to-indigo-200 bg-clip-text text-2xl font-bold tracking-tight text-transparent sm:text-4xl">
              Your Second Brain, Grounded &amp; Local.
            </h1>
            <p className="text-sm leading-relaxed text-slate-300 sm:text-base">
              Ask grounded questions with live visual reasoning pipelines, talk to Jarvis with
              100% on-device audio, and track your exams, library, and security posture from one
              calm workspace.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <Link
              href="/jarvis"
              className="aurora-btn-primary inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs sm:text-sm"
            >
              <Mic className="h-4 w-4" />
              Talk to Jarvis
            </Link>
            <Link
              href="/library"
              className="inline-flex items-center gap-2 rounded-xl border border-slate-600/70 bg-slate-900/75 px-4 py-2.5 text-xs font-medium text-slate-100 transition-colors hover:border-cyan-400/50 hover:bg-slate-800/80 sm:text-sm"
            >
              <Upload className="h-4 w-4 text-cyan-300" />
              Add Notes / PDFs
            </Link>
            <button
              type="button"
              onClick={() => void loadSummary()}
              aria-label="Refresh overview"
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/70 bg-slate-900/70 px-3.5 py-2.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-400/40"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin text-cyan-300" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        {/* Quick Ask Bar */}
        <form onSubmit={handleQuickAsk} className="mt-6 flex flex-col gap-2.5 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-cyan-300/80" />
            <input
              type="text"
              maxLength={500}
              value={quickQuery}
              onChange={(e) => setQuickQuery(e.target.value)}
              placeholder="Ask your vault anything — e.g. Explain how hybrid search works with a diagram..."
              className="w-full rounded-xl border border-slate-700/80 bg-slate-950/75 py-3 pl-10 pr-4 text-sm text-slate-100 placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/20"
            />
          </div>
          <button
            type="submit"
            className="aurora-btn-primary inline-flex items-center justify-center gap-2 rounded-xl px-5 py-3 text-sm"
          >
            <span>Ask Vault</span>
            <ArrowRight className="h-4 w-4" />
          </button>
        </form>
      </section>

      {summary.error && (
        <ErrorState message={summary.error} onRetry={() => void loadSummary()} />
      )}

      {/* Honest Live KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Link
          href="/today"
          className="aurora-panel aurora-panel-interactive flex flex-col justify-between p-5"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-300">Today&apos;s Stories</span>
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-400/25">
              <Calendar className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 text-3xl font-bold tracking-tight text-white">
            {summary.today ? summary.today.items.length : "—"}
          </div>
          <div className="mt-1 font-mono text-xs text-slate-400">
            {summary.today ? summary.today.date : "Not loaded"}
          </div>
        </Link>

        <Link
          href="/progress"
          className="aurora-panel aurora-panel-interactive flex flex-col justify-between p-5"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-300">Study Streak</span>
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-amber-500/15 text-amber-300 ring-1 ring-amber-400/25">
              <Flame className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 text-3xl font-bold tracking-tight text-white">
            {summary.progress ? `${summary.progress.streak_days}d` : "—"}
          </div>
          <div className="mt-1 font-mono text-xs text-slate-400">
            {summary.progress
              ? `${summary.progress.cards_reviewed} cards this week`
              : "Not loaded"}
          </div>
        </Link>

        <Link
          href="/quarantine"
          className="aurora-panel aurora-panel-interactive flex flex-col justify-between p-5"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-300">Quarantine Queue</span>
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-indigo-500/15 text-indigo-300 ring-1 ring-indigo-400/25">
              <ShieldAlert className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 text-3xl font-bold tracking-tight text-white">
            {summary.quarantine ? summary.quarantine.length : "—"}
          </div>
          <div className="mt-1 font-mono text-xs text-slate-400">
            {summary.quarantine
              ? summary.quarantine.length === 0
                ? "Clear"
                : "Awaiting confirmation"
              : "Not loaded"}
          </div>
        </Link>

        <Link
          href="/security"
          className="aurora-panel aurora-panel-interactive flex flex-col justify-between p-5"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-300">Security Posture (24h)</span>
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-400/25">
              <ShieldCheck className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 text-2xl font-bold tracking-tight text-white">
            {summary.heartbeat
              ? `${summary.heartbeat.critical_24h} crit · ${summary.heartbeat.warnings_24h} warn`
              : "—"}
          </div>
          <div className="mt-1 truncate font-mono text-xs text-slate-400">
            {summary.heartbeat?.last_sent
              ? `Heartbeat ${new Date(summary.heartbeat.last_sent).toLocaleTimeString()}`
              : "No heartbeat recorded"}
          </div>
        </Link>
      </div>

      {/* Bento Workspaces Grid */}
      <section className="space-y-3.5">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Workspaces
          </h2>
          <span className="font-mono text-xs text-slate-400">
            {NAV_ITEMS.length} modules
          </span>
        </div>
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
          {NAV_ITEMS.map((item) => {
            const Icon = WORKSPACE_ICONS[item.icon];
            return (
              <Link
                key={item.href}
                href={item.href}
                className="aurora-panel aurora-panel-interactive group flex items-center gap-3.5 p-4"
              >
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-slate-700/70 bg-slate-900/80 text-cyan-300 transition-colors group-hover:border-cyan-400/45 group-hover:bg-cyan-500/15">
                  <Icon className="h-4 w-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-slate-100 transition-colors group-hover:text-cyan-200">
                    {item.name}
                  </div>
                  <p className="mt-0.5 truncate text-xs text-slate-400">
                    {item.description}
                  </p>
                </div>
                <ArrowRight className="h-4 w-4 shrink-0 text-slate-500 transition-transform group-hover:translate-x-1 group-hover:text-cyan-300" />
              </Link>
            );
          })}
        </div>
      </section>
    </div>
  );
}
