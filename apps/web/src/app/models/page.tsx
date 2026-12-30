"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Cpu,
  Download,
  Gauge,
  Mic,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Thermometer,
} from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type {
  ChangeOutcome,
  GpuStats,
  ModelChangeOut,
  ModelRegistryOut,
  ModelRole,
  ModelsStatus,
  PendingChange,
  PullRequestOut,
} from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

function formatGiB(bytes: number): string {
  return `${(bytes / 1024 ** 3).toFixed(2)} GiB`;
}

const LIVE_VOICE_MODEL_KEY = "tr.live_voice_model";

const ROLE_META: Record<
  ModelRole,
  { label: string; workload: string; badge: string }
> = {
  worker: {
    label: "Daily Worker",
    workload: "Ask Vault RAG answers, summaries, flashcards, quizzes & daily tasks",
    badge: "Primary",
  },
  checker: {
    label: "Safety Checker",
    workload: "Independent family verification of citations & injection guard (SEC-16)",
    badge: "Verifier",
  },
  night: {
    label: "Night Deep Thinker",
    workload: "Overnight deep dives, formula sheets, benchmarks & FSRS optimization",
    badge: "Overnight",
  },
  embed: {
    label: "Vault Embeddings",
    workload: "pgvector semantic search & hybrid BM25 retrieval indexing",
    badge: "Vector",
  },
  vision: {
    label: "Vision & OCR",
    workload: "Diagrams, handwritten notes & exam scorecard inspection",
    badge: "Multimodal",
  },
};

const ROLES: readonly ModelRole[] = ["worker", "checker", "night", "embed", "vision"];

export default function ModelsPage(): React.JSX.Element {
  const [status, setStatus] = useState<ModelsStatus | null>(null);
  const [gpu, setGpu] = useState<GpuStats | null>(null);
  const [registry, setRegistry] = useState<ModelRegistryOut | null>(null);
  const [changes, setChanges] = useState<ModelChangeOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Live voice SLM toggle (shared with /jarvis via localStorage)
  const [liveVoiceModel, setLiveVoiceModel] = useState<string>("gemma4:e2b-it-qat");

  // Switch request state
  const [role, setRole] = useState<ModelRole>("worker");
  const [tag, setTag] = useState("");
  const [reason, setReason] = useState("Owner selected via TUF SLM Control Center");
  const [pending, setPending] = useState<{
    kind: "change" | "rollback";
    data: PendingChange;
  } | null>(null);
  const [typedConfirm, setTypedConfirm] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const saved = window.localStorage.getItem(LIVE_VOICE_MODEL_KEY);
      if (saved) setLiveVoiceModel(saved);
    }
  }, []);

  const selectLiveVoiceModel = (nextTag: string) => {
    setLiveVoiceModel(nextTag);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(LIVE_VOICE_MODEL_KEY, nextTag);
    }
    setNotice(
      `Jarvis Live Voice SLM set to ${nextTag}. Your next Go Live call on /jarvis will use it.`
    );
  };

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    const [stRes, gpuRes, regRes, chRes] = await Promise.allSettled([
      apiFetch<ModelsStatus>("/api/models/status"),
      apiFetch<GpuStats | null>("/api/models/gpu"),
      apiFetch<ModelRegistryOut>("/api/models/registry"),
      apiFetch<ModelChangeOut[]>("/api/models/changes"),
    ]);

    if (stRes.status === "fulfilled") setStatus(stRes.value);
    if (gpuRes.status === "fulfilled") setGpu(gpuRes.value);
    if (regRes.status === "fulfilled") setRegistry(regRes.value);
    if (chRes.status === "fulfilled") {
      setChanges(Array.isArray(chRes.value) ? chRes.value : []);
    }

    if (stRes.status === "rejected" && regRes.status === "rejected") {
      setError(
        stRes.reason instanceof BffClientError
          ? stRes.reason.detail
          : "Failed to load model status and registry."
      );
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const initiateSwitch = async (
    targetRole: ModelRole,
    targetTag: string,
    switchReason: string
  ) => {
    if (!targetTag.trim() || !switchReason.trim() || busy) return;
    setRole(targetRole);
    setTag(targetTag);
    setReason(switchReason);
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const p = await apiFetch<PendingChange>("/api/models/changes", {
        method: "POST",
        body: {
          role: targetRole,
          tag: targetTag.trim(),
          reason: switchReason.trim(),
        },
      });
      setPending({ kind: "change", data: p });
      setTypedConfirm("");
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Model switch request refused."
      );
    } finally {
      setBusy(false);
    }
  };

  const requestSwitch = async (e: React.FormEvent) => {
    e.preventDefault();
    await initiateSwitch(role, tag, reason);
  };

  const requestRollback = async (changeId: number) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const p = await apiFetch<PendingChange>(
        `/api/models/changes/${changeId}/rollback`,
        { method: "POST" }
      );
      setPending({ kind: "rollback", data: p });
      setTypedConfirm("");
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Rollback request refused."
      );
    } finally {
      setBusy(false);
    }
  };

  const confirmPending = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pending || busy) return;
    setBusy(true);
    setError(null);
    try {
      const url =
        pending.kind === "change"
          ? `/api/models/changes/${pending.data.pending_id}/confirm`
          : `/api/models/rollbacks/${pending.data.pending_id}/confirm`;
      const outcome = await apiFetch<ChangeOutcome>(url, {
        method: "POST",
        body: { confirm: typedConfirm.trim(), token: pending.data.token },
      });
      setNotice(outcome.message || "Model assignment updated.");
      setPending(null);
      setTypedConfirm("");
      setTag("");
      void loadAll();
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Confirmation failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const queuePull = async (targetTag: string, targetRole: string) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<PullRequestOut>("/api/models/requests", {
        method: "POST",
        body: { tag: targetTag, role: targetRole },
      });
      setNotice(res.message);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Could not queue pull request."
      );
    } finally {
      setBusy(false);
    }
  };

  const ramUsed =
    status && status.ram_total_bytes > 0
      ? status.ram_total_bytes - status.ram_available_bytes
      : 0;
  const ramPct =
    status && status.ram_total_bytes > 0
      ? Math.round((ramUsed / status.ram_total_bytes) * 100)
      : 0;
  const gpuPct =
    gpu && gpu.mem_total > 0 ? Math.round((gpu.mem_used / gpu.mem_total) * 100) : 0;

  const roleMap = new Map(
    (registry?.roles ?? []).map((r) => [r.role, r])
  );
  const liveVoiceCandidates = (registry?.approved ?? []).filter(
    (m) => m.roles.includes("worker") || m.roles.includes("checker")
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="TUF SLM Control Center"
        subtitle="Select and toggle local Ollama SLMs per workload on your RTX 3060 with live VRAM telemetry and owner-confirmed switching."
        actions={
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900/75 px-3 py-1.5 font-mono text-xs text-slate-200 hover:border-cyan-400/45"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void loadAll()} />}
      {notice && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-400/35 bg-emerald-950/35 px-4 py-2.5 text-xs text-emerald-200">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
          <span>{notice}</span>
        </div>
      )}

      {loading ? (
        <LoadingState label="Querying local Ollama runtime & RTX 3060 telemetry..." />
      ) : !status && !registry ? (
        <EmptyState
          title="Model service unavailable"
          description="Could not reach the backend model status or registry endpoints."
        />
      ) : (
        <>
          {/* Hardware Telemetry: RTX 3060 VRAM + Host RAM + Loaded Models */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {/* GPU Telemetry Card */}
            <section className="aurora-panel space-y-3 p-5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Gauge className="h-4 w-4 text-cyan-400" />
                  <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-cyan-300">
                    TUF GPU Telemetry
                  </h2>
                </div>
                {gpu && (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-[11px] text-emerald-300">
                    <Thermometer className="h-3 w-3" />
                    {gpu.temp_c}°C · {gpu.util_pct}% util
                  </span>
                )}
              </div>

              {gpu ? (
                <>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="truncate text-sm font-semibold text-slate-100">
                      {gpu.name}
                    </span>
                    <span className="shrink-0 font-mono text-xs text-cyan-200">
                      {formatGiB(gpu.mem_used)} / {formatGiB(gpu.mem_total)} ({gpuPct}%)
                    </span>
                  </div>
                  <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-900">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-cyan-400 via-indigo-400 to-emerald-400 transition-all"
                      style={{ width: `${Math.min(100, gpuPct)}%` }}
                    />
                  </div>
                </>
              ) : (
                <p className="text-xs text-slate-400">
                  GPU telemetry service offline or non-NVIDIA host.
                </p>
              )}

              {status && (
                <div className="space-y-1.5 pt-2">
                  <div className="flex items-center justify-between font-mono text-[11px] text-slate-400">
                    <span>Host RAM</span>
                    <span>
                      {formatGiB(ramUsed)} / {formatGiB(status.ram_total_bytes)} ({ramPct}%)
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-900">
                    <div
                      className="h-full rounded-full bg-indigo-400/80"
                      style={{ width: `${ramPct}%` }}
                    />
                  </div>
                </div>
              )}
            </section>

            {/* Currently Loaded in Ollama VRAM */}
            <section className="aurora-panel space-y-3 p-5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Cpu className="h-4 w-4 text-indigo-400" />
                  <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-indigo-300">
                    Active in Ollama VRAM ({status?.loaded.length ?? 0})
                  </h2>
                </div>
                <span className="font-mono text-[11px] text-slate-400">
                  Installed: {registry?.installed?.length ?? 0}
                </span>
              </div>

              {!status || status.loaded.length === 0 ? (
                <p className="text-xs text-slate-400">
                  Ollama is idle (models load on demand in ~1–2s and unload automatically).
                </p>
              ) : (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {status.loaded.map((m) => (
                    <div
                      key={m.name}
                      className="rounded-xl border border-cyan-400/25 bg-slate-950/75 p-3 font-mono text-xs"
                    >
                      <div className="break-all font-semibold text-cyan-100">
                        {m.name}
                      </div>
                      <div className="mt-1 text-[11px] text-slate-400">
                        VRAM {formatGiB(m.size_vram_bytes)} · Total {formatGiB(m.size_bytes)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          {/* Pending Typed Confirmation Gate (SEC-30) */}
          {pending && (
            <form
              onSubmit={confirmPending}
              className="space-y-3 rounded-2xl border border-amber-400/45 bg-amber-950/35 p-5 shadow-lg backdrop-blur-xl"
            >
              <div className="flex items-center gap-2 text-amber-200">
                <ShieldCheck className="h-4 w-4 text-amber-400" />
                <span className="font-mono text-xs font-semibold uppercase tracking-wider">
                  Owner Typed Confirmation Required (SEC-30)
                </span>
              </div>
              <p className="text-sm text-amber-100">{pending.data.summary}</p>
              <p className="font-mono text-xs text-slate-300">
                Type exactly:{" "}
                <span className="rounded bg-slate-950 px-2 py-0.5 font-bold text-amber-300">
                  {pending.data.confirm_text}
                </span>
              </p>
              <input
                type="text"
                value={typedConfirm}
                onChange={(e) => setTypedConfirm(e.target.value)}
                placeholder={pending.data.confirm_text}
                className="w-full rounded-xl border border-amber-400/35 bg-slate-950/90 px-3.5 py-2.5 font-mono text-xs text-slate-100"
              />
              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={typedConfirm.trim() !== pending.data.confirm_text || busy}
                  className="rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
                >
                  Confirm {pending.kind}
                </button>
                <button
                  type="button"
                  onClick={() => setPending(null)}
                  className="rounded-xl border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Cancel
                </button>
              </div>
            </form>
          )}

          {/* Per-Task Interactive SLM Selector Grid */}
          {registry && (
            <section className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-slate-100">
                    Select SLM per Workload on TUF
                  </h2>
                  <p className="text-xs text-slate-400">
                    Toggle which local model handles each job. Worker and Safety Checker must stay on different model families (e.g. Qwen vs Gemma).
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {/* Special Instant Card: Jarvis Live Voice SLM */}
                <div className="aurora-panel flex flex-col justify-between space-y-3 p-4">
                  <div className="space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-2 text-sm font-semibold text-slate-50">
                        <Mic className="h-4 w-4 text-cyan-400" />
                        Jarvis Live Voice
                      </span>
                      <span className="rounded-full border border-cyan-400/35 bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] text-cyan-200">
                        Instant Toggle
                      </span>
                    </div>
                    <p className="text-xs text-slate-400">
                      Real-time hands-free WebRTC voice model on /jarvis (synced immediately).
                    </p>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {liveVoiceCandidates.map((m) => {
                      const active = liveVoiceModel === m.tag;
                      return (
                        <button
                          key={m.tag}
                          type="button"
                          disabled={!m.installed}
                          onClick={() => selectLiveVoiceModel(m.tag)}
                          title={m.installed ? m.note : "Pull model on TUF first"}
                          className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 font-mono text-xs transition-all disabled:cursor-not-allowed disabled:opacity-45 ${
                            active
                              ? "border-cyan-400/70 bg-cyan-500/20 font-semibold text-cyan-100 shadow-[0_0_18px_-6px_rgba(34,211,238,0.65)]"
                              : "border-slate-700/80 bg-slate-900/75 text-slate-200 hover:border-cyan-400/45"
                          }`}
                        >
                          {active && <Sparkles className="h-3 w-3 text-cyan-300" />}
                          <span>{m.tag}</span>
                          <span className="text-[10px] text-slate-400">
                            {m.installed ? m.family : "unpulled"}
                          </span>
                        </button>
                      );
                    })}
                  </div>

                  <div className="flex items-center justify-between pt-1 text-[11px] text-slate-400">
                    <span>Active: <strong className="font-mono text-cyan-200">{liveVoiceModel}</strong></span>
                    <Link href="/jarvis" className="text-cyan-300 hover:underline">
                      Open Jarvis →
                    </Link>
                  </div>
                </div>

                {/* Standard Backend Roles */}
                {ROLES.map((r) => {
                  const meta = ROLE_META[r];
                  const activeAssignment = roleMap.get(r);
                  const candidates = registry.approved.filter((m) =>
                    m.roles.includes(r)
                  );
                  return (
                    <div
                      key={r}
                      className="aurora-panel flex flex-col justify-between space-y-3 p-4"
                    >
                      <div className="space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm font-semibold text-slate-50">
                            {meta.label}{" "}
                            <span className="font-mono text-[11px] font-normal text-slate-400">
                              ({r})
                            </span>
                          </span>
                          <span className="rounded-full border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 font-mono text-[10px] text-indigo-200">
                            {meta.badge}
                          </span>
                        </div>
                        <p className="text-xs text-slate-400">{meta.workload}</p>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        {candidates.map((m) => {
                          const isCurrent = activeAssignment?.tag === m.tag;
                          return (
                            <div key={m.tag} className="inline-flex items-center gap-1">
                              <button
                                type="button"
                                disabled={isCurrent || !m.installed || busy}
                                onClick={() =>
                                  void initiateSwitch(
                                    r,
                                    m.tag,
                                    `Owner switched ${r} to ${m.tag} via SLM Control Center`
                                  )
                                }
                                title={
                                  isCurrent
                                    ? "Currently active for this role"
                                    : m.installed
                                      ? `Switch ${r} to ${m.tag}`
                                      : "Not pulled on TUF yet — use Pull button"
                                }
                                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 font-mono text-xs transition-all disabled:cursor-not-allowed ${
                                  isCurrent
                                    ? "border-emerald-400/70 bg-emerald-500/20 font-semibold text-emerald-100"
                                    : m.installed
                                      ? "border-slate-700/80 bg-slate-900/75 text-slate-200 hover:border-cyan-400/50 hover:text-cyan-100"
                                      : "border-slate-800 bg-slate-950/50 text-slate-500"
                                }`}
                              >
                                {isCurrent && (
                                  <CheckCircle2 className="h-3 w-3 text-emerald-300" />
                                )}
                                <span>{m.tag}</span>
                                <span className="text-[10px] opacity-75">{m.family}</span>
                              </button>
                              {!m.installed && (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void queuePull(m.tag, r)}
                                  title={`Queue pull request for ${m.tag}`}
                                  className="rounded-lg border border-slate-700/70 bg-slate-900/70 p-1.5 text-slate-400 hover:border-cyan-400/45 hover:text-cyan-200"
                                >
                                  <Download className="h-3 w-3" />
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      <div className="flex items-center justify-between pt-1 font-mono text-[11px] text-slate-400">
                        <span>
                          Active:{" "}
                          <strong className="text-emerald-300">
                            {activeAssignment?.tag ?? "default"}
                          </strong>
                        </span>
                        <span>family: {activeAssignment?.family ?? "—"}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* Custom / Advanced Switch Form */}
          {registry && (
            <section className="aurora-panel space-y-3 p-5">
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-400">
                Custom Role Switch (With Audit Reason)
              </h2>
              <form onSubmit={requestSwitch} className="space-y-3">
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <select
                    value={role}
                    onChange={(e) => setRole(e.target.value as ModelRole)}
                    aria-label="Model role"
                    className="rounded-xl border border-slate-700/80 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                  >
                    {ROLES.map((r) => (
                      <option key={r} value={r}>
                        {r} — {ROLE_META[r].label}
                      </option>
                    ))}
                  </select>
                  <select
                    value={tag}
                    onChange={(e) => setTag(e.target.value)}
                    aria-label="Approved model tag"
                    className="rounded-xl border border-slate-700/80 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                  >
                    <option value="">Select approved SLM for {role}...</option>
                    {registry.approved
                      .filter((m) => m.roles.includes(role))
                      .map((m) => (
                        <option key={m.tag} value={m.tag} disabled={!m.installed}>
                          {m.tag} ({m.family}){m.installed ? " · Installed" : " · Not pulled"}
                        </option>
                      ))}
                  </select>
                </div>
                <input
                  type="text"
                  maxLength={300}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Reason for switching model"
                  className="w-full rounded-xl border border-slate-700/80 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500"
                />
                <button
                  type="submit"
                  disabled={!tag.trim() || !reason.trim() || busy}
                  className="aurora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs disabled:opacity-40"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Request Switch Ticket
                </button>
              </form>
            </section>
          )}

          {/* Recent Changes with Rollback */}
          {changes.length > 0 && (
            <section className="aurora-panel space-y-3 p-5">
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-400">
                Change History & Rollback
              </h2>
              <div className="divide-y divide-slate-800/70">
                {changes.map((c) => (
                  <div
                    key={c.id}
                    className="flex flex-col gap-2 py-2.5 text-xs sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-slate-100">
                        {c.role}: {c.old_tag} → {c.new_tag}
                      </div>
                      <div className="text-slate-400">
                        {c.reason} · {new Date(c.at).toLocaleString()}
                      </div>
                    </div>
                    {!c.rolled_back && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void requestRollback(c.id)}
                        className="inline-flex shrink-0 items-center gap-1 self-start rounded-xl border border-amber-400/40 bg-amber-950/35 px-2.5 py-1 font-mono text-xs text-amber-200 hover:bg-amber-900/40 sm:self-center"
                      >
                        <RotateCcw className="h-3 w-3" />
                        Rollback
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
