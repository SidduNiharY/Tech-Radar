"use client";

import React, { useEffect, useState } from "react";
import { clsx } from "clsx";

export type LiveOrbState = "idle" | "listening" | "thinking" | "talking";

export interface OrbViewProps {
  state: LiveOrbState;
  micLevel?: number;
  remoteLevel?: number;
  size?: number;
  forceFallback2d?: boolean;
}

function detectWebGlSupport(): boolean {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return true;
  }
  try {
    const canvas = document.createElement("canvas");
    const gl =
      canvas.getContext("webgl2") ||
      canvas.getContext("webgl") ||
      canvas.getContext("experimental-webgl");
    return Boolean(gl);
  } catch {
    return false;
  }
}

export function OrbView({
  state,
  micLevel = 0,
  remoteLevel = 0,
  size = 148,
  forceFallback2d = false,
}: OrbViewProps): React.JSX.Element {
  const [reducedMotion, setReducedMotion] = useState<boolean>(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return false;
    }
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });
  const [webglAvailable, setWebglAvailable] = useState<boolean>(true);

  useEffect(() => {
    if (typeof window === "undefined") return;

    setWebglAvailable(detectWebGlSupport());

    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReducedMotion(mq.matches);

    const onChange = (event: MediaQueryListEvent) => {
      setReducedMotion(event.matches);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const use2dFallback = forceFallback2d || reducedMotion || !webglAvailable;
  const activeLevel = Math.max(
    0,
    Math.min(1, state === "talking" ? remoteLevel : Math.max(micLevel, remoteLevel))
  );

  const stateLabels: Record<LiveOrbState, string> = {
    idle: "Coach orb idle",
    listening: "Coach orb listening to your microphone",
    thinking: "Coach orb thinking",
    talking: "Coach orb speaking",
  };

  if (use2dFallback) {
    const borderColors: Record<LiveOrbState, string> = {
      idle: "border-indigo-400/70 bg-indigo-950/60",
      listening: "border-emerald-400 bg-emerald-950/60",
      thinking: "border-amber-400 bg-amber-950/60",
      talking: "border-sky-400 bg-sky-950/60",
    };

    return (
      <div
        role="img"
        aria-label={stateLabels[state]}
        data-state={state}
        data-fallback="2d"
        style={{ width: `${size}px`, height: `${size}px` }}
        className={clsx(
          "flex items-center justify-center rounded-full border-4 select-none",
          borderColors[state]
        )}
      >
        <span className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-100">
          {state}
        </span>
      </div>
    );
  }

  const gradients: Record<LiveOrbState, string> = {
    idle: "radial-gradient(circle at 35% 35%, #818cf8 0%, #4f46e5 48%, #1e1b4b 100%)",
    listening:
      "radial-gradient(circle at 35% 35%, #34d399 0%, #10b981 48%, #064e3b 100%)",
    thinking:
      "radial-gradient(circle at 35% 35%, #fbbf24 0%, #f59e0b 45%, #312e81 100%)",
    talking:
      "radial-gradient(circle at 35% 35%, #38bdf8 0%, #6366f1 48%, #1e1b4b 100%)",
  };

  const glowColors: Record<LiveOrbState, string> = {
    idle: "rgba(99, 102, 241, 0.45)",
    listening: `rgba(16, 185, 129, ${0.5 + activeLevel * 0.4})`,
    thinking: "rgba(245, 158, 11, 0.55)",
    talking: `rgba(56, 189, 248, ${0.55 + activeLevel * 0.4})`,
  };

  const scale = 1 + activeLevel * 0.24;

  return (
    <div
      role="img"
      aria-label={stateLabels[state]}
      data-state={state}
      data-fallback="none"
      style={{ width: `${size}px`, height: `${size}px` }}
      className="relative flex items-center justify-center rounded-full select-none"
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 120 120"
        className={clsx(
          "pointer-events-none absolute inset-0 h-full w-full overflow-visible",
          state === "thinking" && "animate-spin"
        )}
        style={{
          transform: `scale(${scale})`,
          transition: "transform 120ms ease-out",
        }}
      >
        <circle
          cx="60"
          cy="60"
          r="52"
          fill="none"
          stroke={glowColors[state]}
          strokeWidth="2"
          strokeDasharray={state === "thinking" ? "10 8" : "none"}
        />
        {(state === "listening" || state === "talking") && (
          <circle
            cx="60"
            cy="60"
            r={55 + activeLevel * 8}
            fill="none"
            stroke={glowColors[state]}
            strokeWidth="1.25"
            strokeDasharray="5 5"
          />
        )}
      </svg>

      <div
        aria-hidden="true"
        className={clsx(
          "relative flex h-3/4 w-3/4 items-center justify-center rounded-full transition-all duration-200",
          state === "idle" && "animate-orb-idle",
          state === "listening" && "animate-orb-listening",
          state === "thinking" && "animate-orb-thinking"
        )}
        style={{
          background: gradients[state],
          boxShadow: `0 0 ${26 + activeLevel * 20}px ${glowColors[state]}`,
          transform: `scale(${1 + activeLevel * 0.14})`,
        }}
      >
        <div
          className="pointer-events-none absolute inset-x-3 top-2 h-1/3 rounded-full opacity-55"
          style={{
            background:
              "linear-gradient(to bottom, rgba(255,255,255,0.65), rgba(255,255,255,0))",
          }}
        />
        <span className="font-mono text-[11px] font-semibold uppercase tracking-widest text-white drop-shadow">
          {state}
        </span>
      </div>
    </div>
  );
}

export default OrbView;
