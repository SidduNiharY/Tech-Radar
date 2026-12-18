"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldAlert, Trash2, Unlock } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import {
  normalizeTicketResponse,
  type NormalizedTicket,
  type QuarantineOut,
  type TicketResponse,
} from "@/lib/api/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/state-panels";

export function QuarantinePanel(): React.JSX.Element {
  const [items, setItems] = useState<QuarantineOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [dialogState, setDialogState] = useState<{
    ticket: NormalizedTicket;
    title: string;
    confirmLabel: string;
    destructive: boolean;
  } | null>(null);

  const loadItems = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<QuarantineOut[]>("/api/quarantine");
      setItems(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load quarantine queue."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const proposeAction = async (item: QuarantineOut, action: "release" | "delete") => {
    setBusyId(item.id);
    setError(null);
    setStatusMsg(null);
    try {
      const endpoint =
        action === "release"
          ? `/api/quarantine/${item.id}/propose-release`
          : `/api/quarantine/${item.id}/propose-delete`;
      const raw = await apiFetch<TicketResponse>(endpoint, { method: "POST" });
      const ticket = normalizeTicketResponse(raw);
      if (!ticket) {
        setError("Server did not return a valid confirmation ticket.");
        return;
      }
      setDialogState({
        ticket,
        title: action === "release" ? "Release Quarantined File" : "Delete Quarantined File",
        confirmLabel: action === "release" ? "Release as Flagged" : "Delete Permanently",
        destructive: action === "delete",
      });
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : `Failed to request ${action} confirmation.`
      );
    } finally {
      setBusyId(null);
    }
  };

  if (loading) return <LoadingState label="Loading quarantine items..." />;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-zinc-400">
          Every release or deletion requires a 60-second one-time tab confirmation ticket (SEC-56).
        </p>
        <button
          type="button"
          onClick={() => void loadItems()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      {error && <ErrorState message={error} onRetry={() => void loadItems()} />}
      {statusMsg && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-3.5 py-2.5 text-xs text-emerald-300">
          {statusMsg}
        </div>
      )}

      {items.length === 0 ? (
        <EmptyState
          title="Quarantine is clear"
          description="No held intake files are currently awaiting review."
        />
      ) : (
        <div className="space-y-3">
          {items.map((item) => (
            <div
              key={item.id}
              className="obsidian-panel flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400" />
                  <span className="break-all font-mono text-sm font-medium text-zinc-100">
                    {item.name}
                  </span>
                  <span className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 font-mono text-[11px] text-zinc-400">
                    {item.origin}
                  </span>
                </div>
                {item.reasons.length > 0 && (
                  <ul className="list-disc space-y-0.5 pl-5 text-xs text-amber-300/90">
                    {item.reasons.map((r, i) => (
                      <li key={i} className="break-words">
                        {r}
                      </li>
                    ))}
                  </ul>
                )}
                <div className="font-mono text-[11px] text-zinc-500">
                  Expires: {new Date(item.expires_at).toLocaleString()}
                </div>
              </div>

              <div className="flex shrink-0 flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={busyId === item.id}
                  onClick={() => void proposeAction(item, "release")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-900/40 disabled:opacity-50"
                >
                  <Unlock className="h-3.5 w-3.5" />
                  Release
                </button>
                <button
                  type="button"
                  disabled={busyId === item.id}
                  onClick={() => void proposeAction(item, "delete")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-950/40 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-900/40 disabled:opacity-50"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <ConfirmDialog
        ticket={dialogState?.ticket ?? null}
        title={dialogState?.title}
        confirmLabel={dialogState?.confirmLabel}
        destructive={dialogState?.destructive}
        onClose={() => setDialogState(null)}
        onConfirmed={(res) => {
          setStatusMsg(res.message || "Action confirmed.");
          void loadItems();
        }}
      />
    </div>
  );
}
