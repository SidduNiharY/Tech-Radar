"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Play, RefreshCw, Square } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import {
  ALL_GOALS,
  type Goal,
  type StudySessionOut,
  type WeekProgress,
} from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

const GOAL_LABELS: Record<string, string> = {
  dev: "Full-Stack AI Dev",
  gate: "GATE CS",
  gov: "Govt / Bank Exams",
  current: "World & Current Affairs",
  english: "English & Soft Skills",
};

export default function ProgressPage(): React.JSX.Element {
  const [week, setWeek] = useState("");
  const [progress, setProgress] = useState<WeekProgress | null>(null);
  const [activeSession, setActiveSession] = useState<StudySessionOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Check-in form
  const [sleepBand, setSleepBand] = useState(3);
  const [energy, setEnergy] = useState(3);
  const [mood, setMood] = useState(3);
  const [checkinMsg, setCheckinMsg] = useState<string | null>(null);
  const [checkinBusy, setCheckinBusy] = useState(false);

  // Start study session form
  const [goal, setGoal] = useState<Goal>("dev");
  const [topic, setTopic] = useState("");
  const [sessionBusy, setSessionBusy] = useState(false);
  const [sessionMsg, setSessionMsg] = useState<string | null>(null);

  const loadData = useCallback(async (selectedWeek?: string) => {
    setLoading(true);
    setError(null);
    const qs = selectedWeek?.trim()
      ? `?week=${encodeURIComponent(selectedWeek.trim())}`
      : "";
    const [progRes, curRes] = await Promise.allSettled([
      apiFetch<WeekProgress>(`/api/progress${qs}`),
      apiFetch<StudySessionOut | null>("/api/planner/sessions/current"),
    ]);

    if (progRes.status === "fulfilled") {
      setProgress(progRes.value);
    } else {
      setProgress(null);
      setError(
        progRes.reason instanceof BffClientError
          ? progRes.reason.detail
          : "Failed to load weekly progress."
      );
    }

    if (curRes.status === "fulfilled") {
      setActiveSession(curRes.value ?? null);
    } else {
      setActiveSession(null);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const submitCheckin = async (e: React.FormEvent) => {
    e.preventDefault();
    setCheckinBusy(true);
    setCheckinMsg(null);
    try {
      await apiFetch("/api/planner/checkin", {
        method: "POST",
        body: { sleep_band: sleepBand, energy, mood },
      });
      setCheckinMsg("Daily check-in recorded.");
      void loadData(week);
    } catch (err) {
      setCheckinMsg(
        err instanceof BffClientError ? err.detail : "Could not record check-in."
      );
    } finally {
      setCheckinBusy(false);
    }
  };

  const startSession = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!topic.trim() || sessionBusy) return;
    setSessionBusy(true);
    setSessionMsg(null);
    try {
      const created = await apiFetch<StudySessionOut>("/api/planner/sessions", {
        method: "POST",
        body: { goal, topic: topic.trim() },
      });
      setActiveSession(created);
      setTopic("");
      setSessionMsg("Study session started.");
    } catch (err) {
      setSessionMsg(
        err instanceof BffClientError ? err.detail : "Could not start session."
      );
    } finally {
      setSessionBusy(false);
    }
  };

  const stopSession = async () => {
    if (!activeSession || sessionBusy) return;
    setSessionBusy(true);
    setSessionMsg(null);
    try {
      await apiFetch(`/api/planner/sessions/${activeSession.id}/stop`, {
        method: "POST",
      });
      setActiveSession(null);
      setSessionMsg("Study session stopped and logged.");
      void loadData(week);
    } catch (err) {
      setSessionMsg(
        err instanceof BffClientError ? err.detail : "Could not stop session."
      );
    } finally {
      setSessionBusy(false);
    }
  };

  const goalsToShow = Array.from(
    new Set([
      ...ALL_GOALS,
      ...Object.keys(progress?.targets ?? {}),
      ...Object.keys(progress?.minutes_by_goal ?? {}),
    ])
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Progress"
        subtitle="Weekly minutes by goal, streak, check-ins, and live study sessions."
        actions={
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void loadData(week);
            }}
            className="flex flex-wrap items-center gap-2"
          >
            <input
              type="text"
              value={week}
              onChange={(e) => setWeek(e.target.value)}
              placeholder="YYYY-Www"
              aria-label="ISO Week (YYYY-Www)"
              className="w-28 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-xs text-zinc-200 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
            />
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Load
            </button>
          </form>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void loadData(week)} />}

      {loading ? (
        <LoadingState label="Loading weekly progress..." />
      ) : !progress ? (
        <EmptyState
          title="No progress data loaded"
          description="Once study sessions, quizzes, or flashcards are recorded, your weekly progress will appear here."
        />
      ) : (
        <>
          {/* Summary Stats */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="obsidian-panel p-4">
              <div className="font-mono text-[11px] uppercase text-zinc-400">
                Streak
              </div>
              <div className="mt-1 text-2xl font-bold text-zinc-100">
                {progress.streak_days} days
              </div>
            </div>
            <div className="obsidian-panel p-4">
              <div className="font-mono text-[11px] uppercase text-zinc-400">
                Quiz Accuracy
              </div>
              <div className="mt-1 text-2xl font-bold text-zinc-100">
                {progress.quiz_accuracy !== null
                  ? `${Math.round(progress.quiz_accuracy * 100)}%`
                  : "—"}
              </div>
            </div>
            <div className="obsidian-panel p-4">
              <div className="font-mono text-[11px] uppercase text-zinc-400">
                Cards Reviewed
              </div>
              <div className="mt-1 text-2xl font-bold text-zinc-100">
                {progress.cards_reviewed}
              </div>
            </div>
          </div>

          {/* Minutes vs Targets */}
          <section className="obsidian-panel space-y-4 p-4 sm:p-5">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Weekly Minutes by Goal
            </h2>
            <div className="space-y-3">
              {goalsToShow.map((g) => {
                const actual = progress.minutes_by_goal[g] ?? 0;
                const target = progress.targets[g] ?? 0;
                const pct = target > 0 ? Math.min(100, Math.round((actual / target) * 100)) : 0;
                return (
                  <div key={g} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-zinc-200">
                        {GOAL_LABELS[g] ?? g}
                      </span>
                      <span className="font-mono text-zinc-400">
                        {actual} / {target} min ({pct}%)
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-900">
                      <div
                        className="h-full rounded-full bg-emerald-500 transition-all"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Sleep / Accuracy Pattern (only rendered when API computes >= 7 days per group) */}
          {progress.pattern && (
            <section className="rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-4">
              <div className="font-mono text-[11px] uppercase text-indigo-300">
                Observed Pattern (non-causal)
              </div>
              <p className="mt-1 text-sm text-zinc-100">{progress.pattern.text}</p>
            </section>
          )}
        </>
      )}

      {/* Study Session + Daily Check-in */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="obsidian-panel space-y-3 p-4">
          <h2 className="text-sm font-semibold text-zinc-100">Study Session</h2>
          {activeSession ? (
            <div className="space-y-3 rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-3.5">
              <div className="font-mono text-xs text-emerald-300">
                Active: {GOAL_LABELS[activeSession.goal] ?? activeSession.goal}
              </div>
              <div className="break-words text-sm font-medium text-zinc-100">
                {activeSession.topic}
              </div>
              <div className="font-mono text-[11px] text-zinc-400">
                Started {new Date(activeSession.started_at).toLocaleTimeString()}
              </div>
              <button
                type="button"
                disabled={sessionBusy}
                onClick={() => void stopSession()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
              >
                <Square className="h-3.5 w-3.5" />
                Stop Session
              </button>
            </div>
          ) : (
            <form onSubmit={startSession} className="space-y-3">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <select
                  value={goal}
                  onChange={(e) => setGoal(e.target.value as Goal)}
                  aria-label="Study goal"
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-none"
                >
                  {ALL_GOALS.map((g) => (
                    <option key={g} value={g}>
                      {GOAL_LABELS[g]}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  maxLength={120}
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="Topic (e.g. OS Paging, RBI Policy)"
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none sm:col-span-2"
                />
              </div>
              <button
                type="submit"
                disabled={!topic.trim() || sessionBusy}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
              >
                <Play className="h-3.5 w-3.5" />
                Start Session
              </button>
            </form>
          )}
          {sessionMsg && (
            <p className="font-mono text-xs text-zinc-400">{sessionMsg}</p>
          )}
        </section>

        <section className="obsidian-panel space-y-3 p-4">
          <h2 className="text-sm font-semibold text-zinc-100">Daily Check-in</h2>
          <form onSubmit={submitCheckin} className="space-y-3">
            <div className="grid grid-cols-3 gap-2 text-xs">
              <label className="space-y-1">
                <span className="block font-mono text-[11px] text-zinc-400">
                  Sleep (1–4)
                </span>
                <input
                  type="number"
                  min={1}
                  max={4}
                  value={sleepBand}
                  onChange={(e) => setSleepBand(Number(e.target.value))}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
                />
              </label>
              <label className="space-y-1">
                <span className="block font-mono text-[11px] text-zinc-400">
                  Energy (1–5)
                </span>
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={energy}
                  onChange={(e) => setEnergy(Number(e.target.value))}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
                />
              </label>
              <label className="space-y-1">
                <span className="block font-mono text-[11px] text-zinc-400">
                  Mood (1–5)
                </span>
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={mood}
                  onChange={(e) => setMood(Number(e.target.value))}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
                />
              </label>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs text-zinc-400">
                {checkinMsg ?? ""}
              </span>
              <button
                type="submit"
                disabled={checkinBusy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
              >
                {checkinBusy ? "Saving..." : "Record Check-in"}
              </button>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}
