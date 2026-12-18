"use client";

import React from "react";
import { AlertOctagon, AlertTriangle, Info } from "lucide-react";
import type { AlertOut, HeartbeatOut } from "@/lib/api/types";

export const HEARTBEAT_STALE_MS = 26 * 60 * 60 * 1000;

/**
 * Returns true if the alerter heartbeat is missing, unparseable, or older than 26 hours.
 */
export function isHeartbeatStale(
  lastSent: string | null | undefined,
  nowMs: number = Date.now()
): boolean {
  if (!lastSent) return true;
  const parsed = Date.parse(lastSent);
  if (Number.isNaN(parsed)) return true;
  return nowMs - parsed > HEARTBEAT_STALE_MS;
}

/**
 * Renders security alerts strictly as escaped plain text (SEC-28).
 * Never uses dangerouslySetInnerHTML or creates links/images from alert payloads.
 */
export function SecurityAlertList({
  alerts,
}: {
  alerts: AlertOut[];
}): React.JSX.Element {
  return (
    <div className="space-y-2.5">
      {alerts.map((alert, idx) => {
        const isCritical = alert.level === "critical";
        const isWarning = alert.level === "warning";
        return (
          <article
            key={`${alert.at}-${alert.rule}-${idx}`}
            className={`obsidian-panel space-y-2 p-4 ${
              isCritical
                ? "border-rose-500/40 bg-rose-950/15"
                : isWarning
                  ? "border-amber-500/40 bg-amber-950/10"
                  : ""
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                {isCritical ? (
                  <span className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-950/60 px-2 py-0.5 font-mono text-[11px] uppercase text-rose-300">
                    <AlertOctagon className="h-3 w-3" />
                    critical
                  </span>
                ) : isWarning ? (
                  <span className="inline-flex items-center gap-1 rounded border border-amber-500/40 bg-amber-950/60 px-2 py-0.5 font-mono text-[11px] uppercase text-amber-300">
                    <AlertTriangle className="h-3 w-3" />
                    warning
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 font-mono text-[11px] uppercase text-zinc-300">
                    <Info className="h-3 w-3" />
                    info
                  </span>
                )}
                <span className="break-all font-mono text-xs font-semibold text-zinc-100">
                  {alert.rule}
                </span>
                <span className="rounded border border-zinc-800 bg-zinc-950 px-2 py-0.5 font-mono text-[11px] text-zinc-400">
                  {alert.source}
                </span>
                {alert.service && (
                  <span className="rounded border border-zinc-800 bg-zinc-950 px-2 py-0.5 font-mono text-[11px] text-zinc-400">
                    {alert.service}
                  </span>
                )}
              </div>
              <time className="font-mono text-[11px] text-zinc-500">
                {alert.at}
              </time>
            </div>
            <p className="whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-zinc-200">
              {alert.summary}
            </p>
          </article>
        );
      })}
    </div>
  );
}

/**
 * Renders the host alerter heartbeat card, highlighting red if null or >26h old.
 */
export function HeartbeatCard({
  heartbeat,
  nowMs,
}: {
  heartbeat: HeartbeatOut;
  nowMs?: number;
}): React.JSX.Element {
  const stale = isHeartbeatStale(heartbeat.last_sent, nowMs);
  return (
    <div className="space-y-4">
      <div
        data-heartbeat-stale={stale ? "true" : "false"}
        className={`obsidian-panel space-y-3 p-5 ${
          stale
            ? "border-rose-500/50 bg-rose-950/20"
            : "border-emerald-500/40 bg-emerald-950/10"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-mono text-xs uppercase tracking-wider text-zinc-400">
            Host Alerter Heartbeat
          </span>
          <span
            className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] uppercase ${
              stale
                ? "border-rose-500/50 bg-rose-950/60 text-rose-300"
                : "border-emerald-500/40 bg-emerald-950/50 text-emerald-300"
            }`}
          >
            {stale ? "Stale / Missing (>26h)" : "Fresh (<26h)"}
          </span>
        </div>

        <div
          className={`break-words font-mono text-base font-semibold ${
            stale ? "text-rose-300" : "text-emerald-300"
          }`}
        >
          {heartbeat.last_sent
            ? `Last heartbeat: ${heartbeat.last_sent}`
            : "No heartbeat recorded in the last 30 days."}
        </div>

        {stale && (
          <p className="text-xs text-rose-200/90">
            Expected a host alerter heartbeat within the last 26 hours. Verify the host alerter timer and alert log on the server.
          </p>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="obsidian-panel p-4">
          <div className="font-mono text-xs uppercase text-zinc-500">
            Critical alerts (24h)
          </div>
          <div
            className={`mt-1 font-mono text-2xl font-semibold ${
              heartbeat.critical_24h > 0 ? "text-rose-400" : "text-zinc-100"
            }`}
          >
            {heartbeat.critical_24h}
          </div>
        </div>

        <div className="obsidian-panel p-4">
          <div className="font-mono text-xs uppercase text-zinc-500">
            Warnings (24h)
          </div>
          <div
            className={`mt-1 font-mono text-2xl font-semibold ${
              heartbeat.warnings_24h > 0 ? "text-amber-400" : "text-zinc-100"
            }`}
          >
            {heartbeat.warnings_24h}
          </div>
        </div>
      </div>
    </div>
  );
}
