"use client";

import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, HelpCircle, Layers, RefreshCw, XCircle } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type {
  AnswerOutcome,
  CardBackResponse,
  CardOut,
  QuizQuestion,
  RateCardResponse,
} from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

type PracticeTab = "cards" | "quiz";
type RatingValue = 1 | 2 | 3 | 4;

const RATINGS: readonly { value: RatingValue; label: string; keyHint: string; style: string }[] = [
  { value: 1, label: "Again", keyHint: "1", style: "border-rose-500/40 bg-rose-950/40 text-rose-300 hover:bg-rose-900/40" },
  { value: 2, label: "Hard", keyHint: "2", style: "border-amber-500/40 bg-amber-950/40 text-amber-300 hover:bg-amber-900/40" },
  { value: 3, label: "Good", keyHint: "3", style: "border-emerald-500/40 bg-emerald-950/40 text-emerald-300 hover:bg-emerald-900/40" },
  { value: 4, label: "Easy", keyHint: "4", style: "border-indigo-500/40 bg-indigo-950/40 text-indigo-300 hover:bg-indigo-900/40" },
];

export default function PracticePage(): React.JSX.Element {
  const [tab, setTab] = useState<PracticeTab>("cards");
  const [cards, setCards] = useState<CardOut[]>([]);
  const [cardIdx, setCardIdx] = useState(0);
  const [backText, setBackText] = useState<string | null>(null);
  const [lastNextDue, setLastNextDue] = useState<string | null>(null);

  const [quiz, setQuiz] = useState<QuizQuestion[]>([]);
  const [quizIdx, setQuizIdx] = useState(0);
  const [chosen, setChosen] = useState<number | null>(null);
  const [outcome, setOutcome] = useState<AnswerOutcome | null>(null);
  const [score, setScore] = useState({ correct: 0, total: 0 });

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    const [cardsRes, quizRes] = await Promise.allSettled([
      apiFetch<CardOut[]>("/api/practice/cards/due"),
      apiFetch<QuizQuestion[]>("/api/quiz/today"),
    ]);

    if (cardsRes.status === "fulfilled") {
      setCards(Array.isArray(cardsRes.value) ? cardsRes.value : []);
      setCardIdx(0);
      setBackText(null);
    } else {
      setError(
        cardsRes.reason instanceof BffClientError
          ? cardsRes.reason.detail
          : "Failed to load practice queue."
      );
    }

    if (quizRes.status === "fulfilled") {
      setQuiz(Array.isArray(quizRes.value) ? quizRes.value : []);
      setQuizIdx(0);
      setChosen(null);
      setOutcome(null);
      setScore({ correct: 0, total: 0 });
    } else if (cardsRes.status === "fulfilled") {
      setError(
        quizRes.reason instanceof BffClientError
          ? quizRes.reason.detail
          : "Failed to load today's quiz."
      );
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const currentCard = cards[cardIdx] ?? null;

  const revealBack = useCallback(async () => {
    if (!currentCard || backText !== null || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<CardBackResponse>(
        `/api/practice/cards/${currentCard.id}/back`
      );
      setBackText(res.back);
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Failed to reveal card."
      );
    } finally {
      setBusy(false);
    }
  }, [backText, busy, currentCard]);

  const rateCard = useCallback(
    async (rating: RatingValue) => {
      if (!currentCard || backText === null || busy) return;
      setBusy(true);
      setError(null);
      try {
        const res = await apiFetch<RateCardResponse>(
          `/api/practice/cards/${currentCard.id}/rate`,
          { method: "POST", body: { rating } }
        );
        setLastNextDue(res.next_due);
        setCardIdx((i) => i + 1);
        setBackText(null);
      } catch (err) {
        setError(
          err instanceof BffClientError ? err.detail : "Failed to rate card."
        );
      } finally {
        setBusy(false);
      }
    },
    [backText, busy, currentCard]
  );

  // Keyboard shortcuts: Space to reveal, 1-4 to rate
  useEffect(() => {
    if (tab !== "cards") return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      ) {
        return;
      }
      if (e.code === "Space" && backText === null && currentCard) {
        e.preventDefault();
        void revealBack();
      } else if (backText !== null && ["1", "2", "3", "4"].includes(e.key)) {
        e.preventDefault();
        void rateCard(Number(e.key) as RatingValue);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [backText, currentCard, rateCard, revealBack, tab]);

  const currentQuestion = quiz[quizIdx] ?? null;

  const submitAnswer = async (index: number) => {
    if (!currentQuestion || outcome !== null || busy) return;
    setBusy(true);
    setChosen(index);
    setError(null);
    try {
      const res = await apiFetch<AnswerOutcome>(
        `/api/quiz/${currentQuestion.mcq_id}/answer`,
        { method: "POST", body: { chosen: index } }
      );
      setOutcome(res);
      if (!res.already_answered) {
        setScore((prev) => ({
          correct: prev.correct + (res.correct ? 1 : 0),
          total: prev.total + 1,
        }));
      }
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Failed to submit answer."
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Practice"
        subtitle="FSRS due flashcards (Space to flip, 1–4 to rate) and today's grounded quiz."
        actions={
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {/* Tabs */}
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => setTab("cards")}
          className={`inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-xs font-semibold ${
            tab === "cards"
              ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-300"
              : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <Layers className="h-3.5 w-3.5" />
          Flashcards ({Math.max(0, cards.length - cardIdx)} due)
        </button>
        <button
          type="button"
          onClick={() => setTab("quiz")}
          className={`inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-xs font-semibold ${
            tab === "quiz"
              ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-300"
              : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <HelpCircle className="h-3.5 w-3.5" />
          Today&apos;s Quiz ({quiz.length})
        </button>
      </div>

      {error && <ErrorState message={error} onRetry={() => void loadAll()} />}

      {loading ? (
        <LoadingState label="Loading practice session..." />
      ) : tab === "cards" ? (
        !currentCard ? (
          <EmptyState
            title="All due flashcards reviewed"
            description={
              lastNextDue
                ? `Last card scheduled for ${new Date(lastNextDue).toLocaleString()}.`
                : "No flashcards are currently due."
            }
          />
        ) : (
          <div className="obsidian-panel space-y-5 p-5 sm:p-6">
            <div className="flex items-center justify-between font-mono text-xs text-zinc-400">
              <span>
                Card {cardIdx + 1} of {cards.length}
              </span>
              <span>Space: reveal · 1–4: rate</span>
            </div>

            <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-5">
              <div className="font-mono text-[11px] uppercase text-zinc-400">
                Front
              </div>
              <p className="mt-2 whitespace-pre-wrap break-words text-base text-zinc-100">
                {currentCard.front}
              </p>
            </div>

            {backText === null ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => void revealBack()}
                className="w-full rounded-lg bg-indigo-600 py-2.5 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {busy ? "Loading answer..." : "Show Answer"}
              </button>
            ) : (
              <div className="space-y-4">
                <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/15 p-5">
                  <div className="font-mono text-[11px] uppercase text-emerald-400">
                    Back
                  </div>
                  <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-relaxed text-zinc-100">
                    {backText}
                  </p>
                </div>

                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {RATINGS.map((r) => (
                    <button
                      key={r.value}
                      type="button"
                      disabled={busy}
                      onClick={() => void rateCard(r.value)}
                      className={`rounded-lg border px-3 py-2.5 text-xs font-semibold transition-colors disabled:opacity-50 ${r.style}`}
                    >
                      <span className="mr-1 font-mono opacity-75">[{r.keyHint}]</span>
                      {r.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )
      ) : !currentQuestion ? (
        <EmptyState
          title="Quiz complete"
          description={
            score.total > 0
              ? `Session score: ${score.correct}/${score.total}.`
              : "No quiz questions are available for today."
          }
        />
      ) : (
        <div className="obsidian-panel space-y-4 p-5 sm:p-6">
          <div className="flex items-center justify-between font-mono text-xs text-zinc-400">
            <span>
              Question {quizIdx + 1} of {quiz.length}
            </span>
            <span>
              Score: {score.correct}/{score.total}
            </span>
          </div>

          <p className="break-words text-base font-medium text-zinc-100">
            {currentQuestion.question}
          </p>

          <div className="space-y-2">
            {currentQuestion.options.map((opt, idx) => {
              const label = ["A", "B", "C", "D"][idx] ?? String(idx + 1);
              let style =
                "border-zinc-800 bg-zinc-950 text-zinc-200 hover:border-zinc-700";
              if (outcome) {
                if (idx === outcome.correct_index) {
                  style =
                    "border-emerald-500/60 bg-emerald-950/40 text-emerald-200";
                } else if (idx === chosen && !outcome.correct) {
                  style = "border-rose-500/60 bg-rose-950/40 text-rose-200";
                }
              }
              return (
                <button
                  key={idx}
                  type="button"
                  disabled={outcome !== null || busy}
                  onClick={() => void submitAnswer(idx)}
                  className={`flex w-full items-start gap-3 rounded-lg border p-3.5 text-left text-sm transition-colors ${style}`}
                >
                  <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border border-zinc-700 font-mono text-xs">
                    {label}
                  </span>
                  <span className="break-words">{opt}</span>
                </button>
              );
            })}
          </div>

          {outcome && (
            <div className="space-y-3 rounded-lg border border-zinc-800 bg-zinc-900/70 p-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                {outcome.correct ? (
                  <>
                    <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    <span className="text-emerald-300">Correct</span>
                  </>
                ) : (
                  <>
                    <XCircle className="h-4 w-4 text-rose-400" />
                    <span className="text-rose-300">Incorrect</span>
                  </>
                )}
              </div>
              {outcome.explanation && (
                <p className="break-words text-xs leading-relaxed text-zinc-300">
                  {outcome.explanation}
                </p>
              )}
              <button
                type="button"
                onClick={() => {
                  setQuizIdx((i) => i + 1);
                  setChosen(null);
                  setOutcome(null);
                }}
                className="rounded-lg bg-emerald-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-emerald-400"
              >
                Next Question
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
