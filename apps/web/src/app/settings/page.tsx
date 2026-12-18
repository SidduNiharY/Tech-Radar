"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Plus,
  RefreshCw,
  Save,
  Trash2,
} from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import {
  ALL_GOALS,
  ALL_SECTIONS,
  type Goal,
  type Section,
  type UserSettings,
} from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

const GOAL_LABELS: Record<Goal, string> = {
  dev: "Full-Stack AI Dev",
  gate: "GATE DA / CS",
  gov: "Govt / Bank Exams",
  current: "World & Current Affairs",
  english: "English & Soft Skills",
};

const SECTION_LABELS: Record<Section, string> = {
  india: "India",
  world: "World",
  politics: "Politics",
  economy: "Economy",
  tech: "Tech",
  science: "Science",
  exams: "Exams",
  daily_life: "Daily Life",
};

export default function SettingsPage(): React.JSX.Element {
  const [settings, setSettings] = useState<UserSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [newExamName, setNewExamName] = useState("");
  const [newExamDate, setNewExamDate] = useState("");

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<UserSettings>("/api/settings");
      setSettings(data);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load user settings."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const toggleSection = (sec: Section) => {
    setSettings((prev) => {
      if (!prev) return prev;
      const exists = prev.sections.includes(sec);
      const next = exists
        ? prev.sections.filter((s) => s !== sec)
        : [...prev.sections, sec];
      if (next.length === 0) return prev;
      return { ...prev, sections: next };
    });
  };

  const movePriority = (index: number, delta: -1 | 1) => {
    setSettings((prev) => {
      if (!prev) return prev;
      const target = index + delta;
      if (target < 0 || target >= prev.exam_priority.length) return prev;
      const copy = [...prev.exam_priority];
      const [moved] = copy.splice(index, 1);
      copy.splice(target, 0, moved);
      return { ...prev, exam_priority: copy };
    });
  };

  const addExamDate = () => {
    const key = newExamName.trim();
    const val = newExamDate.trim();
    if (!key || !/^\d{4}-\d{2}-\d{2}$/.test(val)) return;
    setSettings((prev) =>
      prev
        ? { ...prev, exam_dates: { ...prev.exam_dates, [key]: val } }
        : prev
    );
    setNewExamName("");
    setNewExamDate("");
  };

  const removeExamDate = (examKey: string) => {
    setSettings((prev) => {
      if (!prev) return prev;
      const next = { ...prev.exam_dates };
      delete next[examKey];
      return { ...prev, exam_dates: next };
    });
  };

  const updateWeeklyTarget = (goal: Goal, rawMinutes: string) => {
    const parsed = Number.parseInt(rawMinutes, 10);
    const safeMin = Number.isNaN(parsed) ? 0 : Math.max(0, Math.min(10080, parsed));
    setSettings((prev) =>
      prev
        ? {
            ...prev,
            weekly_targets_min: {
              ...prev.weekly_targets_min,
              [goal]: safeMin,
            },
          }
        : prev
    );
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!settings || saving) return;
    if (!/^\d{2}:\d{2}$/.test(settings.briefing_time)) {
      setError("Briefing time must be formatted as HH:MM (24-hour).");
      return;
    }
    setSaving(true);
    setError(null);
    setStatusMsg(null);
    try {
      const saved = await apiFetch<UserSettings>("/api/settings", {
        method: "PUT",
        body: settings,
      });
      setSettings(saved);
      setStatusMsg("Settings saved.");
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to save user settings."
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        subtitle="Briefing schedule, enabled sections, verified-only default, exam dates, and weekly study targets."
        actions={
          <button
            type="button"
            onClick={() => void loadSettings()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void loadSettings()} />}
      {statusMsg && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-3.5 py-2.5 text-xs text-emerald-300"
        >
          {statusMsg}
        </div>
      )}

      {loading ? (
        <LoadingState label="Loading settings..." />
      ) : !settings ? (
        <EmptyState
          title="Settings unavailable"
          description="Connect the backend API to view and update your preferences."
        />
      ) : (
        <form onSubmit={handleSave} className="space-y-6">
          {/* Briefing & Safety Defaults */}
          <section className="obsidian-panel space-y-4 p-4 sm:p-5">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Briefing &amp; Grounding Defaults
            </h2>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="briefing-time"
                  className="block font-mono text-xs text-zinc-300"
                >
                  Daily Briefing Time (24h HH:MM)
                </label>
                <input
                  id="briefing-time"
                  type="time"
                  value={settings.briefing_time}
                  onChange={(e) =>
                    setSettings({ ...settings, briefing_time: e.target.value })
                  }
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-sm text-zinc-100 focus:border-emerald-500 focus:outline-none"
                />
              </div>

              <div className="flex items-center justify-between gap-3 rounded-lg border border-zinc-800 bg-zinc-950/60 p-3.5">
                <div>
                  <div className="text-sm font-medium text-zinc-100">
                    Verified sources only by default
                  </div>
                  <p className="text-xs text-zinc-400">
                    Default Ask queries to verified sources unless toggled off.
                  </p>
                </div>
                <input
                  type="checkbox"
                  aria-label="Verified sources only by default"
                  checked={settings.verified_only_default}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      verified_only_default: e.target.checked,
                    })
                  }
                  className="h-4 w-4 shrink-0 rounded border-zinc-700 accent-emerald-500"
                />
              </div>
            </div>

            <div className="space-y-2">
              <div className="font-mono text-xs text-zinc-300">
                Enabled Briefing Sections (at least one)
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {ALL_SECTIONS.map((sec) => {
                  const checked = settings.sections.includes(sec);
                  return (
                    <label
                      key={sec}
                      className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-xs transition-colors ${
                        checked
                          ? "border-emerald-500/40 bg-emerald-950/30 text-emerald-200"
                          : "border-zinc-800 bg-zinc-950 text-zinc-400"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleSection(sec)}
                        className="h-3.5 w-3.5 accent-emerald-500"
                      />
                      <span>{SECTION_LABELS[sec]}</span>
                    </label>
                  );
                })}
              </div>
            </div>
          </section>

          {/* Exam Priority Order */}
          <section className="obsidian-panel space-y-3 p-4 sm:p-5">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Goal Priority Order
            </h2>
            <ul className="space-y-2">
              {settings.exam_priority.map((goal, idx) => (
                <li
                  key={goal}
                  className="flex items-center justify-between gap-3 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="font-mono text-zinc-500">{idx + 1}.</span>
                    <span className="font-medium text-zinc-200">
                      {GOAL_LABELS[goal] ?? goal}
                    </span>
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={idx === 0}
                      aria-label={`Move ${goal} up`}
                      onClick={() => movePriority(idx, -1)}
                      className="rounded border border-zinc-800 bg-zinc-900 p-1 text-zinc-300 hover:border-zinc-700 disabled:opacity-30"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={idx === settings.exam_priority.length - 1}
                      aria-label={`Move ${goal} down`}
                      onClick={() => movePriority(idx, 1)}
                      className="rounded border border-zinc-800 bg-zinc-900 p-1 text-zinc-300 hover:border-zinc-700 disabled:opacity-30"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>

          {/* Weekly Study Targets */}
          <section className="obsidian-panel space-y-3 p-4 sm:p-5">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Weekly Targets (minutes per goal)
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {ALL_GOALS.map((goal) => (
                <label
                  key={goal}
                  className="flex flex-col gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950 p-3 text-xs"
                >
                  <span className="text-zinc-300">{GOAL_LABELS[goal]}</span>
                  <input
                    type="number"
                    min={0}
                    max={10080}
                    step={15}
                    value={settings.weekly_targets_min[goal] ?? 0}
                    onChange={(e) => updateWeeklyTarget(goal, e.target.value)}
                    className="rounded border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-sm text-zinc-100 focus:border-emerald-500 focus:outline-none"
                  />
                </label>
              ))}
            </div>
          </section>

          {/* Exam Dates */}
          <section className="obsidian-panel space-y-3 p-4 sm:p-5">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Exam Dates
            </h2>

            {Object.keys(settings.exam_dates).length === 0 ? (
              <p className="text-xs text-zinc-400">No exam dates configured yet.</p>
            ) : (
              <ul className="space-y-2">
                {Object.entries(settings.exam_dates).map(([exam, date]) => (
                  <li
                    key={exam}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs"
                  >
                    <span className="font-medium text-zinc-200">{exam}</span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-zinc-400">{date}</span>
                      <button
                        type="button"
                        aria-label={`Remove ${exam}`}
                        onClick={() => removeExamDate(exam)}
                        className="rounded border border-zinc-800 p-1 text-zinc-400 hover:border-rose-500/40 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <input
                type="text"
                value={newExamName}
                onChange={(e) => setNewExamName(e.target.value)}
                placeholder="Exam key (e.g. gate_da)"
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none"
              />
              <input
                type="date"
                value={newExamDate}
                onChange={(e) => setNewExamDate(e.target.value)}
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={addExamDate}
                disabled={!newExamName.trim() || !newExamDate}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:border-zinc-600 disabled:opacity-40"
              >
                <Plus className="h-3.5 w-3.5" />
                Add Exam Date
              </button>
            </div>
          </section>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
            >
              <Save className="h-4 w-4" />
              {saving ? "Saving..." : "Save Settings"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
