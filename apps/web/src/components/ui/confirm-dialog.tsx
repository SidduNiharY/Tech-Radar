"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, Clock, ShieldCheck, X } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type { ConfirmResponse, NormalizedTicket } from "@/lib/api/types";

export interface ConfirmDialogProps {
  ticket: NormalizedTicket | null;
  title?: string;
  confirmLabel?: string;
  destructive?: boolean;
  onClose: () => void;
  onConfirmed?: (response: ConfirmResponse) => void;
}

function secondsLeft(expiresAt: string): number {
  const target = Date.parse(expiresAt);
  if (Number.isNaN(target)) return 0;
  return Math.max(0, Math.ceil((target - Date.now()) / 1000));
}

/**
 * SEC-56 One-Time Confirmation Ticket Dialog.
 * Displays a 60-second countdown from `expiresAt`, posts `{ token }` to `/api/tickets/confirm`
 * with the tab's `X-TR-Session`, and refuses expired tickets.
 */
export function ConfirmDialog({
  ticket,
  title = "Confirm Action",
  confirmLabel = "Confirm",
  destructive = false,
  onClose,
  onConfirmed,
}: ConfirmDialogProps): React.JSX.Element | null {
  const [remaining, setRemaining] = useState<number>(() =>
    ticket ? secondsLeft(ticket.expiresAt) : 0
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!ticket) return;
    setError(null);
    setSubmitting(false);
    setRemaining(secondsLeft(ticket.expiresAt));

    const timer = window.setInterval(() => {
      setRemaining(secondsLeft(ticket.expiresAt));
    }, 500);
    return () => window.clearInterval(timer);
  }, [ticket]);

  if (!ticket) return null;

  const isExpired = remaining <= 0;

  const handleConfirm = async () => {
    if (isExpired || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiFetch<ConfirmResponse>("/api/tickets/confirm", {
        method: "POST",
        body: { token: ticket.token },
      });
      if (res.result === "ok") {
        onConfirmed?.(res);
        onClose();
        return;
      }
      if (res.result === "expired") {
        setRemaining(0);
        setError("This confirmation expired. Try again.");
      } else if (res.result === "used") {
        setError("This confirmation was already used.");
      } else if (res.result === "wrong_session") {
        setError("This confirmation belongs to another browser tab.");
      } else {
        setError(res.message || `Confirmation refused (${res.result}).`);
      }
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Confirmation request failed."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-dialog-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
    >
      <div
        className="fixed inset-0 bg-black/75 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden="true"
      />
      <div className="relative z-10 w-full max-w-md rounded-xl border border-zinc-800 bg-[#121215] p-5 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            {destructive ? (
              <AlertTriangle className="h-5 w-5 text-rose-400" />
            ) : (
              <ShieldCheck className="h-5 w-5 text-emerald-400" />
            )}
            <h2
              id="confirm-dialog-title"
              className="text-base font-semibold text-zinc-100"
            >
              {title}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close confirmation dialog"
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Summary rendered strictly as plain text */}
        <p className="mt-3 break-words rounded-lg border border-zinc-800 bg-zinc-950 p-3 text-sm text-zinc-200">
          {ticket.summary}
        </p>

        <div className="mt-3 flex items-center justify-between font-mono text-xs">
          <span className="flex items-center gap-1.5 text-zinc-400">
            <Clock className="h-3.5 w-3.5" />
            {isExpired ? (
              <span className="text-rose-400">Expired</span>
            ) : (
              <span>Expires in {remaining}s</span>
            )}
          </span>
          <span className="text-zinc-500">One-time tab ticket</span>
        </div>

        {isExpired && !error && (
          <p className="mt-3 rounded-lg border border-rose-500/30 bg-rose-950/30 p-2.5 text-xs text-rose-300">
            This confirmation expired. Try again.
          </p>
        )}

        {error && (
          <p
            role="alert"
            className="mt-3 rounded-lg border border-rose-500/30 bg-rose-950/30 p-2.5 text-xs text-rose-300"
          >
            {error}
          </p>
        )}

        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-zinc-700 px-3.5 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={isExpired || submitting}
            onClick={handleConfirm}
            className={
              destructive
                ? "rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:cursor-not-allowed disabled:opacity-40"
                : "rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
            }
          >
            {submitting ? "Confirming..." : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
