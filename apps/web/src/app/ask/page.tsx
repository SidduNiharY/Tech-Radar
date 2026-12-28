"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertTriangle,
  BookmarkCheck,
  BookmarkPlus,
  Check,
  Copy,
  Send,
  ShieldCheck,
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
}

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
        title="Ask"
        subtitle="Grounded answers from your local vault with SEC-28 inert rendering and up to 120s polling."
      />

      {globalError && <ErrorState message={globalError} />}

      {/* Question Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submitQuestion();
        }}
        className="obsidian-panel space-y-3 p-4"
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
          placeholder="Ask anything grounded in your notes, textbooks, or briefings (max 500 chars)..."
          className="w-full rounded-lg border border-zinc-800 bg-zinc-950 p-3 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none"
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
            <input
              type="checkbox"
              checked={verifiedOnly}
              onChange={(e) => setVerifiedOnly(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-emerald-500"
            />
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            <span>Verified sources only</span>
          </label>

          <div className="flex items-center gap-3">
            <span className="font-mono text-xs text-zinc-400">
              {question.length}/500
            </span>
            <button
              type="submit"
              disabled={!question.trim() || busy}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" />
              {busy ? "Asking..." : "Ask"}
            </button>
          </div>
        </div>
      </form>

      {/* Exchanges */}
      {exchanges.length === 0 ? (
        <EmptyState
          title="No questions asked yet"
          description="Submit a question above to query your local knowledge vault via the BFF pipeline."
        />
      ) : (
        <div className="space-y-6">
          {exchanges.map((ex) => {
            const { state } = ex;
            const isWorking =
              state.stage === "retrieving" ||
              state.stage === "reranking" ||
              state.stage === "answering";

            return (
              <article key={ex.id} className="obsidian-panel space-y-4 p-4 sm:p-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-3">
                  <h2 className="break-words text-sm font-semibold text-zinc-100">
                    {ex.question}
                  </h2>
                  {ex.verifiedOnly && (
                    <span className="rounded border border-emerald-500/30 bg-emerald-950/50 px-2 py-0.5 font-mono text-[11px] text-emerald-300">
                      Verified only
                    </span>
                  )}
                </div>

                {isWorking && (
                  <div className="flex items-center gap-2 font-mono text-xs text-emerald-400">
                    <span className="h-2 w-2 animate-ping rounded-full bg-emerald-400" />
                    <span>{state.statusMessage || "Working..."}</span>
                  </div>
                )}

                {state.error && <ErrorState message={state.error} />}

                {state.meta?.usedUnverified && (
                  <div className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-950/20 px-3 py-2 text-xs text-amber-200">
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

                {/* Structured Citation Cards below the answer (SEC-28) */}
                {state.citations.length > 0 && (
                  <div className="space-y-2 border-t border-zinc-800 pt-3">
                    <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                      Citations ({state.citations.length})
                    </div>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {state.citations.map((c) => (
                        <button
                          key={c.id}
                          id={`citation-card-${c.id}`}
                          type="button"
                          onClick={() => openCitation(c.id, state.citations)}
                          className="flex flex-col items-start rounded-lg border border-zinc-800 bg-zinc-950 p-3 text-left transition-colors hover:border-emerald-500/40"
                        >
                          <div className="flex w-full items-center justify-between gap-2">
                            <span className="font-mono text-xs font-semibold text-emerald-400">
                              [{c.id}]
                            </span>
                            {c.verified === true && (
                              <span className="font-mono text-[10px] text-emerald-400">
                                verified
                              </span>
                            )}
                            {c.verified === false && (
                              <span className="font-mono text-[10px] text-amber-400">
                                unverified
                              </span>
                            )}
                          </div>
                          <div className="mt-1 break-words text-xs font-medium text-zinc-100">
                            {c.source_title}
                          </div>
                          {c.heading && (
                            <div className="mt-0.5 break-words font-mono text-[11px] text-zinc-400">
                              {c.heading}
                            </div>
                          )}
                          {c.doc_path && (
                            <div className="mt-0.5 break-all font-mono text-[10px] text-zinc-400">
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
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-800 pt-3">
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
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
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
                          className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700 disabled:text-emerald-400"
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
                          className={`rounded-lg border p-1.5 ${
                            ex.feedback === "up"
                              ? "border-emerald-500/50 bg-emerald-950/50 text-emerald-300"
                              : "border-zinc-800 bg-zinc-900 text-zinc-400"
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
                          className={`rounded-lg border p-1.5 ${
                            ex.feedback === "down"
                              ? "border-rose-500/50 bg-rose-950/50 text-rose-300"
                              : "border-zinc-800 bg-zinc-900 text-zinc-400"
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
