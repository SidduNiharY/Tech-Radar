"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type { AlertOut, HeartbeatOut } from "@/lib/api/types";
import { QuarantinePanel } from "@/components/security/quarantine-panel";
import {
  HeartbeatCard,
  SecurityAlertList,
} from "@/components/security/security-alert-list";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

type SecurityTab = "alerts" | "heartbeat" | "quarantine";
const DAY_OPTIONS = [1, 7, 14, 30] as const;

export default function SecurityPage(): React.JSX.Element {
  const [tab, setTab] = useState<SecurityTab>("alerts");
  const [days, setDays] = useState<number>(7);
  const [alerts, setAlerts] = useState<AlertOut[]>([]);
  const [heartbeat, setHeartbeat] = useState<HeartbeatOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadTelemetry = useCallback(async (windowDays: number) => {
    setLoading(true);
    setError(null);
    try {
      const [alertsRes, hbRes] = await Promise.all([
        apiFetch<AlertOut[]>(`/api/security/alerts?days=${windowDays}`),
        apiFetch<HeartbeatOut>("/api/security/heartbeat"),
      ]);
      setAlerts(Array.isArray(alertsRes) ? alertsRes : []);
      setHeartbeat(hbRes);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load security telemetry from the backend API."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadTelemetry(days);
  }, [days, loadTelemetry]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Security"
        subtitle="Host alerter logs, heartbeat freshness, and intake quarantine review."
        actions={
          <button
            type="button"
            onClick={() => void loadTelemetry(days)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {/* Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-zinc-800 pb-3">
        {(
          [
            { id: "alerts", label: `Alerts (${alerts.length})` },
            { id: "heartbeat", label: "Heartbeat" },
            { id: "quarantine", label: "Quarantine" },
          ] as const
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`rounded-lg border px-3 py-1.5 font-mono text-xs transition-colors ${
              tab === item.id
                ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-300"
                : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {error && tab !== "quarantine" && (
        <ErrorState message={error} onRetry={() => void loadTelemetry(days)} />
      )}

      {tab === "alerts" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <ShieldAlert className="h-4 w-4 text-zinc-400" />
              <span>Alert text is rendered strictly as plain text (SEC-28).</span>
            </div>
            <div className="flex items-center gap-1.5">
              <span className="font-mono text-xs text-zinc-500">Window:</span>
              {DAY_OPTIONS.map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setDays(d)}
                  className={`rounded border px-2 py-1 font-mono text-xs ${
                    days === d
                      ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-300"
                      : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {d}d
                </button>
              ))}
            </div>
          </div>

          {loading ? (
            <LoadingState label="Loading security alerts..." />
          ) : alerts.length === 0 ? (
            <EmptyState
              title="No alerts in this window"
              description={`No host or runtime security alerts were recorded in the last ${days} day(s).`}
            />
          ) : (
            <SecurityAlertList alerts={alerts} />
          )}
        </section>
      )}

      {tab === "heartbeat" && (
        <section>
          {loading ? (
            <LoadingState label="Loading heartbeat telemetry..." />
          ) : !heartbeat ? (
            <EmptyState
              title="Heartbeat unavailable"
              description="Could not retrieve heartbeat telemetry from the backend API."
            />
          ) : (
            <HeartbeatCard heartbeat={heartbeat} />
          )}
        </section>
      )}

      {tab === "quarantine" && (
        <section>
          <QuarantinePanel />
        </section>
      )}
    </div>
  );
}
