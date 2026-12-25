"use client";

import React, { useMemo } from "react";
import { clsx } from "clsx";

export interface ReadAloudWordTiming {
  word: string;
  start_s: number;
  end_s: number;
  score?: number;
  flagged?: boolean;
}

export interface ReadAloudProps {
  passage: string | null;
  wordTimings?: readonly ReadAloudWordTiming[];
  currentTimeS?: number | null;
}

function normalizeWord(raw: string): string {
  return raw.toLowerCase().replace(/[^a-z0-9']/g, "");
}

export function ReadAloud({
  passage,
  wordTimings = [],
  currentTimeS = null,
}: ReadAloudProps): React.JSX.Element {
  const tokens = useMemo(() => {
    if (!passage || !passage.trim()) return [];
    return passage.trim().split(/\s+/);
  }, [passage]);

  const effectiveTimeS = useMemo(() => {
    if (typeof currentTimeS === "number" && Number.isFinite(currentTimeS)) {
      return currentTimeS;
    }
    if (wordTimings.length > 0) {
      return wordTimings[wordTimings.length - 1].end_s;
    }
    return null;
  }, [currentTimeS, wordTimings]);

  return (
    <section
      aria-label="Read aloud passage"
      className="obsidian-panel space-y-3 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-2">
        <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
          Read-Aloud Passage
        </h2>
        <span className="font-mono text-[11px] text-zinc-400">
          {wordTimings.length} timed {wordTimings.length === 1 ? "word" : "words"}
        </span>
      </div>

      {tokens.length === 0 ? (
        <p className="text-xs text-zinc-400">
          No read-aloud passage loaded yet. Start a Read Aloud session after today&apos;s briefing is generated.
        </p>
      ) : (
        <p className="flex flex-wrap gap-1.5 text-sm leading-relaxed">
          {tokens.map((token, idx) => {
            const timing =
              wordTimings[idx] &&
              (!normalizeWord(token) ||
                !normalizeWord(wordTimings[idx].word) ||
                normalizeWord(wordTimings[idx].word) === normalizeWord(token))
                ? wordTimings[idx]
                : idx < wordTimings.length
                  ? wordTimings[idx]
                  : undefined;

            let wordState: "pending" | "active" | "spoken" | "flagged" = "pending";
            if (timing) {
              const isCurrent =
                effectiveTimeS !== null &&
                effectiveTimeS >= timing.start_s &&
                effectiveTimeS <= timing.end_s + 0.05;
              if (isCurrent) {
                wordState = "active";
              } else if (timing.flagged) {
                wordState = "flagged";
              } else if (effectiveTimeS === null || effectiveTimeS >= timing.start_s) {
                wordState = "spoken";
              }
            }

            return (
              <span
                key={`${idx}-${token}`}
                data-word-index={idx}
                data-word-state={wordState}
                className={clsx(
                  "rounded px-1.5 py-0.5 transition-colors",
                  wordState === "active" &&
                    "bg-emerald-500/30 font-semibold text-emerald-200 ring-1 ring-emerald-400",
                  wordState === "flagged" &&
                    "bg-rose-950/60 text-rose-200 underline decoration-rose-400",
                  wordState === "spoken" && "bg-zinc-800/80 text-zinc-100",
                  wordState === "pending" && "text-zinc-300"
                )}
              >
                {token}
              </span>
            );
          })}
        </p>
      )}
    </section>
  );
}

export default ReadAloud;
