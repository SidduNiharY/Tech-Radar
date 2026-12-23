"use client";

import React from "react";
import { clsx } from "clsx";

export type VoiceLiveMode =
  | "conversation"
  | "interview_tech"
  | "interview_hr"
  | "interview_bank"
  | "gd"
  | "debate"
  | "roleplay"
  | "explain"
  | "read_aloud"
  | "shadowing";

export interface VoiceModeOption {
  id: VoiceLiveMode;
  label: string;
  category: "Fluency" | "Interviews" | "Discussion" | "Speech Drill";
  description: string;
}

export const VOICE_LIVE_MODES: readonly VoiceModeOption[] = [
  {
    id: "conversation",
    label: "Conversation",
    category: "Fluency",
    description: "Natural dialogue with implicit grammar recasts and post-session coaching.",
  },
  {
    id: "explain",
    label: "Explain Back",
    category: "Fluency",
    description: "Teach a due revision topic aloud in your own words.",
  },
  {
    id: "interview_tech",
    label: "Tech Interview",
    category: "Interviews",
    description: "Project and system design questions grounded in your vault.",
  },
  {
    id: "interview_hr",
    label: "HR Interview",
    category: "Interviews",
    description: "Behavioral questions paired with your STAR stories.",
  },
  {
    id: "interview_bank",
    label: "Bank Panel",
    category: "Interviews",
    description: "Banking panel questions with verified facts and regional context.",
  },
  {
    id: "gd",
    label: "Group Discussion",
    category: "Discussion",
    description: "Structured multi-angle discussion on current affairs.",
  },
  {
    id: "debate",
    label: "Debate",
    category: "Discussion",
    description: "Defend and counter-argue positions clearly under pressure.",
  },
  {
    id: "roleplay",
    label: "Role Play",
    category: "Discussion",
    description: "Workplace and stakeholder communication scenarios.",
  },
  {
    id: "read_aloud",
    label: "Read Aloud",
    category: "Speech Drill",
    description: "Read a briefing passage with live word-timing highlights.",
  },
  {
    id: "shadowing",
    label: "Shadowing",
    category: "Speech Drill",
    description: "Mirror coach cadence and compare pitch contours afterward.",
  },
] as const;

export interface ModePickerProps {
  mode: VoiceLiveMode;
  disabled?: boolean;
  onChange: (mode: VoiceLiveMode) => void;
}

export function ModePicker({
  mode,
  disabled = false,
  onChange,
}: ModePickerProps): React.JSX.Element {
  const activeOption =
    VOICE_LIVE_MODES.find((item) => item.id === mode) ?? VOICE_LIVE_MODES[0];

  return (
    <section
      aria-label="Practice mode selection"
      className="obsidian-panel space-y-3 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-zinc-100">Practice Mode</h2>
          <p className="text-xs text-zinc-300">{activeOption.description}</p>
        </div>
        <span className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 font-mono text-[11px] text-zinc-300">
          {activeOption.category}
        </span>
      </div>

      <div
        role="group"
        aria-label="Voice coach modes"
        className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5"
      >
        {VOICE_LIVE_MODES.map((item) => {
          const selected = item.id === mode;
          return (
            <button
              key={item.id}
              type="button"
              disabled={disabled}
              aria-pressed={selected}
              onClick={() => onChange(item.id)}
              className={clsx(
                "flex flex-col items-start rounded-lg border px-3 py-2 text-left transition-colors focus:outline-none focus:ring-2 focus:ring-emerald-400 disabled:cursor-not-allowed disabled:opacity-50",
                selected
                  ? "border-emerald-500/60 bg-emerald-950/50 text-zinc-100"
                  : "border-zinc-800 bg-zinc-950/80 text-zinc-300 hover:border-zinc-700 hover:text-zinc-100"
              )}
            >
              <span className="text-xs font-semibold">{item.label}</span>
              <span className="mt-0.5 font-mono text-[10px] text-zinc-400">
                {item.category}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

export default ModePicker;
