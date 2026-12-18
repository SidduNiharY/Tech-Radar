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
    <div className="mb-6 flex flex-col gap-3 border-b border-zinc-800/80 pb-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-xl font-bold tracking-tight text-zinc-100 sm:text-2xl">
          {title}
        </h1>
        {subtitle && (
          <p className="mt-1 text-sm text-zinc-400">{subtitle}</p>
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
    <div className="obsidian-panel space-y-3 p-6" role="status" aria-live="polite">
      <div className="flex items-center gap-2 font-mono text-xs text-zinc-400">
        <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-400" />
        <span>{label}</span>
      </div>
      <div className="h-4 w-2/3 animate-pulse rounded bg-zinc-800/80" />
      <div className="h-4 w-1/2 animate-pulse rounded bg-zinc-800/60" />
      <div className="h-4 w-5/6 animate-pulse rounded bg-zinc-800/50" />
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
    <div className="obsidian-panel flex flex-col items-center justify-center px-6 py-12 text-center">
      <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900 text-zinc-400">
        <Inbox className="h-5 w-5" />
      </div>
      <h2 className="text-sm font-semibold text-zinc-200">{title}</h2>
      <p className="mt-1 max-w-md text-xs text-zinc-400">{description}</p>
      {action && <div className="mt-4">{action}</div>}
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
      className="flex flex-col gap-3 rounded-xl border border-amber-500/30 bg-amber-950/20 p-4 text-sm text-amber-200 sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex items-start gap-2.5 min-w-0">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div className="min-w-0">
          <div className="font-medium text-amber-200">Unable to load live data</div>
          <p className="mt-0.5 break-words text-xs text-amber-300/80">{message}</p>
        </div>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex shrink-0 items-center gap-1.5 self-start rounded-lg border border-amber-500/40 bg-amber-950/50 px-3 py-1.5 font-mono text-xs text-amber-200 hover:bg-amber-900/40 sm:self-center"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </button>
      )}
    </div>
  );
}
