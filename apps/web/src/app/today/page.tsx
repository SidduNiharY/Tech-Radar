"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  MessageSquarePlus,
  RefreshCw,
  ShieldCheck,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type { FeedbackResponse, TakeResponse, TodayItem, TodayResponse } from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

const SECTION_LABELS: Record<string, string> = {
  india: "India",
  world: "World",
  politics: "Politics",
  economy: "Economy",
  tech: "Tech",
  science: "Science",
  exams: "Exams",
  daily_life: "Daily Life",
};

export default function TodayPage(): React.JSX.Element {
  const [data, setData] = useState<TodayResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [takeText, setTakeText] = useState("");
  const [takeStatus, setTakeStatus] = useState<string | null>(null);
  const [takeBusy, setTakeBusy] = useState(false);
  const [feedbackSent, setFeedbackSent] = useState<Record<string, string>>({});

  const loadToday = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<TodayResponse>("/api/today");
      setData(res);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load today's briefing."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadToday();
  }, [loadToday]);

  const grouped = useMemo(() => {
    const map = new Map<string, TodayItem[]>();
    for (const item of data?.items ?? []) {
      const list = map.get(item.section) ?? [];
      list.push(item);
      map.set(item.section, list);
    }
    return Array.from(map.entries());
  }, [data]);

  const submitTake = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = takeText.trim();
    if (!cleaned || takeBusy) return;
    setTakeBusy(true);
    setTakeStatus(null);
    try {
      const res = await apiFetch<TakeResponse>("/api/today/takes", {
        method: "POST",
        body: { text: cleaned },
      });
      setTakeText("");
      setTakeStatus(res.queued ? "Take queued for your vault." : "Take saved.");
    } catch (err) {
      setTakeStatus(
        err instanceof BffClientError ? err.detail : "Failed to save take."
      );
    } finally {
      setTakeBusy(false);
    }
  };

  const sendFeedback = async (clusterId: string, signal: "up" | "down") => {
    const numericId = Number.parseInt(clusterId, 10);
    if (!Number.isSafeInteger(numericId) || numericId <= 0) return;
    try {
      await apiFetch<FeedbackResponse>("/api/feedback", {
        method: "POST",
        body: { kind: "digest_item", target_id: numericId, signal },
      });
      setFeedbackSent((prev) => ({ ...prev, [clusterId]: signal }));
    } catch {
      // Ignore silent feedback failure
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Today"
        subtitle={
          data ? `Briefing for ${data.date}` : "Daily briefing and study plan."
        }
        actions={
          <button
            type="button"
            onClick={() => void loadToday()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900/75 px-3.5 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-400/45"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin text-cyan-300" : ""}`} />
            Refresh
          </button>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void loadToday()} />}

      {loading ? (
        <LoadingState label="Loading today's briefing..." />
      ) : !data ? (
        <EmptyState
          title="No briefing available"
          description="Connect the backend API or wait for the scheduled morning briefing job."
        />
      ) : (
        <>
          {/* Today's Plan */}
          {data.plan_lines.length > 0 && (
            <section className="obsidian-panel p-4">
              <h2 className="mb-2 font-mono text-xs font-semibold uppercase tracking-wider text-emerald-400">
                Today&apos;s Plan
              </h2>
              <ul className="space-y-1.5 text-sm text-zinc-200">
                {data.plan_lines.map((line, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                    <span className="break-words">{line}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* Briefing Stories */}
          {grouped.length === 0 ? (
            <EmptyState
              title="No briefing stories yet"
              description="Once you enable feeds in sources.yaml or upload books & notes to your Library, daily stories and study plans will appear here automatically."
              action={
                <div className="flex flex-wrap items-center justify-center gap-2.5">
                  <Link
                    href="/library"
                    className="aurora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs"
                  >
                    Upload to Library
                  </Link>
                  <Link
                    href="/ask"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900/75 px-4 py-2 text-xs font-medium text-slate-200 hover:border-cyan-400/45"
                  >
                    Ask Vault
                  </Link>
                  <Link
                    href="/jarvis"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900/75 px-4 py-2 text-xs font-medium text-slate-200 hover:border-cyan-400/45"
                  >
                    Talk to Jarvis
                  </Link>
                </div>
              }
            />
          ) : (
            <div className="space-y-6">
              {grouped.map(([section, items]) => (
                <section key={section} className="space-y-3">
                  <div className="flex items-center gap-2">
                    <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
                      {SECTION_LABELS[section] ?? section}
                    </h2>
                    <span className="rounded bg-zinc-900 px-2 py-0.5 font-mono text-[11px] text-zinc-400">
                      {items.length}
                    </span>
                  </div>

                  <div className="space-y-3">
                    {items.map((item) => {
                      const isOpen = Boolean(expanded[item.cluster_id]);
                      const q = item.four_questions;
                      const voted = feedbackSent[item.cluster_id];
                      return (
                        <article
                          key={item.cluster_id}
                          className="obsidian-panel p-4 space-y-3"
                        >
                          <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                            <div className="min-w-0 space-y-1.5">
                              <h3 className="break-words text-base font-semibold text-zinc-100">
                                {item.title}
                              </h3>
                              <div className="flex flex-wrap items-center gap-1.5">
                                {item.verified_headline && (
                                  <span className="inline-flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-950/50 px-2 py-0.5 font-mono text-[11px] text-emerald-300">
                                    <ShieldCheck className="h-3 w-3" />
                                    Verified
                                  </span>
                                )}
                                {item.exam_tags.map((tag) => (
                                  <span
                                    key={tag}
                                    className="rounded border border-indigo-500/30 bg-indigo-950/40 px-2 py-0.5 font-mono text-[11px] uppercase text-indigo-300"
                                  >
                                    {tag}
                                  </span>
                                ))}
                              </div>
                            </div>

                            <div className="flex shrink-0 items-center gap-1.5">
                              <button
                                type="button"
                                aria-label="Thumbs up"
                                onClick={() => void sendFeedback(item.cluster_id, "up")}
                                className={`rounded-lg border p-1.5 ${
                                  voted === "up"
                                    ? "border-emerald-500/50 bg-emerald-950/60 text-emerald-300"
                                    : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                                }`}
                              >
                                <ThumbsUp className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                aria-label="Thumbs down"
                                onClick={() => void sendFeedback(item.cluster_id, "down")}
                                className={`rounded-lg border p-1.5 ${
                                  voted === "down"
                                    ? "border-rose-500/50 bg-rose-950/60 text-rose-300"
                                    : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                                }`}
                              >
                                <ThumbsDown className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>

                          {q.what_happened && (
                            <p className="break-words text-sm text-zinc-300">
                              {q.what_happened}
                            </p>
                          )}

                          {isOpen && (
                            <div className="grid grid-cols-1 gap-3 rounded-lg border border-zinc-800 bg-zinc-950/80 p-3.5 text-sm sm:grid-cols-2">
                              {q.why && (
                                <div>
                                  <div className="font-mono text-[11px] uppercase text-zinc-400">
                                    Why it happened
                                  </div>
                                  <p className="mt-1 break-words text-zinc-200">{q.why}</p>
                                </div>
                              )}
                              {q.what_changes && (
                                <div>
                                  <div className="font-mono text-[11px] uppercase text-zinc-400">
                                    What changes
                                  </div>
                                  <p className="mt-1 break-words text-zinc-200">
                                    {q.what_changes}
                                  </p>
                                </div>
                              )}
                              {q.how_it_affects_me && (
                                <div className="sm:col-span-2">
                                  <div className="font-mono text-[11px] uppercase text-zinc-400">
                                    How it affects my goals
                                  </div>
                                  <p className="mt-1 break-words text-zinc-200">
                                    {q.how_it_affects_me}
                                  </p>
                                </div>
                              )}
                            </div>
                          )}

                          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                            <button
                              type="button"
                              onClick={() =>
                                setExpanded((prev) => ({
                                  ...prev,
                                  [item.cluster_id]: !prev[item.cluster_id],
                                }))
                              }
                              className="inline-flex items-center gap-1 font-mono text-xs text-zinc-400 hover:text-zinc-200"
                            >
                              {isOpen ? (
                                <>
                                  <ChevronUp className="h-3.5 w-3.5" />
                                  Hide details
                                </>
                              ) : (
                                <>
                                  <ChevronDown className="h-3.5 w-3.5" />
                                  Four questions
                                </>
                              )}
                            </button>

                            <Link
                              href={`/ask?q=${encodeURIComponent(
                                `Explain in detail: ${item.title}`
                              )}`}
                              className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/30 bg-indigo-950/40 px-2.5 py-1 font-mono text-xs text-indigo-300 hover:bg-indigo-900/40"
                            >
                              Go deeper
                              <ArrowUpRight className="h-3.5 w-3.5" />
                            </Link>
                          </div>
                        </article>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
          )}

          {/* My Take form */}
          <section className="obsidian-panel p-4 space-y-3">
            <div className="flex items-center gap-2">
              <MessageSquarePlus className="h-4 w-4 text-emerald-400" />
              <h2 className="text-sm font-semibold text-zinc-100">My Take</h2>
            </div>
            <form onSubmit={submitTake} className="space-y-2.5">
              <textarea
                rows={3}
                maxLength={2000}
                value={takeText}
                onChange={(e) => setTakeText(e.target.value)}
                placeholder="Write a reflection or synthesis on today's stories to save to your vault..."
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 p-3 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-xs text-zinc-400">
                  {takeStatus ?? `${takeText.length}/2000`}
                </span>
                <button
                  type="submit"
                  disabled={!takeText.trim() || takeBusy}
                  className="rounded-lg bg-emerald-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-40"
                >
                  {takeBusy ? "Saving..." : "Save Take"}
                </button>
              </div>
            </form>
          </section>
        </>
      )}
    </div>
  );
}
