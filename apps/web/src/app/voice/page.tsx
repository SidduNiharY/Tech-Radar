"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Mic, RefreshCw, Volume2 } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type { VoiceReport, VoiceSessionOut } from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

function toWordSlug(word: string): string {
  return word
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40);
}

function Waveform({ peaks }: { peaks: number[] }): React.JSX.Element | null {
  if (peaks.length === 0) return null;
  const sampled =
    peaks.length > 120
      ? peaks.filter((_, idx) => idx % Math.ceil(peaks.length / 120) === 0)
      : peaks;
  return (
    <div className="flex h-20 items-end gap-0.5 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950 p-2">
      {sampled.map((p, i) => (
        <div
          key={i}
          className="flex-1 rounded-sm bg-emerald-500/80"
          style={{ height: `${Math.max(6, Math.round(p * 100))}%` }}
        />
      ))}
    </div>
  );
}

export default function VoicePage(): React.JSX.Element {
  const [sessions, setSessions] = useState<VoiceSessionOut[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [report, setReport] = useState<VoiceReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [reportLoading, setReportLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wordAudioSlug, setWordAudioSlug] = useState<string | null>(null);

  const loadSessions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<VoiceSessionOut[]>("/api/voice/sessions");
      const list = Array.isArray(data) ? data : [];
      setSessions(list);
      if (list.length > 0 && selectedId === null) {
        setSelectedId(list[0].id);
      }
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load voice coaching sessions."
      );
    } finally {
      setLoading(false);
    }
  }, [selectedId]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  useEffect(() => {
    if (selectedId === null) {
      setReport(null);
      return;
    }
    let cancelled = false;
    setReportLoading(true);
    apiFetch<VoiceReport>(`/api/voice/sessions/${selectedId}`)
      .then((r) => {
        if (!cancelled) setReport(r);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof BffClientError
              ? err.detail
              : "Failed to load voice report."
          );
        }
      })
      .finally(() => {
        if (!cancelled) setReportLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Voice Coaching"
        subtitle="Speaking pace, filler breakdown, pronunciation scores, and kept recordings."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/voice/live"
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 font-mono text-xs font-semibold text-zinc-950 hover:bg-emerald-400"
            >
              <Mic className="h-3.5 w-3.5" />
              Live Coach
            </Link>
            <button
              type="button"
              onClick={() => void loadSessions()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void loadSessions()} />}

      {loading ? (
        <LoadingState label="Loading voice sessions..." />
      ) : sessions.length === 0 ? (
        <EmptyState
          title="No voice sessions recorded"
          description="Send a voice note to the bot or record a practice clip to see your speech metrics here."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          {/* Session List */}
          <div className="obsidian-panel divide-y divide-zinc-800/70">
            {sessions.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => setSelectedId(s.id)}
                className={`flex w-full flex-col items-start gap-1 p-3.5 text-left transition-colors ${
                  selectedId === s.id
                    ? "bg-emerald-950/30 text-zinc-100"
                    : "text-zinc-300 hover:bg-zinc-900/60"
                }`}
              >
                <div className="flex w-full items-center justify-between font-mono text-xs">
                  <span>Session #{s.id}</span>
                  <span className="text-zinc-500">{Math.round(s.duration_s)}s</span>
                </div>
                <div className="font-mono text-[11px] text-zinc-400">
                  {new Date(s.created_at).toLocaleString()} · {s.status}
                </div>
                <div className="font-mono text-[11px] text-emerald-400">
                  {s.words_per_min !== null ? `${Math.round(s.words_per_min)} WPM` : "Pending"}
                  {s.fillers_per_min !== null
                    ? ` · ${s.fillers_per_min.toFixed(1)} fillers/m`
                    : ""}
                </div>
              </button>
            ))}
          </div>

          {/* Selected Session Report */}
          <div className="space-y-4 lg:col-span-2">
            {reportLoading ? (
              <LoadingState label="Loading voice report..." />
            ) : !report ? (
              <EmptyState
                title="Select a session"
                description="Choose a voice session on the left to inspect its report."
              />
            ) : (
              <div className="obsidian-panel space-y-5 p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-base font-semibold text-zinc-100">
                    Session #{report.id} Report
                  </h2>
                  <span className="font-mono text-xs text-zinc-400">
                    {Math.round(report.duration_s)}s · {report.status}
                  </span>
                </div>

                {report.has_audio && (
                  <div className="space-y-1.5">
                    <div className="font-mono text-[11px] uppercase text-zinc-400">
                      Kept Recording
                    </div>
                    <audio
                      controls
                      preload="none"
                      src={`/api/voice/sessions/${report.id}/audio`}
                      className="w-full"
                    />
                  </div>
                )}

                <Waveform peaks={report.peaks} />

                {report.metrics && (
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 font-mono text-xs">
                    <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-3">
                      <div className="text-zinc-500">Pace</div>
                      <div className="mt-1 text-base font-bold text-zinc-100">
                        {Math.round(report.metrics.words_per_min)} WPM
                      </div>
                    </div>
                    <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-3">
                      <div className="text-zinc-500">Fillers</div>
                      <div className="mt-1 text-base font-bold text-zinc-100">
                        {report.metrics.filler_count} ({report.metrics.fillers_per_min.toFixed(1)}/m)
                      </div>
                    </div>
                    <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-3">
                      <div className="text-zinc-500">Long Pauses</div>
                      <div className="mt-1 text-base font-bold text-zinc-100">
                        {report.metrics.long_pauses}
                      </div>
                    </div>
                    <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-3">
                      <div className="text-zinc-500">Vocab Diversity</div>
                      <div className="mt-1 text-base font-bold text-zinc-100">
                        {(report.metrics.type_token_ratio * 100).toFixed(0)}%
                      </div>
                    </div>
                  </div>
                )}

                {report.fixes.length > 0 && (
                  <div className="space-y-2">
                    <h3 className="font-mono text-xs uppercase text-zinc-400">
                      Priority Fixes
                    </h3>
                    <div className="space-y-2">
                      {report.fixes.map((fix, i) => (
                        <div
                          key={i}
                          className="rounded-lg border border-zinc-800 bg-zinc-950 p-3 text-xs"
                        >
                          <div className="font-mono uppercase text-amber-300">
                            {fix.kind}
                          </div>
                          <p className="mt-1 text-zinc-100">{fix.detail}</p>
                          {fix.example && (
                            <p className="mt-1 text-zinc-400">{fix.example}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {report.words.length > 0 && (
                  <div className="space-y-2">
                    <h3 className="font-mono text-xs uppercase text-zinc-400">
                      Pronunciation Scores
                    </h3>
                    <div className="flex flex-wrap gap-1.5">
                      {report.words.map((w, i) => {
                        const slug = toWordSlug(w.word);
                        return w.flagged && slug ? (
                          <button
                            key={i}
                            type="button"
                            onClick={() => setWordAudioSlug(slug)}
                            className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-950/30 px-2 py-1 font-mono text-xs text-rose-200 hover:bg-rose-900/40"
                          >
                            <Volume2 className="h-3 w-3" />
                            <span>{w.word}</span>
                            <span className="opacity-70">
                              {Math.round(w.score * 100)}%
                            </span>
                          </button>
                        ) : (
                          <span
                            key={i}
                            className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1 font-mono text-xs text-zinc-300"
                          >
                            {w.word} ({Math.round(w.score * 100)}%)
                          </span>
                        );
                      })}
                    </div>

                    {wordAudioSlug && (
                      <div className="mt-3 rounded-lg border border-zinc-800 bg-zinc-950 p-3">
                        <div className="mb-1.5 font-mono text-xs text-zinc-400">
                          Reference pronunciation: {wordAudioSlug}
                        </div>
                        <audio
                          key={wordAudioSlug}
                          controls
                          autoPlay
                          src={`/api/voice/words/${wordAudioSlug}`}
                          className="w-full"
                        />
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
