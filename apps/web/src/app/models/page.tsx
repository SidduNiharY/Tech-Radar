"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw, RotateCcw, ShieldCheck } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type {
  ChangeOutcome,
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

const ROLES: readonly ModelRole[] = ["worker", "checker", "night", "embed", "vision"];

export default function ModelsPage(): React.JSX.Element {
  const [status, setStatus] = useState<ModelsStatus | null>(null);
  const [registry, setRegistry] = useState<ModelRegistryOut | null>(null);
  const [changes, setChanges] = useState<ModelChangeOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Switch request form
  const [role, setRole] = useState<ModelRole>("worker");
  const [tag, setTag] = useState("");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState<{
    kind: "change" | "rollback";
    data: PendingChange;
  } | null>(null);
  const [typedConfirm, setTypedConfirm] = useState("");
  const [busy, setBusy] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    const [stRes, regRes, chRes] = await Promise.allSettled([
      apiFetch<ModelsStatus>("/api/models/status"),
      apiFetch<ModelRegistryOut>("/api/models/registry"),
      apiFetch<ModelChangeOut[]>("/api/models/changes"),
    ]);

    if (stRes.status === "fulfilled") setStatus(stRes.value);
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

  const requestSwitch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tag.trim() || !reason.trim() || busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const p = await apiFetch<PendingChange>("/api/models/changes", {
        method: "POST",
        body: { role, tag: tag.trim(), reason: reason.trim() },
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
      setReason("");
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

  return (
    <div className="space-y-6">
      <PageHeader
        title="Models"
        subtitle="Live Ollama VRAM/RAM footprint, approved registry, and typed-confirmation switches."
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

      {error && <ErrorState message={error} onRetry={() => void loadAll()} />}
      {notice && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-4 py-2.5 text-xs text-emerald-300">
          {notice}
        </div>
      )}

      {loading ? (
        <LoadingState label="Querying local model runtime..." />
      ) : !status && !registry ? (
        <EmptyState
          title="Model service unavailable"
          description="Could not reach the backend model status or registry endpoints."
        />
      ) : (
        <>
          {/* Host RAM & Loaded Models */}
          {status && (
            <section className="obsidian-panel space-y-4 p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-mono text-xs font-semibold uppercase text-zinc-400">
                  Runtime Memory
                </h2>
                <span className="font-mono text-xs text-zinc-300">
                  RAM: {formatGiB(ramUsed)} / {formatGiB(status.ram_total_bytes)} ({ramPct}%)
                </span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-900">
                <div
                  className="h-full rounded-full bg-indigo-500"
                  style={{ width: `${ramPct}%` }}
                />
              </div>

              <div className="space-y-2">
                <div className="font-mono text-[11px] uppercase text-zinc-500">
                  Loaded in Ollama ({status.loaded.length})
                </div>
                {status.loaded.length === 0 ? (
                  <p className="text-xs text-zinc-400">
                    No models currently loaded in VRAM/RAM (or Ollama idle).
                  </p>
                ) : (
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {status.loaded.map((m) => (
                      <div
                        key={m.name}
                        className="rounded-lg border border-zinc-800 bg-zinc-950 p-3 font-mono text-xs"
                      >
                        <div className="break-all font-semibold text-zinc-100">
                          {m.name}
                        </div>
                        <div className="mt-1 text-zinc-400">
                          VRAM: {formatGiB(m.size_vram_bytes)} · Total: {formatGiB(m.size_bytes)}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </section>
          )}

          {/* Role Assignments & Approved Registry */}
          {registry && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <section className="obsidian-panel space-y-3 p-4">
                <h2 className="font-mono text-xs font-semibold uppercase text-zinc-400">
                  Active Role Assignments
                </h2>
                <div className="divide-y divide-zinc-800/70">
                  {registry.roles.map((r) => (
                    <div
                      key={r.role}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"
                    >
                      <span className="font-mono uppercase text-emerald-400">
                        {r.role}
                      </span>
                      <span className="break-all font-mono text-zinc-100">
                        {r.tag}
                      </span>
                      <span className="text-zinc-500">{r.family}</span>
                    </div>
                  ))}
                </div>
              </section>

              {/* Propose Model Switch */}
              <section className="obsidian-panel space-y-3 p-4">
                <h2 className="font-mono text-xs font-semibold uppercase text-zinc-400">
                  Switch Role Model (Typed Confirmation)
                </h2>
                <form onSubmit={requestSwitch} className="space-y-3">
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <select
                      value={role}
                      onChange={(e) => setRole(e.target.value as ModelRole)}
                      aria-label="Model role"
                      className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100"
                    >
                      {ROLES.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={tag}
                      onChange={(e) => setTag(e.target.value)}
                      placeholder="Approved tag (e.g. qwen3.5:9b)"
                      className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 placeholder:text-zinc-500"
                    />
                  </div>
                  <input
                    type="text"
                    maxLength={300}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Reason for switching model"
                    className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-500"
                  />
                  <button
                    type="submit"
                    disabled={!tag.trim() || !reason.trim() || busy}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
                  >
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Request Switch Ticket
                  </button>
                </form>

                {pending && (
                  <form
                    onSubmit={confirmPending}
                    className="space-y-3 rounded-lg border border-amber-500/40 bg-amber-950/20 p-3.5"
                  >
                    <p className="text-xs text-amber-200">{pending.data.summary}</p>
                    <p className="font-mono text-xs text-zinc-300">
                      Type exactly:{" "}
                      <span className="font-bold text-amber-300">
                        {pending.data.confirm_text}
                      </span>
                    </p>
                    <input
                      type="text"
                      value={typedConfirm}
                      onChange={(e) => setTypedConfirm(e.target.value)}
                      placeholder={pending.data.confirm_text}
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100"
                    />
                    <div className="flex items-center gap-2">
                      <button
                        type="submit"
                        disabled={
                          typedConfirm.trim() !== pending.data.confirm_text || busy
                        }
                        className="rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
                      >
                        Confirm {pending.kind}
                      </button>
                      <button
                        type="button"
                        onClick={() => setPending(null)}
                        className="rounded-lg border border-zinc-700 px-3 py-1.5 text-xs text-zinc-300"
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                )}
              </section>
            </div>
          )}

          {/* Approved Models */}
          {registry && registry.approved.length > 0 && (
            <section className="obsidian-panel space-y-3 p-4">
              <h2 className="font-mono text-xs font-semibold uppercase text-zinc-400">
                Approved Models
              </h2>
              <div className="divide-y divide-zinc-800/70">
                {registry.approved.map((m) => (
                  <div
                    key={m.tag}
                    className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="break-all font-mono text-xs font-semibold text-zinc-100">
                          {m.tag}
                        </span>
                        <span className="font-mono text-[11px] text-zinc-500">
                          {m.family}
                        </span>
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                            m.installed
                              ? "bg-emerald-950/60 text-emerald-300"
                              : "bg-zinc-900 text-zinc-400"
                          }`}
                        >
                          {m.installed ? "Installed" : "Not installed"}
                        </span>
                      </div>
                      <p className="mt-0.5 text-xs text-zinc-400">
                        Roles: {m.roles.join(", ")} · {m.note}
                      </p>
                    </div>
                    {!m.installed && m.roles[0] && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void queuePull(m.tag, m.roles[0])}
                        className="shrink-0 self-start rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-600 sm:self-center"
                      >
                        Queue Pull Request
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Recent Changes with Rollback */}
          {changes.length > 0 && (
            <section className="obsidian-panel space-y-3 p-4">
              <h2 className="font-mono text-xs font-semibold uppercase text-zinc-400">
                Change History
              </h2>
              <div className="divide-y divide-zinc-800/70">
                {changes.map((c) => (
                  <div
                    key={c.id}
                    className="flex flex-col gap-2 py-2.5 text-xs sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-zinc-100">
                        {c.role}: {c.old_tag} -&gt; {c.new_tag}
                      </div>
                      <div className="text-zinc-400">
                        {c.reason} · {new Date(c.at).toLocaleString()}
                      </div>
                    </div>
                    {!c.rolled_back && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void requestRollback(c.id)}
                        className="inline-flex shrink-0 items-center gap-1 self-start rounded-lg border border-amber-500/40 bg-amber-950/30 px-2.5 py-1 font-mono text-xs text-amber-300 hover:bg-amber-900/30 sm:self-center"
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
