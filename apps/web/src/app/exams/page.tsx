"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type {
  CountdownOut,
  CoverageCell,
  DrillOut,
  MocksResponse,
  PyqOut,
  SourceOut,
  TypingPassage,
  WeightOut,
} from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

type ExamTab =
  | "coverage"
  | "drills"
  | "pyq"
  | "typing"
  | "mocks"
  | "weights"
  | "sources";

const EXAMS = [
  { id: "gate", label: "GATE CS" },
  { id: "ssc_cgl", label: "SSC CGL" },
  { id: "bank", label: "Bank Exams" },
];

export default function ExamsPage(): React.JSX.Element {
  const [exam, setExam] = useState("gate");
  const [tab, setTab] = useState<ExamTab>("coverage");
  const [countdowns, setCountdowns] = useState<CountdownOut[]>([]);
  const [coverage, setCoverage] = useState<CoverageCell[]>([]);
  const [drills, setDrills] = useState<DrillOut[]>([]);
  const [pyq, setPyq] = useState<PyqOut | null>(null);
  const [typing, setTyping] = useState<TypingPassage | null>(null);
  const [typedText, setTypedText] = useState("");
  const [typingStartedAt, setTypingStartedAt] = useState<number | null>(null);
  const [mocks, setMocks] = useState<MocksResponse | null>(null);
  const [weights, setWeights] = useState<WeightOut[]>([]);
  const [sources, setSources] = useState<SourceOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadCountdown = useCallback(async () => {
    try {
      const c = await apiFetch<CountdownOut[]>("/api/exams/countdown");
      setCountdowns(Array.isArray(c) ? c : []);
    } catch {
      setCountdowns([]);
    }
  }, []);

  const loadTab = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (tab === "coverage") {
        const res = await apiFetch<CoverageCell[]>(
          `/api/exams/coverage?exam=${encodeURIComponent(exam)}`
        );
        setCoverage(Array.isArray(res) ? res : []);
      } else if (tab === "drills") {
        const res = await apiFetch<DrillOut[]>("/api/exams/drills/today");
        setDrills(Array.isArray(res) ? res : []);
      } else if (tab === "pyq") {
        try {
          const res = await apiFetch<PyqOut>(
            `/api/exams/pyq/next?exam=${encodeURIComponent(exam)}`
          );
          setPyq(res);
        } catch (err) {
          if (err instanceof BffClientError && err.status === 404) {
            setPyq(null);
          } else {
            throw err;
          }
        }
      } else if (tab === "typing") {
        const res = await apiFetch<TypingPassage>("/api/exams/typing/passage");
        setTyping(res);
        setTypedText("");
        setTypingStartedAt(null);
      } else if (tab === "mocks") {
        const res = await apiFetch<MocksResponse>("/api/exams/mocks");
        setMocks(res);
      } else if (tab === "weights") {
        const res = await apiFetch<WeightOut[]>(
          `/api/exams/weights?exam=${encodeURIComponent(exam)}`
        );
        setWeights(Array.isArray(res) ? res : []);
      } else if (tab === "sources") {
        const res = await apiFetch<SourceOut[]>(
          `/api/exams/sources?exam=${encodeURIComponent(exam)}&status=suggested`
        );
        setSources(Array.isArray(res) ? res : []);
      }
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Failed to load exam data."
      );
    } finally {
      setLoading(false);
    }
  }, [exam, tab]);

  useEffect(() => {
    void loadCountdown();
  }, [loadCountdown]);

  useEffect(() => {
    void loadTab();
  }, [loadTab]);

  const computeTypingStats = () => {
    if (!typing || !typedText) return { wpm: 0, accuracy: 100 };
    const elapsedMin = typingStartedAt
      ? Math.max((Date.now() - typingStartedAt) / 60_000, 1 / 60)
      : 1 / 60;
    let correct = 0;
    for (let i = 0; i < typedText.length; i++) {
      if (typedText[i] === typing.passage[i]) correct++;
    }
    const accuracy = Math.round((correct / typedText.length) * 100);
    const wpm = Math.round(typedText.length / 5 / elapsedMin);
    return { wpm, accuracy };
  };

  const typingStats = computeTypingStats();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Exams"
        subtitle="Syllabus coverage, past papers, daily drills, typing practice, mocks, and weightage."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={exam}
              onChange={(e) => setExam(e.target.value)}
              aria-label="Select exam"
              className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-200 focus:border-emerald-500 focus:outline-none"
            >
              {EXAMS.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => void loadTab()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        }
      />

      {/* Countdown pills */}
      {countdowns.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {countdowns.map((c) => (
            <div
              key={c.exam}
              className={`rounded-lg border px-3 py-1.5 font-mono text-xs ${
                c.final_30
                  ? "border-amber-500/40 bg-amber-950/30 text-amber-200"
                  : "border-zinc-800 bg-zinc-900 text-zinc-300"
              }`}
            >
              <span className="font-semibold uppercase">{c.exam}</span>:{" "}
              {c.days_left}d ({c.date})
              {c.final_30 ? " · FINAL 30" : ""}
            </div>
          ))}
        </div>
      )}

      {/* Sub-tabs */}
      <div className="flex flex-wrap gap-1.5">
        {(
          [
            ["coverage", "Coverage"],
            ["drills", "Drills"],
            ["pyq", "PYQ"],
            ["typing", "Typing"],
            ["mocks", "Mocks & Cutoffs"],
            ["weights", "Weights"],
            ["sources", "Sources"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`rounded-lg border px-3 py-1.5 font-mono text-xs ${
              tab === key
                ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-300"
                : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {error && <ErrorState message={error} onRetry={() => void loadTab()} />}

      {loading ? (
        <LoadingState label={`Loading ${tab}...`} />
      ) : tab === "coverage" ? (
        coverage.length === 0 ? (
          <EmptyState
            title="No syllabus topics imported"
            description={`No syllabus coverage rows found for ${exam}.`}
          />
        ) : (
          <div className="obsidian-panel overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-zinc-800 bg-zinc-900/70 font-mono text-zinc-400">
                <tr>
                  <th className="px-3 py-2.5">Subject</th>
                  <th className="px-3 py-2.5">Topic</th>
                  <th className="px-3 py-2.5">Minutes</th>
                  <th className="px-3 py-2.5">Revisions</th>
                  <th className="px-3 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {coverage.map((c, idx) => (
                  <tr key={`${c.subject}-${c.topic}-${idx}`}>
                    <td className="px-3 py-2.5 text-zinc-300">{c.subject}</td>
                    <td className="px-3 py-2.5 text-zinc-100">{c.topic}</td>
                    <td className="px-3 py-2.5 font-mono text-zinc-300">
                      {c.studied_minutes}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-zinc-300">
                      {c.revisions_done}
                    </td>
                    <td className="px-3 py-2.5 font-mono">
                      {c.covered ? (
                        <span className="text-emerald-400">Covered</span>
                      ) : c.has_source ? (
                        <span className="text-amber-300">
                          Has {c.n_sources} source(s)
                        </span>
                      ) : (
                        <span className="text-zinc-500">Not started</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : tab === "drills" ? (
        drills.length === 0 ? (
          <EmptyState
            title="No drills today"
            description="Daily speed drills will appear here once generated."
          />
        ) : (
          <div className="space-y-3">
            {drills.map((d) => (
              <div key={d.n} className="obsidian-panel space-y-2 p-4">
                <div className="flex items-center justify-between font-mono text-xs text-zinc-400">
                  <span>
                    #{d.n + 1} · {d.kind}
                  </span>
                  <span>{d.answered ? "Answered" : "Pending"}</span>
                </div>
                <p className="break-words text-sm text-zinc-100">{d.question}</p>
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {d.options.map((opt, idx) => (
                    <div
                      key={idx}
                      className="rounded border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-300"
                    >
                      {opt}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )
      ) : tab === "pyq" ? (
        !pyq ? (
          <EmptyState
            title="No PYQ available"
            description={`No past-paper questions found for ${exam}.`}
          />
        ) : (
          <div className="obsidian-panel space-y-4 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-xs text-zinc-400">
              <span>
                {pyq.exam.toUpperCase()} {pyq.year} · {pyq.paper} · Q{pyq.number} ({pyq.qtype},{" "}
                {pyq.marks}m)
              </span>
              <span>
                {pyq.topic ? `${pyq.topic} (${pyq.tag_status})` : "Untagged"}
              </span>
            </div>
            <p className="whitespace-pre-wrap break-words text-sm text-zinc-100">
              {pyq.text}
            </p>
            {pyq.options && (
              <ul className="space-y-1.5">
                {pyq.options.map((o, i) => (
                  <li
                    key={i}
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200"
                  >
                    {o}
                  </li>
                ))}
              </ul>
            )}
            <button
              type="button"
              onClick={() => void loadTab()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              Next PYQ
            </button>
          </div>
        )
      ) : tab === "typing" ? (
        !typing || !typing.passage ? (
          <EmptyState
            title="No typing passage"
            description="Add vocabulary sentences to generate a daily typing passage."
          />
        ) : (
          <div className="obsidian-panel space-y-4 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-xs text-zinc-400">
              <span>Keys: {typing.keys}</span>
              <span>
                WPM: {typingStats.wpm} · Accuracy: {typingStats.accuracy}%
              </span>
            </div>
            <p className="select-none rounded-lg border border-zinc-800 bg-zinc-950 p-4 font-mono text-sm leading-relaxed text-zinc-200">
              {typing.passage}
            </p>
            <textarea
              rows={4}
              value={typedText}
              onChange={(e) => {
                if (typingStartedAt === null) setTypingStartedAt(Date.now());
                setTypedText(e.target.value);
              }}
              placeholder="Start typing the passage above..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 p-3 font-mono text-sm text-zinc-100 focus:border-emerald-500 focus:outline-none"
            />
          </div>
        )
      ) : tab === "mocks" ? (
        !mocks || (mocks.mocks.length === 0 && mocks.cutoffs.length === 0) ? (
          <EmptyState
            title="No mocks or cutoffs recorded"
            description="Logged mock test results and reference cutoffs will appear here."
          />
        ) : (
          <div className="space-y-4">
            {mocks.mocks.length > 0 && (
              <div className="obsidian-panel space-y-2 p-4">
                <h2 className="font-mono text-xs uppercase text-zinc-400">
                  Mock Results ({mocks.mocks.length})
                </h2>
                <div className="divide-y divide-zinc-800/70">
                  {mocks.mocks.map((m) => (
                    <div
                      key={m.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                    >
                      <span className="font-semibold uppercase text-zinc-100">
                        {m.exam} · {m.taken_on}
                      </span>
                      <span className="font-mono text-emerald-400">
                        {m.total}
                        {m.max_total !== null ? ` / ${m.max_total}` : ""}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {mocks.cutoffs.length > 0 && (
              <div className="obsidian-panel overflow-x-auto p-4">
                <h2 className="mb-2 font-mono text-xs uppercase text-zinc-400">
                  Reference Cutoffs
                </h2>
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-zinc-800 font-mono text-zinc-500">
                    <tr>
                      <th className="py-1.5 pr-3">Exam</th>
                      <th className="py-1.5 pr-3">Year</th>
                      <th className="py-1.5 pr-3">Tier</th>
                      <th className="py-1.5 pr-3">Category</th>
                      <th className="py-1.5">Score</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/60">
                    {mocks.cutoffs.map((c, idx) => (
                      <tr key={idx}>
                        <td className="py-1.5 pr-3 uppercase text-zinc-200">{c.exam}</td>
                        <td className="py-1.5 pr-3 font-mono text-zinc-400">{c.year}</td>
                        <td className="py-1.5 pr-3 text-zinc-300">{c.tier}</td>
                        <td className="py-1.5 pr-3 text-zinc-300">{c.category}</td>
                        <td className="py-1.5 font-mono text-emerald-400">{c.score}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      ) : tab === "weights" ? (
        weights.length === 0 ? (
          <EmptyState
            title="No imported topic weights"
            description={`No topic weightage records found for ${exam}.`}
          />
        ) : (
          <div className="space-y-3">
            <div className="rounded-lg border border-amber-500/30 bg-amber-950/20 px-3 py-2 font-mono text-xs text-amber-200">
              Label: analysis (unverified) — imported topic weights are directional estimates only.
            </div>
            <div className="obsidian-panel divide-y divide-zinc-800/70">
              {weights.map((w, i) => (
                <div
                  key={`${w.subject}-${w.topic}-${i}`}
                  className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs"
                >
                  <div>
                    <span className="font-medium text-zinc-100">{w.topic}</span>
                    <span className="ml-2 text-zinc-500">({w.subject})</span>
                  </div>
                  <div className="font-mono text-zinc-300">
                    {(w.share * 100).toFixed(1)}% ·{" "}
                    <span className="text-amber-300">analysis (unverified)</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )
      ) : sources.length === 0 ? (
        <EmptyState
          title="No suggested sources"
          description={`No suggested study sources for ${exam}.`}
        />
      ) : (
        <div className="obsidian-panel divide-y divide-zinc-800/70">
          {sources.map((s) => (
            <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 p-4 text-xs">
              <div>
                <div className="font-medium text-zinc-100">{s.label}</div>
                <div className="text-zinc-400">
                  {s.subject} · {s.topic} ({s.kind})
                </div>
              </div>
              <span className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 font-mono text-[11px] text-zinc-300">
                {s.status}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
