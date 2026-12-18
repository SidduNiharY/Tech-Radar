"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type { SeriesOut } from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

function Sparkline({ points }: { points: [string, number][] }): React.JSX.Element {
  if (points.length < 2) {
    return (
      <div className="flex h-24 items-center justify-center rounded-lg border border-zinc-800/80 bg-zinc-950 font-mono text-xs text-zinc-500">
        Insufficient points for trend chart
      </div>
    );
  }

  const values = points.map((p) => p[1]);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const width = 320;
  const height = 96;
  const pad = 10;

  const coords = points
    .map(([, val], idx) => {
      const x = pad + (idx / (points.length - 1)) * (width - pad * 2);
      const y = height - pad - ((val - min) / span) * (height - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="h-24 w-full rounded-lg border border-zinc-800/80 bg-zinc-950"
      role="img"
      aria-label="Economic series trend line"
    >
      <polyline
        fill="none"
        stroke="#10b981"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={coords}
      />
    </svg>
  );
}

export default function WorldPage(): React.JSX.Element {
  const [series, setSeries] = useState<SeriesOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadEcon = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<SeriesOut[]>("/api/world/econ");
      setSeries(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load economic series."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadEcon();
  }, [loadEcon]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="World & Economy"
        subtitle="Official macro indicators and recorded economic series from your local database."
        actions={
          <button
            type="button"
            onClick={() => void loadEcon()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void loadEcon()} />}

      {loading ? (
        <LoadingState label="Loading economic indicators..." />
      ) : series.length === 0 ? (
        <EmptyState
          title="No economic series recorded yet"
          description="Series appear here once RBI, World Bank, or manual economic data points are ingested."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {series.map((s) => {
            const latest = s.points[s.points.length - 1];
            const earliest = s.points[0];
            return (
              <article key={s.series} className="obsidian-panel space-y-3 p-4">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h2 className="break-words text-sm font-semibold text-zinc-100">
                      {s.label}
                    </h2>
                    <div className="mt-0.5 font-mono text-[11px] text-zinc-500">
                      {s.series}
                    </div>
                  </div>
                  <span className="shrink-0 rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 font-mono text-[10px] uppercase text-zinc-300">
                    {s.kind}
                  </span>
                </div>

                {latest && (
                  <div className="flex items-baseline gap-2">
                    <span className="text-2xl font-bold text-zinc-100">
                      {latest[1]}
                    </span>
                    <span className="font-mono text-xs text-zinc-400">
                      {s.unit}
                    </span>
                    <span className="ml-auto font-mono text-[11px] text-zinc-500">
                      as of {latest[0]}
                    </span>
                  </div>
                )}

                <Sparkline points={s.points} />

                <p className="break-words text-xs text-zinc-300">{s.change}</p>

                {earliest && latest && (
                  <div className="flex justify-between font-mono text-[10px] text-zinc-500">
                    <span>{earliest[0]}</span>
                    <span>{s.points.length} observations</span>
                    <span>{latest[0]}</span>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
