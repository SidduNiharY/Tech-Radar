"use client";

import React from "react";
import { AlertTriangle, Inbox, RefreshCw } from "lucide-react";

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
}): React.JSX.Element {
  return (
    <div className="mb-6 flex flex-col gap-3 border-b border-slate-800/80 pb-5 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <h1 className="bg-gradient-to-r from-white via-cyan-100 to-indigo-200 bg-clip-text text-2xl font-bold tracking-tight text-transparent sm:text-3xl">
          {title}
        </h1>
        {subtitle && (
          <p className="mt-1.5 text-sm text-slate-300/90">{subtitle}</p>
        )}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2">{actions}</div>
      )}
    </div>
  );
}

export function LoadingState({ label = "Loading..." }: { label?: string }): React.JSX.Element {
  return (
    <div className="aurora-panel space-y-3.5 p-6" role="status" aria-live="polite">
      <div className="flex items-center gap-2.5 text-xs font-medium text-cyan-300">
        <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-cyan-400 shadow-[0_0_10px_rgba(34,211,238,0.8)]" />
        <span>{label}</span>
      </div>
      <div className="h-4 w-2/3 animate-pulse rounded-lg bg-slate-800/80" />
      <div className="h-4 w-1/2 animate-pulse rounded-lg bg-slate-800/60" />
      <div className="h-4 w-5/6 animate-pulse rounded-lg bg-slate-800/50" />
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}): React.JSX.Element {
  return (
    <div className="aurora-panel flex flex-col items-center justify-center px-6 py-12 text-center">
      <div className="mb-3.5 flex h-12 w-12 items-center justify-center rounded-2xl border border-cyan-400/25 bg-cyan-500/10 text-cyan-300">
        <Inbox className="h-5 w-5" />
      </div>
      <h2 className="text-base font-semibold text-slate-100">{title}</h2>
      <p className="mt-1.5 max-w-md text-sm text-slate-300/85">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}): React.JSX.Element {
  return (
    <div
      role="alert"
      className="flex flex-col gap-3 rounded-2xl border border-amber-400/35 bg-amber-950/35 p-4 text-sm text-amber-100 backdrop-blur-md sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex min-w-0 items-start gap-3">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
        <div className="min-w-0">
          <div className="font-semibold text-amber-100">Unable to load live data</div>
          <p className="mt-0.5 break-words text-xs text-amber-200/90">{message}</p>
        </div>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex shrink-0 items-center gap-1.5 self-start rounded-xl border border-amber-400/40 bg-amber-500/15 px-3.5 py-1.5 text-xs font-medium text-amber-100 transition-colors hover:bg-amber-500/25 sm:self-center"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </button>
      )}
    </div>
  );
}
