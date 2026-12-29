"use client";

import React, { useEffect, useMemo, useState } from "react";
import { Check, Cpu, Database, FileSearch, Mic, Radio, ShieldCheck, Sparkles, Volume2 } from "lucide-react";
import type { CitationItem, StreamStage } from "@/lib/stream";

export type PipelineMode = "ask" | "jarvis-voice" | "jarvis-text";
export type PipelineStageKey =
  | "idle"
  | "input"
  | "retrieving"
  | "reranking"
  | "answering"
  | "speaking"
  | "completed"
  | "error";

interface StageSpec {
  id: string;
  label: string;
  sublabel: string;
  detail: string;
  icon: "query" | "search" | "rerank" | "llm" | "citations" | "mic" | "stt" | "router" | "tts";
}

const ASK_STAGES: StageSpec[] = [
  {
    id: "input",
    label: "Query",
    sublabel: "Sanitize & Tokenize",
    detail: "Validates your question locally and prepares hybrid search terms.",
    icon: "query",
  },
  {
    id: "retrieving",
    label: "Hybrid Search",
    sublabel: "BM25 + pgvector",
    detail: "Searches local PostgreSQL FTS + BGE-M3 embeddings across your private vault.",
    icon: "search",
  },
  {
    id: "reranking",
    label: "Rerank",
    sublabel: "Cross-Encoder",
    detail: "Scores candidate passages and trims context strictly inside the SEC-41 window.",
    icon: "rerank",
  },
  {
    id: "answering",
    label: "Local LLM",
    sublabel: "Ollama · RTX 3060",
    detail: "Drafts a grounded answer strictly on your local GPU with zero cloud calls.",
    icon: "llm",
  },
  {
    id: "completed",
    label: "Grounded",
    sublabel: "Verified Citations",
    detail: "Checks every [C#] marker against retrieved vault excerpts (SEC-28).",
    icon: "citations",
  },
];

const JARVIS_VOICE_STAGES: StageSpec[] = [
  {
    id: "input",
    label: "Local Mic",
    sublabel: "24 kbps Opus",
    detail: "Records audio inside your browser on Tailnet—never sent to cloud speech APIs.",
    icon: "mic",
  },
  {
    id: "retrieving",
    label: "Whisper STT",
    sublabel: "Faster-Whisper",
    detail: "Transcodes via sandboxed ffmpeg and transcribes locally on your RTX 3060.",
    icon: "stt",
  },
  {
    id: "reranking",
    label: "Jarvis Router",
    sublabel: "SEC-45 Isolated",
    detail: "Matches your spoken command to safe read/write skills using only your words.",
    icon: "router",
  },
  {
    id: "answering",
    label: "Local LLM",
    sublabel: "Ollama · RTX 3060",
    detail: "Computes your answer or prepares a SEC-56 confirmation ticket locally.",
    icon: "llm",
  },
  {
    id: "speaking",
    label: "Kokoro TTS",
    sublabel: "Local Voice",
    detail: "Synthesizes a natural spoken Ogg/Opus voice reply offline via Kokoro ONNX.",
    icon: "tts",
  },
];

const JARVIS_TEXT_STAGES: StageSpec[] = [
  {
    id: "input",
    label: "Command",
    sublabel: "Session Turn",
    detail: "Logs your turn in the active Jarvis session with owner identity verified.",
    icon: "query",
  },
  {
    id: "retrieving",
    label: "Jarvis Router",
    sublabel: "SEC-45 Isolated",
    detail: "Routes your intent strictly from your words without untrusted vault prompt bleed.",
    icon: "router",
  },
  {
    id: "reranking",
    label: "Vault & Skills",
    sublabel: "Local Context",
    detail: "Reads your study plan, exams, progress, or RAG vault excerpts locally.",
    icon: "search",
  },
  {
    id: "answering",
    label: "Local LLM",
    sublabel: "Ollama · RTX 3060",
    detail: "Generates a concise Jarvis response on local GPU.",
    icon: "llm",
  },
  {
    id: "completed",
    label: "Action / Reply",
    sublabel: "SEC-56 Tickets",
    detail: "Delivers your answer or opens a 10s confirmation ticket for any state write.",
    icon: "citations",
  },
];

function mapStageToIndex(stage: StreamStage | PipelineStageKey): number {
  switch (stage) {
    case "input":
      return 0;
    case "retrieving":
      return 1;
    case "reranking":
      return 2;
    case "answering":
      return 3;
    case "speaking":
      return 4;
    case "completed":
      return 5;
    case "error":
      return -2;
    case "idle":
    default:
      return -1;
  }
}

function StageIcon({
  kind,
  className,
}: {
  kind: StageSpec["icon"];
  className?: string;
}): React.JSX.Element {
  switch (kind) {
    case "search":
      return <FileSearch className={className} />;
    case "rerank":
      return <Database className={className} />;
    case "llm":
      return <Cpu className={className} />;
    case "citations":
      return <ShieldCheck className={className} />;
    case "mic":
      return <Mic className={className} />;
    case "stt":
      return <Radio className={className} />;
    case "tts":
      return <Volume2 className={className} />;
    case "router":
    case "query":
    default:
      return <Sparkles className={className} />;
  }
}

export interface LivePipelineGraphProps {
  mode: PipelineMode;
  stage: StreamStage | PipelineStageKey;
  statusMessage?: string;
  citationCount?: number;
  active?: boolean;
  compact?: boolean;
}

/**
 * Animated real-time SVG execution graph for loading, searching, reranking,
 * local LLM generation, and voice STT/TTS flows (100% local, zero external assets).
 */
export function LivePipelineGraph({
  mode,
  stage,
  statusMessage,
  citationCount = 0,
  active = false,
  compact = false,
}: LivePipelineGraphProps): React.JSX.Element {
  const stages =
    mode === "jarvis-voice"
      ? JARVIS_VOICE_STAGES
      : mode === "jarvis-text"
        ? JARVIS_TEXT_STAGES
        : ASK_STAGES;

  const activeIdx = mapStageToIndex(stage);
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);

  useEffect(() => {
    if (!active) return;
    const started = Date.now();
    setElapsedMs(0);
    const id = window.setInterval(() => {
      setElapsedMs(Date.now() - started);
    }, 100);
    return () => window.clearInterval(id);
  }, [active]);

  const width = 760;
  const height = compact ? 116 : 132;
  const nodeW = 122;
  const nodeH = 56;
  const startX = 20;
  const gap = (width - startX * 2 - nodeW * stages.length) / (stages.length - 1);
  const cy = compact ? 54 : 62;

  const nodeCoords = stages.map((_, idx) => ({
    x: startX + idx * (nodeW + gap),
    y: cy - nodeH / 2,
    cx: startX + idx * (nodeW + gap) + nodeW / 2,
    cy,
  }));

  const inspected =
    selectedIdx !== null
      ? stages[selectedIdx]
      : activeIdx >= 0 && activeIdx < stages.length
        ? stages[activeIdx]
        : null;

  return (
    <div
      className="aurora-panel relative overflow-hidden p-3.5 sm:p-4"
      role="status"
      aria-live="polite"
      aria-label="Live execution pipeline diagram"
    >
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={`h-2 w-2 rounded-full ${
              stage === "error"
                ? "bg-rose-400"
                : stage === "completed"
                  ? "bg-emerald-400"
                  : active
                    ? "animate-ping bg-cyan-400"
                    : "bg-indigo-400/70"
            }`}
          />
          <span className="text-xs font-semibold tracking-wide text-slate-100">
            {mode === "jarvis-voice"
              ? "Local Voice Pipeline"
              : mode === "jarvis-text"
                ? "Jarvis Execution Graph"
                : "Live RAG Pipeline"}
          </span>
          {statusMessage && (
            <span className="text-xs text-cyan-300/90">· {statusMessage}</span>
          )}
        </div>

        <div className="flex items-center gap-2 font-mono text-[11px]">
          {citationCount > 0 && (
            <span className="rounded-full border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-0.5 text-emerald-300">
              {citationCount} {citationCount === 1 ? "source" : "sources"}
            </span>
          )}
          {(active || elapsedMs > 0) && (
            <span className="rounded-full border border-cyan-400/25 bg-cyan-500/10 px-2.5 py-0.5 text-cyan-200">
              {(elapsedMs / 1000).toFixed(1)}s
            </span>
          )}
        </div>
      </div>

      <div className="overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-auto w-full min-w-[620px]"
          role="img"
          aria-label="Live pipeline stages diagram"
        >
          <defs>
            <linearGradient id={`pipe-grad-${mode}`} x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#22d3ee" />
              <stop offset="50%" stopColor="#818cf8" />
              <stop offset="100%" stopColor="#34d399" />
            </linearGradient>
            <filter id={`pipe-glow-${mode}`} x="-30%" y="-30%" width="160%" height="160%">
              <feGaussianBlur stdDeviation="4" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>

          {/* Connecting edges */}
          {nodeCoords.slice(0, -1).map((from, idx) => {
            const to = nodeCoords[idx + 1];
            const x1 = from.x + nodeW;
            const x2 = to.x;
            const edgeDone = activeIdx > idx + 1 || stage === "completed";
            const edgeFlowing = active && activeIdx === idx + 1;
            const pathD = `M ${x1} ${cy} L ${x2} ${cy}`;

            return (
              <g key={`edge-${idx}`}>
                <path
                  d={pathD}
                  fill="none"
                  stroke={
                    edgeDone
                      ? "#34d399"
                      : edgeFlowing
                        ? `url(#pipe-grad-${mode})`
                        : "rgba(148, 163, 184, 0.25)"
                  }
                  strokeWidth={edgeFlowing || edgeDone ? 2.5 : 1.5}
                  strokeDasharray={edgeFlowing ? "6 5" : undefined}
                  className={edgeFlowing ? "animate-pipeline-dash" : undefined}
                />
                <polygon
                  points={`${x2 - 6},${cy - 4} ${x2},${cy} ${x2 - 6},${cy + 4}`}
                  fill={edgeDone ? "#34d399" : edgeFlowing ? "#22d3ee" : "rgba(148,163,184,0.35)"}
                />
              </g>
            );
          })}

          {/* Pipeline stage nodes */}
          {stages.map((spec, idx) => {
            const c = nodeCoords[idx];
            const isDone =
              stage === "completed" || (activeIdx > idx && stage !== "error");
            const isCurrent = activeIdx === idx && stage !== "completed";
            const isSelected = selectedIdx === idx;
            const isError = stage === "error" && idx === Math.max(0, activeIdx);

            const stroke = isError
              ? "#fb7185"
              : isDone
                ? "#34d399"
                : isCurrent
                  ? "#22d3ee"
                  : isSelected
                    ? "#818cf8"
                    : "rgba(148, 163, 184, 0.24)";

            const fill = isCurrent
              ? "rgba(14, 116, 144, 0.24)"
              : isDone
                ? "rgba(6, 78, 59, 0.25)"
                : "rgba(15, 23, 42, 0.82)";

            return (
              <g
                key={spec.id}
                transform={`translate(${c.x}, ${c.y})`}
                className="cursor-pointer"
                onClick={() => setSelectedIdx(isSelected ? null : idx)}
              >
                {isCurrent && (
                  <rect
                    x={-4}
                    y={-4}
                    width={nodeW + 8}
                    height={nodeH + 8}
                    rx={16}
                    fill="none"
                    stroke="#22d3ee"
                    strokeOpacity={0.45}
                    strokeWidth={2}
                    className="animate-pulse"
                    filter={`url(#pipe-glow-${mode})`}
                  />
                )}
                <rect
                  width={nodeW}
                  height={nodeH}
                  rx={12}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isCurrent || isSelected ? 2 : 1.25}
                />
                {/* Status dot / checkmark */}
                <circle
                  cx={nodeW - 14}
                  cy={14}
                  r={4.5}
                  fill={
                    isError
                      ? "#fb7185"
                      : isDone
                        ? "#34d399"
                        : isCurrent
                          ? "#22d3ee"
                          : "rgba(148, 163, 184, 0.35)"
                  }
                />
                <text
                  x={12}
                  y={25}
                  fill="#f8fafc"
                  fontSize={11.5}
                  fontWeight={600}
                  fontFamily="ui-sans-serif, system-ui, sans-serif"
                >
                  {spec.label}
                </text>
                <text
                  x={12}
                  y={42}
                  fill={isCurrent ? "#67e8f9" : isDone ? "#6ee7b7" : "#94a3b8"}
                  fontSize={9.5}
                  fontFamily="ui-monospace, SFMono-Regular, monospace"
                >
                  {spec.sublabel}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {/* Interactive stage detail strip */}
      {inspected && (
        <div className="mt-2 flex items-center gap-2 rounded-lg border border-slate-700/50 bg-slate-950/60 px-3 py-2 text-xs text-slate-300">
          <StageIcon kind={inspected.icon} className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
          <span className="font-semibold text-slate-100">{inspected.label}:</span>
          <span className="min-w-0 truncate sm:whitespace-normal">{inspected.detail}</span>
          {stage === "completed" && (
            <span className="ml-auto inline-flex shrink-0 items-center gap-1 font-mono text-[11px] text-emerald-300">
              <Check className="h-3 w-3" />
              Done
            </span>
          )}
        </div>
      )}
    </div>
  );
}

export interface AnswerConceptMapProps {
  question: string;
  answerText: string;
  citations: CitationItem[];
  onCitationClick?: (citationId: string) => void;
}

function extractKeyPoints(text: string): string[] {
  const cleaned = text
    .replace(/```[\s\S]*?```/g, "")
    .replace(/\[C\d+\]/g, "")
    .trim();
  const lines = cleaned
    .split("\n")
    .map((l) => l.trim().replace(/^[-*•\d.)#]+\s*/, ""))
    .filter((l) => l.length >= 16);

  const points: string[] = [];
  for (const line of lines) {
    const firstSentence = line.split(/(?<=[.!?])\s+/)[0] ?? line;
    const trimmed = firstSentence.replace(/\*\*/g, "").trim();
    if (trimmed.length >= 12) {
      points.push(trimmed.length > 52 ? `${trimmed.slice(0, 49)}...` : trimmed);
    }
    if (points.length >= 4) break;
  }
  if (points.length === 0 && cleaned.length > 0) {
    points.push(cleaned.length > 52 ? `${cleaned.slice(0, 49)}...` : cleaned);
  }
  return points;
}

/**
 * Interactive Visual Answer Concept & Citation Map (SEC-28 safe pure SVG).
 * Maps Question -> Key Takeaways -> Grounded Vault Sources; clicking any source
 * opens the CitationDrawer directly to that note.
 */
export function AnswerConceptMap({
  question,
  answerText,
  citations,
  onCitationClick,
}: AnswerConceptMapProps): React.JSX.Element {
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const keyPoints = useMemo(() => extractKeyPoints(answerText), [answerText]);
  const shownCitations = citations.slice(0, 5);

  const rowCount = Math.max(1, keyPoints.length, shownCitations.length);
  const svgWidth = 760;
  const rowGap = 62;
  const svgHeight = Math.max(190, 64 + rowCount * rowGap);

  const qNode = {
    x: 18,
    y: svgHeight / 2 - 34,
    w: 185,
    h: 68,
    label: question.length > 44 ? `${question.slice(0, 41)}...` : question,
  };

  const kpNodes = keyPoints.map((kp, i) => {
    const totalH = keyPoints.length * rowGap - 14;
    const topY = (svgHeight - totalH) / 2;
    return {
      id: `kp-${i}`,
      x: 268,
      y: topY + i * rowGap,
      w: 224,
      h: 48,
      label: kp,
    };
  });

  const citeNodes = shownCitations.map((c, i) => {
    const totalH = shownCitations.length * rowGap - 14;
    const topY = (svgHeight - totalH) / 2;
    const label =
      c.source_title.length > 26 ? `${c.source_title.slice(0, 23)}...` : c.source_title;
    return {
      id: c.id,
      x: 556,
      y: topY + i * rowGap,
      w: 186,
      h: 48,
      label,
      verified: c.verified,
    };
  });

  return (
    <div className="overflow-hidden rounded-xl border border-indigo-400/20 bg-slate-950/75">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 bg-slate-900/60 px-3.5 py-2 text-xs">
        <span className="font-semibold text-cyan-300">
          Answer Concept &amp; Evidence Map
        </span>
        <span className="font-mono text-[11px] text-slate-400">
          {keyPoints.length} insights · {shownCitations.length} grounded sources
          {shownCitations.length > 0 ? " (click a source node to inspect)" : ""}
        </span>
      </div>

      <div className="overflow-x-auto p-3">
        <svg
          viewBox={`0 0 ${svgWidth} ${svgHeight}`}
          className="h-auto w-full min-w-[620px]"
          role="img"
          aria-label="Visual concept map linking your question to answer points and vault citations"
        >
          {/* Question -> Key Points edges */}
          {kpNodes.map((kp) => {
            const x1 = qNode.x + qNode.w;
            const y1 = qNode.y + qNode.h / 2;
            const x2 = kp.x;
            const y2 = kp.y + kp.h / 2;
            const mx = (x1 + x2) / 2;
            const active = hoveredId === null || hoveredId === kp.id || hoveredId === "q";
            return (
              <path
                key={`q-${kp.id}`}
                d={`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`}
                fill="none"
                stroke="#22d3ee"
                strokeOpacity={active ? 0.65 : 0.16}
                strokeWidth={active ? 2 : 1.25}
              />
            );
          })}

          {/* Key Points -> Citations edges */}
          {kpNodes.map((kp, ki) =>
            citeNodes.map((cn, ci) => {
              // Connect each point to its matching citation or first citation to keep map crisp
              const shouldConnect =
                citeNodes.length === 1 ||
                ci === ki % citeNodes.length ||
                (kpNodes.length === 1 && ci < citeNodes.length);
              if (!shouldConnect) return null;
              const x1 = kp.x + kp.w;
              const y1 = kp.y + kp.h / 2;
              const x2 = cn.x;
              const y2 = cn.y + cn.h / 2;
              const mx = (x1 + x2) / 2;
              const active =
                hoveredId === null || hoveredId === kp.id || hoveredId === cn.id;
              return (
                <path
                  key={`${kp.id}-${cn.id}`}
                  d={`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`}
                  fill="none"
                  stroke="#818cf8"
                  strokeOpacity={active ? 0.6 : 0.14}
                  strokeWidth={active ? 1.8 : 1.1}
                  strokeDasharray="4 3"
                />
              );
            })
          )}

          {/* Question Node */}
          <g
            transform={`translate(${qNode.x}, ${qNode.y})`}
            onMouseEnter={() => setHoveredId("q")}
            onMouseLeave={() => setHoveredId(null)}
          >
            <rect
              width={qNode.w}
              height={qNode.h}
              rx={14}
              fill="rgba(8, 145, 178, 0.22)"
              stroke="#22d3ee"
              strokeWidth={1.75}
            />
            <text
              x={12}
              y={22}
              fill="#67e8f9"
              fontSize={9.5}
              fontWeight={700}
              fontFamily="ui-monospace, monospace"
            >
              QUESTION
            </text>
            <text
              x={12}
              y={42}
              fill="#f8fafc"
              fontSize={11}
              fontWeight={600}
              fontFamily="ui-sans-serif, system-ui, sans-serif"
            >
              {qNode.label.slice(0, 26)}
            </text>
            {qNode.label.length > 26 && (
              <text
                x={12}
                y={56}
                fill="#cbd5e1"
                fontSize={10.5}
                fontFamily="ui-sans-serif, system-ui, sans-serif"
              >
                {qNode.label.slice(26)}
              </text>
            )}
          </g>

          {/* Key Insight Nodes */}
          {kpNodes.map((kp, i) => {
            const dimmed = hoveredId !== null && hoveredId !== kp.id && hoveredId !== "q";
            return (
              <g
                key={kp.id}
                transform={`translate(${kp.x}, ${kp.y})`}
                opacity={dimmed ? 0.45 : 1}
                onMouseEnter={() => setHoveredId(kp.id)}
                onMouseLeave={() => setHoveredId(null)}
              >
                <rect
                  width={kp.w}
                  height={kp.h}
                  rx={12}
                  fill="rgba(49, 46, 129, 0.35)"
                  stroke="#818cf8"
                  strokeWidth={1.4}
                />
                <text
                  x={12}
                  y={18}
                  fill="#a5b4fc"
                  fontSize={9}
                  fontWeight={700}
                  fontFamily="ui-monospace, monospace"
                >
                  KEY POINT {i + 1}
                </text>
                <text
                  x={12}
                  y={35}
                  fill="#f1f5f9"
                  fontSize={10.5}
                  fontFamily="ui-sans-serif, system-ui, sans-serif"
                >
                  {kp.label.length > 34 ? `${kp.label.slice(0, 31)}...` : kp.label}
                </text>
              </g>
            );
          })}

          {/* Grounded Citation Nodes */}
          {citeNodes.length === 0 ? (
            <g transform={`translate(556, ${svgHeight / 2 - 24})`}>
              <rect
                width={186}
                height={48}
                rx={12}
                fill="rgba(30, 41, 59, 0.55)"
                stroke="rgba(148, 163, 184, 0.3)"
                strokeDasharray="4 4"
              />
              <text
                x={93}
                y={28}
                textAnchor="middle"
                fill="#94a3b8"
                fontSize={10.5}
                fontFamily="ui-monospace, monospace"
              >
                No vault citations
              </text>
            </g>
          ) : (
            citeNodes.map((cn) => {
              const dimmed = hoveredId !== null && hoveredId !== cn.id;
              return (
                <g
                  key={cn.id}
                  transform={`translate(${cn.x}, ${cn.y})`}
                  opacity={dimmed ? 0.5 : 1}
                  className="cursor-pointer"
                  onMouseEnter={() => setHoveredId(cn.id)}
                  onMouseLeave={() => setHoveredId(null)}
                  onClick={() => onCitationClick?.(cn.id)}
                >
                  <rect
                    width={cn.w}
                    height={cn.h}
                    rx={12}
                    fill="rgba(6, 78, 59, 0.35)"
                    stroke={cn.verified === false ? "#fbbf24" : "#34d399"}
                    strokeWidth={1.5}
                  />
                  <text
                    x={12}
                    y={18}
                    fill={cn.verified === false ? "#fcd34d" : "#6ee7b7"}
                    fontSize={9.5}
                    fontWeight={700}
                    fontFamily="ui-monospace, monospace"
                  >
                    [{cn.id}] {cn.verified === false ? "UNVERIFIED" : "VERIFIED"}
                  </text>
                  <text
                    x={12}
                    y={35}
                    fill="#f8fafc"
                    fontSize={10.5}
                    fontFamily="ui-sans-serif, system-ui, sans-serif"
                  >
                    {cn.label}
                  </text>
                </g>
              );
            })
          )}
        </svg>
      </div>
    </div>
  );
}
