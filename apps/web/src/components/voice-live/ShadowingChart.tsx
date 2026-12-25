"use client";

import React, { useMemo } from "react";

export type PitchPoint = readonly [number, number];

export interface ShadowingChartProps {
  userPitch: readonly PitchPoint[];
  coachPitch: readonly PitchPoint[];
}

const SVG_WIDTH = 600;
const SVG_HEIGHT = 180;
const PAD_X = 42;
const PAD_Y = 20;

function validPoints(points: readonly PitchPoint[]): PitchPoint[] {
  return points.filter(
    (p) =>
      Array.isArray(p) &&
      p.length === 2 &&
      Number.isFinite(p[0]) &&
      Number.isFinite(p[1]) &&
      p[0] >= 0 &&
      p[1] > 0
  );
}

export function ShadowingChart({
  userPitch,
  coachPitch,
}: ShadowingChartProps): React.JSX.Element {
  const chart = useMemo(() => {
    const cleanUser = validPoints(userPitch);
    const cleanCoach = validPoints(coachPitch);
    const all = [...cleanUser, ...cleanCoach];
    if (all.length === 0) {
      return null;
    }

    let minT = all[0][0];
    let maxT = all[0][0];
    let minHz = all[0][1];
    let maxHz = all[0][1];

    for (const [t, hz] of all) {
      if (t < minT) minT = t;
      if (t > maxT) maxT = t;
      if (hz < minHz) minHz = hz;
      if (hz > maxHz) maxHz = hz;
    }

    const tSpan = Math.max(0.1, maxT - minT);
    const lowHz = Math.max(40, Math.floor(minHz - 15));
    const highHz = Math.max(lowHz + 40, Math.ceil(maxHz + 15));
    const hzSpan = highHz - lowHz;

    const plotW = SVG_WIDTH - PAD_X * 2;
    const plotH = SVG_HEIGHT - PAD_Y * 2;

    const toPolyline = (pts: readonly PitchPoint[]): string =>
      pts
        .map(([t, hz]) => {
          const x = PAD_X + ((t - minT) / tSpan) * plotW;
          const y = PAD_Y + plotH - ((hz - lowHz) / hzSpan) * plotH;
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(" ");

    return {
      userLine: toPolyline(cleanUser),
      coachLine: toPolyline(cleanCoach),
      lowHz,
      highHz,
      durationS: maxT.toFixed(1),
      userCount: cleanUser.length,
      coachCount: cleanCoach.length,
    };
  }, [coachPitch, userPitch]);

  return (
    <section
      aria-label="Shadowing pitch comparison"
      className="obsidian-panel space-y-3 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-2">
        <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-300">
          Shadowing Pitch Contour
        </h2>
        <div className="flex items-center gap-4 font-mono text-[11px] text-zinc-300">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            Your Pitch
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-indigo-400" />
            Coach Pitch
          </span>
        </div>
      </div>

      {!chart ? (
        <p className="text-xs text-zinc-400">
          Complete a shadowing turn to view your pitch curve overlaid against the coach&apos;s contour.
        </p>
      ) : (
        <div className="space-y-2">
          <svg
            role="img"
            aria-label="Your pitch contour compared with coach pitch contour in Hertz"
            viewBox={`0 0 ${SVG_WIDTH} ${SVG_HEIGHT}`}
            className="h-44 w-full rounded-lg border border-zinc-800 bg-zinc-950"
          >
            <line
              x1={PAD_X}
              y1={PAD_Y}
              x2={SVG_WIDTH - PAD_X}
              y2={PAD_Y}
              stroke="rgba(255,255,255,0.08)"
              strokeWidth="1"
            />
            <line
              x1={PAD_X}
              y1={SVG_HEIGHT - PAD_Y}
              x2={SVG_WIDTH - PAD_X}
              y2={SVG_HEIGHT - PAD_Y}
              stroke="rgba(255,255,255,0.12)"
              strokeWidth="1"
            />
            <text
              x={6}
              y={PAD_Y + 4}
              fill="#a1a1aa"
              fontSize="10"
              fontFamily="monospace"
            >
              {chart.highHz}Hz
            </text>
            <text
              x={6}
              y={SVG_HEIGHT - PAD_Y}
              fill="#a1a1aa"
              fontSize="10"
              fontFamily="monospace"
            >
              {chart.lowHz}Hz
            </text>

            {chart.coachLine && (
              <polyline
                data-series="coach"
                fill="none"
                stroke="#818cf8"
                strokeWidth="2"
                strokeDasharray="6 4"
                points={chart.coachLine}
              />
            )}
            {chart.userLine && (
              <polyline
                data-series="user"
                fill="none"
                stroke="#34d399"
                strokeWidth="2.25"
                points={chart.userLine}
              />
            )}
          </svg>
          <div className="flex items-center justify-between font-mono text-[11px] text-zinc-400">
            <span>
              Voiced frames: you ({chart.userCount}) · coach ({chart.coachCount})
            </span>
            <span>Span: {chart.durationS}s</span>
          </div>
        </div>
      )}
    </section>
  );
}

export default ShadowingChart;
