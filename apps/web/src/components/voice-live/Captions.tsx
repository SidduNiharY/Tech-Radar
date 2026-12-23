"use client";

import React from "react";
import { clsx } from "clsx";

export interface CaptionEntry {
  id: string;
  speaker: "user" | "coach";
  text: string;
  final?: boolean;
}

export interface CaptionsProps {
  entries: readonly CaptionEntry[];
}

export function Captions({ entries }: CaptionsProps): React.JSX.Element {
  return (
    <section
      aria-label="Live captions"
      className="obsidian-panel space-y-3 p-4"
    >
      <div className="flex items-center justify-between border-b border-zinc-800 pb-2">
        <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
          Live Captions
        </h2>
        <span className="font-mono text-[11px] text-zinc-400">
          {entries.length} {entries.length === 1 ? "turn" : "turns"}
        </span>
      </div>

      <div
        role="log"
        aria-live="polite"
        aria-label="Conversation transcript"
        className="max-h-72 space-y-2.5 overflow-y-auto pr-1"
      >
        {entries.length === 0 ? (
          <p className="text-xs text-zinc-400">
            Transcript captions for you and the coach appear here during an active session.
          </p>
        ) : (
          entries.map((entry) => (
            <div
              key={entry.id}
              data-speaker={entry.speaker}
              className={clsx(
                "rounded-lg border p-3 text-sm",
                entry.speaker === "user"
                  ? "ml-4 border-zinc-700 bg-zinc-900/80 text-zinc-100"
                  : "mr-4 border-indigo-500/30 bg-indigo-950/30 text-zinc-100"
              )}
            >
              <div className="mb-1 flex items-center justify-between font-mono text-[11px] text-zinc-300">
                <span>{entry.speaker === "user" ? "You" : "Coach"}</span>
                {entry.final === false && (
                  <span className="text-emerald-300">speaking...</span>
                )}
              </div>
              <p className="whitespace-pre-wrap break-words">{entry.text}</p>
            </div>
          ))
        )}
      </div>
    </section>
  );
}

export default Captions;
