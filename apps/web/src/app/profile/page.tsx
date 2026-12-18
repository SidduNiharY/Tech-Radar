"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Check,
  FileText,
  History,
  RefreshCw,
  Scale,
  Sliders,
  Sparkles,
  X,
} from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type { ProfileResponse, RuleOut } from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

function originBadgeClass(origin: RuleOut["origin"]): string {
  switch (origin) {
    case "setup":
      return "border-indigo-500/40 bg-indigo-950/40 text-indigo-300";
    case "report":
      return "border-amber-500/40 bg-amber-950/40 text-amber-300";
    case "automatic":
    default:
      return "border-zinc-700 bg-zinc-900 text-zinc-300";
  }
}

export default function ProfilePage(): React.JSX.Element {
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyRuleId, setBusyRuleId] = useState<number | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const loadProfile = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<ProfileResponse>("/api/profile");
      setProfile(data);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load learning profile."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  const handleProposal = async (ruleId: number, action: "approve" | "ignore") => {
    setBusyRuleId(ruleId);
    setError(null);
    setStatusMsg(null);
    try {
      await apiFetch(`/api/profile/proposals/${ruleId}/${action}`, {
        method: "POST",
      });
      setStatusMsg(
        action === "approve"
          ? `Approved style rule #${ruleId}.`
          : `Ignored proposed rule #${ruleId}.`
      );
      await loadProfile();
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : `Failed to ${action} rule #${ruleId}.`
      );
    } finally {
      setBusyRuleId(null);
    }
  };

  const proposedRules = (profile?.rules ?? []).filter(
    (r) => r.status === "proposed"
  );
  const activeRules = (profile?.rules ?? []).filter(
    (r) => r.status === "active"
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Profile"
        subtitle="Learned style preferences, topic mastery, ranking weights, liked examples, and weekly reports."
        actions={
          <button
            type="button"
            onClick={() => void loadProfile()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void loadProfile()} />}
      {statusMsg && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-3.5 py-2.5 text-xs text-emerald-300"
        >
          {statusMsg}
        </div>
      )}

      {loading ? (
        <LoadingState label="Loading profile..." />
      ) : !profile ? (
        <EmptyState
          title="Profile unavailable"
          description="Connect the backend API to inspect learned preferences and mastery metrics."
        />
      ) : (
        <div className="space-y-6">
          {/* Proposed Rules */}
          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-amber-400" />
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
                Proposed Style Rules ({proposedRules.length})
              </h2>
            </div>

            {proposedRules.length === 0 ? (
              <EmptyState
                title="No pending proposals"
                description="When weekly feedback reports suggest style changes, they will appear here for approval."
              />
            ) : (
              <div className="space-y-2.5">
                {proposedRules.map((rule) => (
                  <div
                    key={rule.id}
                    className="obsidian-panel flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${originBadgeClass(
                            rule.origin
                          )}`}
                        >
                          {rule.origin}
                        </span>
                        <span className="rounded border border-zinc-800 bg-zinc-950 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                          mode: {rule.mode ?? "all"}
                        </span>
                        <span className="font-mono text-xs font-semibold text-zinc-200">
                          {rule.field}
                        </span>
                      </div>
                      <p className="break-words text-sm text-zinc-100">
                        {rule.value}
                      </p>
                      <div className="font-mono text-[11px] text-zinc-500">
                        Proposed: {new Date(rule.proposed_at).toLocaleString()}
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        disabled={busyRuleId === rule.id}
                        onClick={() => void handleProposal(rule.id, "approve")}
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-900/40 disabled:opacity-50"
                      >
                        <Check className="h-3.5 w-3.5" />
                        Approve
                      </button>
                      <button
                        type="button"
                        disabled={busyRuleId === rule.id}
                        onClick={() => void handleProposal(rule.id, "ignore")}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:border-zinc-600 disabled:opacity-50"
                      >
                        <X className="h-3.5 w-3.5" />
                        Ignore
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Active Style Rules */}
          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <Sliders className="h-4 w-4 text-emerald-400" />
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
                Active Style Rules ({activeRules.length})
              </h2>
            </div>

            {activeRules.length === 0 ? (
              <EmptyState
                title="No active style rules"
                description="Approved preferences will guide how answers and summaries are structured."
              />
            ) : (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {activeRules.map((rule) => (
                  <div key={rule.id} className="obsidian-panel space-y-1.5 p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${originBadgeClass(
                          rule.origin
                        )}`}
                      >
                        {rule.origin}
                      </span>
                      <span className="rounded border border-zinc-800 bg-zinc-950 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                        {rule.mode ?? "all"}
                      </span>
                      <span className="font-mono text-xs font-semibold text-zinc-200">
                        {rule.field}
                      </span>
                    </div>
                    <p className="break-words text-sm text-zinc-200">
                      {rule.value}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Topic Mastery */}
          <section className="space-y-3">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Topic Mastery ({profile.mastery.length})
            </h2>
            {profile.mastery.length === 0 ? (
              <EmptyState
                title="No mastery records yet"
                description="Review flashcards and complete quizzes to populate topic mastery."
              />
            ) : (
              <div className="obsidian-panel overflow-x-auto">
                <table className="w-full min-w-[420px] text-left text-xs">
                  <thead className="border-b border-zinc-800 bg-zinc-950/60 font-mono text-[11px] uppercase text-zinc-500">
                    <tr>
                      <th className="px-4 py-2.5">Topic</th>
                      <th className="px-4 py-2.5">Level</th>
                      <th className="px-4 py-2.5">Quiz Acc</th>
                      <th className="px-4 py-2.5">Stability</th>
                      <th className="px-4 py-2.5">Reviews</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/70">
                    {profile.mastery.map((m) => (
                      <tr key={m.topic}>
                        <td className="break-words px-4 py-2.5 font-medium text-zinc-200">
                          {m.topic}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-emerald-300">
                          {m.level}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-zinc-300">
                          {m.quiz_accuracy !== null
                            ? `${Math.round(m.quiz_accuracy * 100)}%`
                            : "—"}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-zinc-400">
                          {m.stability_days !== null
                            ? `${m.stability_days.toFixed(1)}d`
                            : "—"}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-zinc-400">
                          {m.reviews}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Ranking Weights */}
          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <Scale className="h-4 w-4 text-indigo-400" />
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
                Ranking Weights ({profile.weights.length})
              </h2>
            </div>
            {profile.weights.length === 0 ? (
              <EmptyState
                title="Default weights active"
                description="No learned ranking adjustments away from 1.0 yet."
              />
            ) : (
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {profile.weights.map((w) => (
                  <div
                    key={`${w.kind}:${w.key}`}
                    className="obsidian-panel flex items-center justify-between gap-2 p-3"
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-[10px] uppercase text-zinc-500">
                        {w.kind}
                      </div>
                      <div className="truncate text-xs font-medium text-zinc-200">
                        {w.key}
                      </div>
                    </div>
                    <div className="shrink-0 text-right font-mono text-xs">
                      <div className="font-semibold text-emerald-300">
                        {w.value.toFixed(2)}
                      </div>
                      {w.floor !== null && (
                        <div className="text-[10px] text-zinc-500">
                          min {w.floor.toFixed(2)}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Liked Examples (strict plain text per SEC-28) */}
          <section className="space-y-3">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Liked Style Examples ({profile.liked_examples.length})
            </h2>
            {profile.liked_examples.length === 0 ? (
              <EmptyState
                title="No liked examples saved"
                description="Upvoting helpful answers adds link-free style examples here."
              />
            ) : (
              <div className="space-y-3">
                {profile.liked_examples.map((ex) => (
                  <article key={ex.id} className="obsidian-panel space-y-2 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="rounded border border-zinc-800 bg-zinc-950 px-2 py-0.5 font-mono text-[11px] text-zinc-400">
                        {ex.mode}
                      </span>
                      <span className="font-mono text-[11px] text-zinc-500">
                        #{ex.id}
                      </span>
                    </div>
                    <div className="break-words text-sm font-semibold text-zinc-100">
                      {ex.question}
                    </div>
                    <p className="whitespace-pre-wrap break-words rounded-lg border border-zinc-800/80 bg-zinc-950/60 p-3 font-mono text-xs text-zinc-300">
                      {ex.answer}
                    </p>
                  </article>
                ))}
              </div>
            )}
          </section>

          {/* Improvement Log */}
          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-zinc-400" />
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
                Improvement Log ({profile.changes.length})
              </h2>
            </div>
            {profile.changes.length === 0 ? (
              <EmptyState
                title="No recorded adjustments"
                description="Automatic and approved learning adjustments are audited here."
              />
            ) : (
              <div className="space-y-2">
                {profile.changes.map((c) => (
                  <div key={c.id} className="obsidian-panel space-y-1.5 p-3.5 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-semibold text-zinc-200">
                          {c.kind}
                        </span>
                        <span className="break-all font-mono text-zinc-400">
                          {c.key}
                        </span>
                        {c.automatic && (
                          <span className="rounded border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                            auto
                          </span>
                        )}
                        {c.undone && (
                          <span className="rounded border border-amber-500/30 bg-amber-950/40 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                            undone
                          </span>
                        )}
                      </div>
                      <span className="font-mono text-[11px] text-zinc-500">
                        {new Date(c.at).toLocaleString()}
                      </span>
                    </div>
                    {(c.before || c.after) && (
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <pre className="overflow-x-auto rounded bg-zinc-950 p-2 font-mono text-[11px] text-zinc-400">
                          before: {JSON.stringify(c.before)}
                        </pre>
                        <pre className="overflow-x-auto rounded bg-zinc-950 p-2 font-mono text-[11px] text-zinc-300">
                          after: {JSON.stringify(c.after)}
                        </pre>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Weekly Reports */}
          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-emerald-400" />
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
                Weekly Improvement Reports ({profile.reports.length})
              </h2>
            </div>
            {profile.reports.length === 0 ? (
              <EmptyState
                title="No weekly reports yet"
                description="Weekly feedback summaries will appear here once generated."
              />
            ) : (
              <div className="space-y-3">
                {profile.reports.map((rep) => (
                  <article key={rep.id} className="obsidian-panel space-y-2 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-xs text-zinc-400">
                      <span>Week of {rep.week_start}</span>
                      <span>
                        {rep.sent_at
                          ? `Sent ${new Date(rep.sent_at).toLocaleDateString()}`
                          : "Draft"}
                      </span>
                    </div>
                    <p className="whitespace-pre-wrap break-words text-sm text-zinc-200">
                      {rep.text}
                    </p>
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
