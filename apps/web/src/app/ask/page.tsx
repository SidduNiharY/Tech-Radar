"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  BookmarkCheck,
  BookmarkPlus,
  Check,
  Copy,
  Network,
  Send,
  ShieldCheck,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { apiFetch, BffClientError, getTabSessionId } from "@/lib/api/client";
import type { SaveAnswerResponse } from "@/lib/api/types";
import {
  parseAskStream,
  type CitationItem,
  type StreamState,
} from "@/lib/stream";
import { Streamdown } from "@/components/ask/streamdown";
import {
  CitationDrawer,
  type CitationInfo,
} from "@/components/ask/citation-drawer";
import {
  AnswerConceptMap,
  LivePipelineGraph,
} from "@/components/diagrams/live-pipeline";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

interface Exchange {
  id: string;
  question: string;
  verifiedOnly: boolean;
  state: StreamState;
  saved?: boolean;
  feedback?: "up" | "down";
  showConceptMap?: boolean;
  showPipeline?: boolean;
}

const STARTER_PROMPTS = [
  "Summarize the main topics in my notes with a diagram",
  "Explain the architecture and data flow in my library",
  "What key exam concepts should I revise today?",
];

function AskContent(): React.JSX.Element {
  const searchParams = useSearchParams();
  const initialQuery = searchParams.get("q") ?? "";

  const [question, setQuestion] = useState(initialQuery);
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [busy, setBusy] = useState(false);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [drawerCitation, setDrawerCitation] = useState<{
    current: CitationInfo;
    all: CitationInfo[];
  } | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (initialQuery) {
      setQuestion(initialQuery);
    }
  }, [initialQuery]);

  const submitQuestion = useCallback(
    async (rawText?: string) => {
      const q = (rawText ?? question).trim();
      if (!q || q.length > 500 || busy) return;

      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const exchangeId = `ask-${Date.now()}`;
      setBusy(true);
      setGlobalError(null);
      if (!rawText) setQuestion("");

      setExchanges((prev) => [
        ...prev,
        {
          id: exchangeId,
          question: q,
          verifiedOnly,
          showConceptMap: true,
          showPipeline: true,
          state: {
            stage: "retrieving",
            text: "",
            citations: [],
            statusMessage: "Searching your knowledge vault...",
          },
        },
      ]);

      try {
        const headers: Record<string, string> = {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
          "x-tr-request": "1",
        };
        const tabSession = getTabSessionId();
        if (tabSession) headers["x-tr-session"] = tabSession;

        const res = await fetch("/api/ask", {
          method: "POST",
          headers,
          body: JSON.stringify({ question: q, verified_only: verifiedOnly }),
          credentials: "same-origin",
          signal: controller.signal,
        });

        if (!res.ok) {
          let detail = `Ask failed (${res.status})`;
          try {
            const errJson = (await res.json()) as { error?: string; detail?: string };
            detail = errJson.detail || errJson.error || detail;
          } catch {
            // Keep fallback detail
          }
          setExchanges((prev) =>
            prev.map((ex) =>
              ex.id === exchangeId
                ? {
                    ...ex,
                    state: {
                      ...ex.state,
                      stage: "error",
                      error: detail,
                      statusMessage: detail,
                    },
                  }
                : ex
            )
          );
          return;
        }

        await parseAskStream(res, {
          onUpdate: (nextState) => {
            setExchanges((prev) =>
              prev.map((ex) =>
                ex.id === exchangeId ? { ...ex, state: nextState } : ex
              )
            );
          },
        });
      } catch (err) {
        if (!(err instanceof Error && err.name === "AbortError")) {
          setGlobalError(
            err instanceof Error ? err.message : "Failed to reach /api/ask."
          );
        }
      } finally {
        setBusy(false);
      }
    },
    [busy, question, verifiedOnly]
  );

  const handleSave = async (exchangeId: string, answerId?: number) => {
    if (!answerId) return;
    try {
      await apiFetch<SaveAnswerResponse>(`/api/answers/${answerId}/save`, {
        method: "POST",
      });
      setExchanges((prev) =>
        prev.map((ex) => (ex.id === exchangeId ? { ...ex, saved: true } : ex))
      );
    } catch (err) {
      setGlobalError(
        err instanceof BffClientError ? err.detail : "Could not save answer."
      );
    }
  };

  const handleFeedback = async (
    exchangeId: string,
    answerId: number | undefined,
    signal: "up" | "down"
  ) => {
    if (!answerId) return;
    try {
      await apiFetch("/api/feedback", {
        method: "POST",
        body: { kind: "answer", target_id: answerId, signal },
      });
      setExchanges((prev) =>
        prev.map((ex) =>
          ex.id === exchangeId ? { ...ex, feedback: signal } : ex
        )
      );
    } catch {
      // Ignore silent feedback failure
    }
  };

  const openCitation = (citationId: string, list: CitationItem[]) => {
    const found =
      list.find((c) => c.id === citationId) ??
      list.find((c) => `C${c.number}` === citationId);
    if (found) {
      setDrawerCitation({ current: found, all: list });
    } else {
      const el = document.getElementById(`citation-card-${citationId}`);
      el?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Ask Vault"
        subtitle="Grounded local answers with live search pipeline visualization, interactive answer diagrams, and verified citations."
      />

      {globalError && <ErrorState message={globalError} />}

      {/* Question Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submitQuestion();
        }}
        className="aurora-panel space-y-3.5 p-5"
      >
        <label htmlFor="ask-input" className="sr-only">
          Ask a question
        </label>
        <textarea
          id="ask-input"
          rows={3}
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
              e.preventDefault();
              void submitQuestion();
            }
          }}
          placeholder="Ask anything grounded in your notes, textbooks, or briefings (Ctrl/⌘ + Enter to send)..."
          className="w-full rounded-xl border border-slate-700/80 bg-slate-950/75 p-3.5 text-sm text-slate-100 placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/20"
        />

        {/* Quick Prompt Chips */}
        <div className="flex flex-wrap items-center gap-2">
          {STARTER_PROMPTS.map((chip) => (
            <button
              key={chip}
              type="button"
              onClick={() => setQuestion(chip)}
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-700/70 bg-slate-900/70 px-3 py-1 text-xs text-slate-300 transition-colors hover:border-cyan-400/45 hover:text-cyan-200"
            >
              <Sparkles className="h-3 w-3 text-cyan-300" />
              <span>{chip}</span>
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-300">
            <input
              type="checkbox"
              checked={verifiedOnly}
              onChange={(e) => setVerifiedOnly(e.target.checked)}
              className="h-4 w-4 rounded border-slate-600 bg-slate-900 accent-cyan-400"
            />
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            <span>Verified sources only</span>
          </label>

          <div className="flex items-center gap-3">
            <span className="font-mono text-xs text-slate-400">
              {question.length}/500
            </span>
            <button
              type="submit"
              disabled={!question.trim() || busy}
              className="aurora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-5 py-2 text-xs disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" />
              {busy ? "Asking..." : "Ask"}
            </button>
          </div>
        </div>
      </form>

      {/* Idle Architecture Preview when no questions asked yet */}
      {exchanges.length === 0 ? (
        <div className="space-y-4">
          <LivePipelineGraph
            mode="ask"
            stage="idle"
            statusMessage="Ready — click any stage to inspect how your local RAG pipeline runs"
          />
          <EmptyState
            title="Ask your local knowledge vault"
            description="Every query runs 100% locally on your RTX 3060 with hybrid BM25 + pgvector retrieval, live stage tracing, and interactive explanation diagrams."
          />
        </div>
      ) : (
        <div className="space-y-6">
          {exchanges.map((ex) => {
            const { state } = ex;
            const isWorking =
              state.stage === "retrieving" ||
              state.stage === "reranking" ||
              state.stage === "answering";

            return (
              <article key={ex.id} className="aurora-panel space-y-4 p-5 sm:p-6">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-3.5">
                  <h2 className="break-words text-base font-semibold text-white">
                    {ex.question}
                  </h2>
                  <div className="flex flex-wrap items-center gap-2">
                    {ex.verifiedOnly && (
                      <span className="rounded-full border border-emerald-400/35 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-[11px] text-emerald-300">
                        Verified only
                      </span>
                    )}
                    {state.stage === "completed" && (
                      <>
                        <button
                          type="button"
                          onClick={() =>
                            setExchanges((prev) =>
                              prev.map((item) =>
                                item.id === ex.id
                                  ? { ...item, showPipeline: !item.showPipeline }
                                  : item
                              )
                            )
                          }
                          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                            ex.showPipeline
                              ? "border-cyan-400/45 bg-cyan-500/15 text-cyan-200"
                              : "border-slate-700/70 bg-slate-900/70 text-slate-300 hover:border-cyan-400/35"
                          }`}
                        >
                          <Activity className="h-3.5 w-3.5" />
                          Pipeline
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setExchanges((prev) =>
                              prev.map((item) =>
                                item.id === ex.id
                                  ? { ...item, showConceptMap: !item.showConceptMap }
                                  : item
                              )
                            )
                          }
                          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                            ex.showConceptMap
                              ? "border-indigo-400/45 bg-indigo-500/15 text-indigo-200"
                              : "border-slate-700/70 bg-slate-900/70 text-slate-300 hover:border-indigo-400/35"
                          }`}
                        >
                          <Network className="h-3.5 w-3.5" />
                          Concept Map
                        </button>
                      </>
                    )}
                  </div>
                </div>

                {/* Live Execution Pipeline Diagram (always shown while working, toggleable after) */}
                {(isWorking || ex.showPipeline || state.stage === "error") && (
                  <LivePipelineGraph
                    mode="ask"
                    stage={state.stage}
                    active={isWorking}
                    statusMessage={state.statusMessage}
                    citationCount={state.citations.length}
                    compact={state.stage === "completed"}
                  />
                )}

                {state.error && <ErrorState message={state.error} />}

                {state.meta?.usedUnverified && (
                  <div className="flex items-center gap-2 rounded-xl border border-amber-400/35 bg-amber-950/30 px-3.5 py-2.5 text-xs text-amber-200">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
                    <span>
                      This answer drew from unverified or flagged notes. Verify before relying on it.
                    </span>
                  </div>
                )}

                {state.text && (
                  <Streamdown
                    content={state.text}
                    isStreaming={state.stage === "answering"}
                    onCitationClick={(cid) => openCitation(cid, state.citations)}
                  />
                )}

                {/* Visual Answer Concept & Citation Map */}
                {state.stage === "completed" &&
                  state.text &&
                  ex.showConceptMap && (
                    <AnswerConceptMap
                      question={ex.question}
                      answerText={state.text}
                      citations={state.citations}
                      onCitationClick={(cid) => openCitation(cid, state.citations)}
                    />
                  )}

                {/* Structured Citation Cards below the answer (SEC-28) */}
                {state.citations.length > 0 && (
                  <div className="space-y-2.5 border-t border-slate-800/80 pt-4">
                    <div className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                      Grounded Citations ({state.citations.length})
                    </div>
                    <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                      {state.citations.map((c) => (
                        <button
                          key={c.id}
                          id={`citation-card-${c.id}`}
                          type="button"
                          onClick={() => openCitation(c.id, state.citations)}
                          className="flex flex-col items-start rounded-xl border border-slate-700/70 bg-slate-950/75 p-3.5 text-left transition-all hover:border-cyan-400/50 hover:bg-slate-900/80"
                        >
                          <div className="flex w-full items-center justify-between gap-2">
                            <span className="font-mono text-xs font-semibold text-cyan-300">
                              [{c.id}]
                            </span>
                            {c.verified === true && (
                              <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                                verified
                              </span>
                            )}
                            {c.verified === false && (
                              <span className="rounded-full bg-amber-500/15 px-2 py-0.5 font-mono text-[10px] text-amber-300">
                                unverified
                              </span>
                            )}
                          </div>
                          <div className="mt-1 break-words text-xs font-semibold text-slate-100">
                            {c.source_title}
                          </div>
                          {c.heading && (
                            <div className="mt-0.5 break-words font-mono text-[11px] text-slate-400">
                              {c.heading}
                            </div>
                          )}
                          {c.doc_path && (
                            <div className="mt-0.5 break-all font-mono text-[10px] text-slate-400">
                              {c.doc_path}
                            </div>
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Actions */}
                {state.stage === "completed" && (
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-3.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={async () => {
                          try {
                            await navigator.clipboard?.writeText(state.text);
                          } catch {
                            // Clipboard unavailable
                          }
                          setCopiedId(ex.id);
                          window.setTimeout(() => setCopiedId(null), 1500);
                        }}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/70 bg-slate-900/70 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-400/45"
                      >
                        {copiedId === ex.id ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-emerald-400" />
                            Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" />
                            Copy
                          </>
                        )}
                      </button>

                      {state.meta?.answerId && (
                        <button
                          type="button"
                          disabled={ex.saved}
                          onClick={() =>
                            void handleSave(ex.id, state.meta?.answerId)
                          }
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/70 bg-slate-900/70 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-400/45 disabled:text-emerald-300"
                        >
                          {ex.saved ? (
                            <>
                              <BookmarkCheck className="h-3.5 w-3.5" />
                              Saved to Vault
                            </>
                          ) : (
                            <>
                              <BookmarkPlus className="h-3.5 w-3.5" />
                              Save to Vault
                            </>
                          )}
                        </button>
                      )}
                    </div>

                    {state.meta?.answerId && (
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          aria-label="Mark answer helpful"
                          onClick={() =>
                            void handleFeedback(ex.id, state.meta?.answerId, "up")
                          }
                          className={`rounded-xl border p-1.5 transition-colors ${
                            ex.feedback === "up"
                              ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-300"
                              : "border-slate-700/70 bg-slate-900/70 text-slate-300 hover:border-emerald-400/40"
                          }`}
                        >
                          <ThumbsUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          aria-label="Mark answer unhelpful"
                          onClick={() =>
                            void handleFeedback(ex.id, state.meta?.answerId, "down")
                          }
                          className={`rounded-xl border p-1.5 transition-colors ${
                            ex.feedback === "down"
                              ? "border-rose-400/50 bg-rose-500/20 text-rose-300"
                              : "border-slate-700/70 bg-slate-900/70 text-slate-300 hover:border-rose-400/40"
                          }`}
                        >
                          <ThumbsDown className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      <CitationDrawer
        isOpen={Boolean(drawerCitation)}
        onClose={() => setDrawerCitation(null)}
        citation={drawerCitation?.current ?? null}
        allCitations={drawerCitation?.all ?? []}
        onSelectCitation={(c) =>
          setDrawerCitation((prev) => (prev ? { ...prev, current: c } : null))
        }
        onAskFollowUp={(topic) => void submitQuestion(topic)}
      />
    </div>
  );
}

export default function AskPage(): React.JSX.Element {
  return (
    <Suspense fallback={<LoadingState label="Initializing Ask..." />}>
      <AskContent />
    </Suspense>
  );
}
