"use client";

import React, { useMemo, useState } from "react";
import { Check, Code2, Copy, Eye, Maximize2, ZoomIn, ZoomOut } from "lucide-react";

export interface DiagramNode {
  id: string;
  label: string;
  shape: "rect" | "round" | "decision" | "stadium" | "database" | "circle";
}

export interface DiagramEdge {
  from: string;
  to: string;
  label?: string;
  style: "arrow" | "dashed" | "thick" | "line";
}

interface SequenceMessage {
  from: string;
  to: string;
  label: string;
  dashed: boolean;
}

export interface ParsedDiagram {
  kind: "flowchart" | "sequence";
  direction: "TD" | "LR";
  nodes: DiagramNode[];
  edges: DiagramEdge[];
  participants: string[];
  messages: SequenceMessage[];
}

function cleanLabel(raw: string): string {
  const s = raw.trim();
  if ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'"))) {
    return s.slice(1, -1).trim();
  }
  return s;
}

function parseNodeToken(
  token: string
): { id: string; label?: string; shape?: DiagramNode["shape"] } | null {
  const m = token
    .trim()
    .match(
      /^([A-Za-z0-9_-]+)(?:\(\[(.*?)\]\)|\[\((.*?)\)\]|\(\((.*?)\)\)|\[(.*?)\]|\((.*?)\)|\{(.*?)\})?$/
    );
  if (!m) return null;
  const id = m[1];
  if (m[2] !== undefined) return { id, label: cleanLabel(m[2]), shape: "stadium" };
  if (m[3] !== undefined) return { id, label: cleanLabel(m[3]), shape: "database" };
  if (m[4] !== undefined) return { id, label: cleanLabel(m[4]), shape: "circle" };
  if (m[5] !== undefined) return { id, label: cleanLabel(m[5]), shape: "rect" };
  if (m[6] !== undefined) return { id, label: cleanLabel(m[6]), shape: "round" };
  if (m[7] !== undefined) return { id, label: cleanLabel(m[7]), shape: "decision" };
  return { id };
}

/**
 * Pure TypeScript Mermaid Flowchart & Sequence Diagram parser (SEC-28 safe).
 * Produces a structured AST rendered exclusively with escaped React SVG elements.
 */
export function parseMermaidDiagram(code: string): ParsedDiagram {
  const lines = code
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith("%%"));

  if (lines[0]?.toLowerCase().startsWith("sequencediagram")) {
    const participants: string[] = [];
    const aliases = new Map<string, string>();
    const messages: SequenceMessage[] = [];
    const addP = (raw: string): string => {
      const cleaned = cleanLabel(raw);
      const resolved = aliases.get(cleaned) ?? cleaned;
      if (resolved && !participants.includes(resolved)) participants.push(resolved);
      return resolved;
    };

    for (const line of lines.slice(1)) {
      const partMatch = line.match(/^(?:participant|actor)\s+([A-Za-z0-9_-]+)(?:\s+as\s+(.+))?$/i);
      if (partMatch) {
        const id = cleanLabel(partMatch[1]);
        const display = partMatch[2] ? cleanLabel(partMatch[2]) : id;
        aliases.set(id, display);
        addP(display);
        continue;
      }
      const msgMatch = line.match(
        /^([A-Za-z0-9_ -]+?)\s*(-->>|->>|-->|->)\s*([A-Za-z0-9_ -]+?)\s*:\s*(.+)$/
      );
      if (msgMatch) {
        const from = addP(msgMatch[1]);
        const to = addP(msgMatch[3]);
        messages.push({
          from,
          to,
          label: cleanLabel(msgMatch[4]),
          dashed: msgMatch[2].startsWith("--"),
        });
      }
    }
    return {
      kind: "sequence",
      direction: "LR",
      nodes: [],
      edges: [],
      participants,
      messages,
    };
  }

  let direction: "TD" | "LR" = "TD";
  const nodes = new Map<string, DiagramNode>();
  const edges: DiagramEdge[] = [];

  const upsertNode = (tok: { id: string; label?: string; shape?: DiagramNode["shape"] }) => {
    const prev = nodes.get(tok.id);
    if (!prev) {
      nodes.set(tok.id, {
        id: tok.id,
        label: tok.label || tok.id,
        shape: tok.shape || "rect",
      });
    } else if (tok.label && prev.label === prev.id) {
      nodes.set(tok.id, {
        id: tok.id,
        label: tok.label,
        shape: tok.shape || prev.shape,
      });
    }
  };

  const edgePattern =
    /^(.+?)\s*(-->|-.->|==>|---|--)\s*(?:\|([^|]+)\|)?\s*(.+)$/;

  for (const rawLine of lines) {
    const line = rawLine.replace(/;$/, "").trim();
    if (/^(?:graph|flowchart)\s+/i.test(line)) {
      if (/\b(?:LR|RL)\b/i.test(line)) direction = "LR";
      continue;
    }
    if (/^(?:subgraph|end|classDef|class|style|linkStyle)\b/i.test(line)) {
      continue;
    }

    const match = line.match(edgePattern);
    if (match) {
      const left = parseNodeToken(match[1]);
      const right = parseNodeToken(match[4]);
      if (left && right) {
        upsertNode(left);
        upsertNode(right);
        const op = match[2];
        edges.push({
          from: left.id,
          to: right.id,
          label: match[3] ? cleanLabel(match[3]) : undefined,
          style:
            op === "-.->"
              ? "dashed"
              : op === "==>"
                ? "thick"
                : op === "-->"
                  ? "arrow"
                  : "line",
        });
        continue;
      }
    }

    const solo = parseNodeToken(line);
    if (solo && solo.label) {
      upsertNode(solo);
    }
  }

  return {
    kind: "flowchart",
    direction,
    nodes: Array.from(nodes.values()),
    edges,
    participants: [],
    messages: [],
  };
}

function computeLayeredLayout(
  nodes: DiagramNode[],
  edges: DiagramEdge[],
  direction: "TD" | "LR"
): {
  positions: Map<string, { x: number; y: number }>;
  width: number;
  height: number;
  nodeW: number;
  nodeH: number;
} {
  const inDegree = new Map<string, number>();
  const adj = new Map<string, string[]>();
  for (const n of nodes) {
    inDegree.set(n.id, 0);
    adj.set(n.id, []);
  }
  for (const e of edges) {
    if (adj.has(e.from) && inDegree.has(e.to)) {
      adj.get(e.from)!.push(e.to);
      inDegree.set(e.to, (inDegree.get(e.to) ?? 0) + 1);
    }
  }

  // BFS topological depth assignment (handles cycles cleanly via visited guard)
  const depth = new Map<string, number>();
  const queue: string[] = [];
  for (const n of nodes) {
    if ((inDegree.get(n.id) ?? 0) === 0) {
      depth.set(n.id, 0);
      queue.push(n.id);
    }
  }
  if (queue.length === 0 && nodes.length > 0) {
    depth.set(nodes[0].id, 0);
    queue.push(nodes[0].id);
  }

  let cursor = 0;
  while (cursor < queue.length) {
    const cur = queue[cursor++];
    const curD = depth.get(cur) ?? 0;
    for (const nxt of adj.get(cur) ?? []) {
      const prevD = depth.get(nxt);
      if (prevD === undefined || (prevD < curD + 1 && curD + 1 <= nodes.length)) {
        depth.set(nxt, curD + 1);
        queue.push(nxt);
      }
    }
  }
  for (const n of nodes) {
    if (!depth.has(n.id)) depth.set(n.id, 0);
  }

  const layers = new Map<number, DiagramNode[]>();
  for (const n of nodes) {
    const d = depth.get(n.id) ?? 0;
    const list = layers.get(d) ?? [];
    list.push(n);
    layers.set(d, list);
  }

  const sortedRanks = Array.from(layers.keys()).sort((a, b) => a - b);
  const maxPerLayer = Math.max(1, ...Array.from(layers.values()).map((l) => l.length));

  const nodeW = 172;
  const nodeH = 50;
  const gapX = direction === "TD" ? 36 : 74;
  const gapY = direction === "TD" ? 66 : 34;
  const pad = 28;

  const positions = new Map<string, { x: number; y: number }>();

  if (direction === "TD") {
    const totalW = Math.max(380, pad * 2 + maxPerLayer * nodeW + (maxPerLayer - 1) * gapX);
    sortedRanks.forEach((rank, rIdx) => {
      const row = layers.get(rank) ?? [];
      const rowW = row.length * nodeW + (row.length - 1) * gapX;
      const startX = (totalW - rowW) / 2;
      const y = pad + rIdx * (nodeH + gapY);
      row.forEach((n, i) => {
        positions.set(n.id, { x: startX + i * (nodeW + gapX), y });
      });
    });
    const totalH = Math.max(180, pad * 2 + sortedRanks.length * nodeH + (sortedRanks.length - 1) * gapY);
    return { positions, width: totalW, height: totalH, nodeW, nodeH };
  }

  const totalH = Math.max(190, pad * 2 + maxPerLayer * nodeH + (maxPerLayer - 1) * gapY);
  sortedRanks.forEach((rank, rIdx) => {
    const col = layers.get(rank) ?? [];
    const colH = col.length * nodeH + (col.length - 1) * gapY;
    const startY = (totalH - colH) / 2;
    const x = pad + rIdx * (nodeW + gapX);
    col.forEach((n, i) => {
      positions.set(n.id, { x, y: startY + i * (nodeH + gapY) });
    });
  });
  const totalW = Math.max(420, pad * 2 + sortedRanks.length * nodeW + (sortedRanks.length - 1) * gapX);
  return { positions, width: totalW, height: totalH, nodeW, nodeH };
}

function nodePalette(shape: DiagramNode["shape"]): { fill: string; stroke: string; badge: string } {
  switch (shape) {
    case "stadium":
      return { fill: "rgba(8, 145, 178, 0.24)", stroke: "#22d3ee", badge: "#67e8f9" };
    case "decision":
      return { fill: "rgba(180, 83, 9, 0.25)", stroke: "#fbbf24", badge: "#fde68a" };
    case "database":
      return { fill: "rgba(6, 95, 70, 0.28)", stroke: "#34d399", badge: "#6ee7b7" };
    case "round":
    case "circle":
      return { fill: "rgba(91, 33, 182, 0.26)", stroke: "#a78bfa", badge: "#ddd6fe" };
    case "rect":
    default:
      return { fill: "rgba(30, 41, 59, 0.85)", stroke: "#818cf8", badge: "#c7d2fe" };
  }
}

export function InteractiveDiagram({ code }: { code: string }): React.JSX.Element {
  const [showRaw, setShowRaw] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [activeNodeId, setActiveNodeId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const parsed = useMemo(() => parseMermaidDiagram(code), [code]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard?.writeText(code);
    } catch {
      // Clipboard unavailable
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  const hasVisual =
    (parsed.kind === "flowchart" && parsed.nodes.length > 0) ||
    (parsed.kind === "sequence" && parsed.participants.length > 0);

  if (showRaw || !hasVisual) {
    return (
      <div className="my-4 overflow-hidden rounded-xl border border-slate-700/60 bg-slate-950/90 font-mono text-xs">
        <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/80 px-3.5 py-2">
          <span className="text-cyan-300">Mermaid Diagram Source</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void handleCopy()}
              className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-slate-300 hover:bg-slate-800"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? "Copied" : "Copy"}
            </button>
            {hasVisual && (
              <button
                type="button"
                onClick={() => setShowRaw(false)}
                className="inline-flex items-center gap-1 rounded bg-cyan-500/15 px-2 py-0.5 text-cyan-300 hover:bg-cyan-500/25"
              >
                <Eye className="h-3.5 w-3.5" />
                Visual
              </button>
            )}
          </div>
        </div>
        <pre className="overflow-x-auto p-4 text-slate-200">{code}</pre>
      </div>
    );
  }

  if (parsed.kind === "sequence") {
    const colW = 160;
    const svgW = Math.max(420, 48 + parsed.participants.length * colW);
    const rowH = 44;
    const svgH = Math.max(180, 96 + parsed.messages.length * rowH);
    const pX = new Map<string, number>();
    parsed.participants.forEach((p, i) => pX.set(p, 24 + i * colW + colW / 2));

    return (
      <div className="my-4 overflow-hidden rounded-xl border border-indigo-400/25 bg-slate-950/85 shadow-lg">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 bg-slate-900/75 px-3.5 py-2 text-xs">
          <span className="font-semibold text-cyan-300">
            Sequence Diagram ({parsed.participants.length} actors · {parsed.messages.length} steps)
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setShowRaw(true)}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700/70 px-2 py-1 font-mono text-[11px] text-slate-300 hover:border-cyan-400/50 hover:text-cyan-200"
            >
              <Code2 className="h-3 w-3" />
              Source
            </button>
          </div>
        </div>
        <div className="overflow-x-auto p-4">
          <svg
            viewBox={`0 0 ${svgW} ${svgH}`}
            className="mx-auto h-auto max-w-full"
            role="img"
            aria-label="Interactive sequence diagram"
          >
            <defs>
              <marker id="seq-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#22d3ee" />
              </marker>
            </defs>
            {parsed.participants.map((p) => {
              const cx = pX.get(p) ?? 0;
              return (
                <g key={p}>
                  <line
                    x1={cx}
                    y1={46}
                    x2={cx}
                    y2={svgH - 18}
                    stroke="rgba(148, 163, 184, 0.25)"
                    strokeDasharray="4 4"
                  />
                  <rect
                    x={cx - 62}
                    y={10}
                    width={124}
                    height={36}
                    rx={10}
                    fill="rgba(30, 41, 59, 0.9)"
                    stroke="#818cf8"
                    strokeWidth={1.5}
                  />
                  <text
                    x={cx}
                    y={32}
                    textAnchor="middle"
                    fill="#f8fafc"
                    fontSize={11.5}
                    fontWeight={600}
                  >
                    {p.length > 16 ? `${p.slice(0, 14)}...` : p}
                  </text>
                </g>
              );
            })}
            {parsed.messages.map((m, idx) => {
              const x1 = pX.get(m.from) ?? 0;
              const x2 = pX.get(m.to) ?? 0;
              const y = 78 + idx * rowH;
              const mid = (x1 + x2) / 2;
              return (
                <g key={idx}>
                  <line
                    x1={x1}
                    y1={y}
                    x2={x2}
                    y2={y}
                    stroke={m.dashed ? "#a78bfa" : "#22d3ee"}
                    strokeWidth={1.8}
                    strokeDasharray={m.dashed ? "5 4" : undefined}
                    markerEnd="url(#seq-arrow)"
                  />
                  <text
                    x={mid}
                    y={y - 7}
                    textAnchor="middle"
                    fill="#e2e8f0"
                    fontSize={10.5}
                    fontFamily="ui-sans-serif, system-ui, sans-serif"
                  >
                    {m.label.length > 34 ? `${m.label.slice(0, 31)}...` : m.label}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      </div>
    );
  }

  const layout = computeLayeredLayout(parsed.nodes, parsed.edges, parsed.direction);
  const connectedIds = useMemo(() => {
    if (!activeNodeId) return null;
    const set = new Set<string>([activeNodeId]);
    for (const e of parsed.edges) {
      if (e.from === activeNodeId || e.to === activeNodeId) {
        set.add(e.from);
        set.add(e.to);
      }
    }
    return set;
  }, [activeNodeId, parsed.edges]);

  const activeNode = parsed.nodes.find((n) => n.id === activeNodeId) ?? null;

  return (
    <div className="my-4 overflow-hidden rounded-xl border border-indigo-400/25 bg-slate-950/85 shadow-lg">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 bg-slate-900/75 px-3.5 py-2 text-xs">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-cyan-400" />
          <span className="font-semibold text-slate-100">
            Interactive Diagram
          </span>
          <span className="font-mono text-[11px] text-slate-400">
            {parsed.direction} · {parsed.nodes.length} nodes · {parsed.edges.length} edges
          </span>
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            aria-label="Zoom out diagram"
            onClick={() => setZoom((z) => Math.max(0.7, Number((z - 0.15).toFixed(2))))}
            className="rounded-md p-1 text-slate-300 hover:bg-slate-800 hover:text-cyan-200"
          >
            <ZoomOut className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            aria-label="Reset diagram zoom"
            onClick={() => setZoom(1)}
            className="rounded-md px-1.5 py-0.5 font-mono text-[11px] text-slate-300 hover:bg-slate-800"
          >
            {Math.round(zoom * 100)}%
          </button>
          <button
            type="button"
            aria-label="Zoom in diagram"
            onClick={() => setZoom((z) => Math.min(1.6, Number((z + 0.15).toFixed(2))))}
            className="rounded-md p-1 text-slate-300 hover:bg-slate-800 hover:text-cyan-200"
          >
            <ZoomIn className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            aria-label="Reset selection"
            onClick={() => {
              setZoom(1);
              setActiveNodeId(null);
            }}
            className="rounded-md p-1 text-slate-300 hover:bg-slate-800 hover:text-cyan-200"
          >
            <Maximize2 className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setShowRaw(true)}
            className="ml-1 inline-flex items-center gap-1 rounded-md border border-slate-700/70 px-2 py-1 font-mono text-[11px] text-slate-300 hover:border-cyan-400/50 hover:text-cyan-200"
          >
            <Code2 className="h-3 w-3" />
            Source
          </button>
        </div>
      </div>

      {/* Canvas */}
      <div className="flex justify-center overflow-x-auto bg-[radial-gradient(circle_at_50%_0%,rgba(56,189,248,0.08),transparent_70%)] p-4">
        <svg
          width={Math.round(layout.width * zoom)}
          height={Math.round(layout.height * zoom)}
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          className="max-w-full transition-all duration-150"
          role="img"
          aria-label="Flowchart diagram"
        >
          <defs>
            <marker
              id="tr-arrow-cyan"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6.5"
              markerHeight="6.5"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#22d3ee" />
            </marker>
            <marker
              id="tr-arrow-indigo"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6.5"
              markerHeight="6.5"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#818cf8" />
            </marker>
          </defs>

          {/* Edges */}
          {parsed.edges.map((edge, idx) => {
            const fromPos = layout.positions.get(edge.from);
            const toPos = layout.positions.get(edge.to);
            if (!fromPos || !toPos) return null;

            const isTD = parsed.direction === "TD";
            const x1 = isTD ? fromPos.x + layout.nodeW / 2 : fromPos.x + layout.nodeW;
            const y1 = isTD ? fromPos.y + layout.nodeH : fromPos.y + layout.nodeH / 2;
            const x2 = isTD ? toPos.x + layout.nodeW / 2 : toPos.x;
            const y2 = isTD ? toPos.y : toPos.y + layout.nodeH / 2;

            const d = isTD
              ? `M ${x1} ${y1} C ${x1} ${(y1 + y2) / 2}, ${x2} ${(y1 + y2) / 2}, ${x2} ${y2}`
              : `M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}`;

            const highlighted =
              !activeNodeId || edge.from === activeNodeId || edge.to === activeNodeId;
            const midX = (x1 + x2) / 2;
            const midY = (y1 + y2) / 2;

            return (
              <g key={`edge-${idx}`} opacity={highlighted ? 1 : 0.2}>
                <path
                  d={d}
                  fill="none"
                  stroke={edge.style === "dashed" ? "#818cf8" : "#22d3ee"}
                  strokeWidth={edge.style === "thick" ? 2.8 : highlighted && activeNodeId ? 2.4 : 1.75}
                  strokeDasharray={edge.style === "dashed" || edge.style === "line" ? "5 4" : undefined}
                  markerEnd={
                    edge.style === "line"
                      ? undefined
                      : edge.style === "dashed"
                        ? "url(#tr-arrow-indigo)"
                        : "url(#tr-arrow-cyan)"
                  }
                />
                {edge.label && (
                  <g transform={`translate(${midX}, ${midY})`}>
                    <rect
                      x={-Math.min(70, edge.label.length * 3.5 + 10)}
                      y={-10}
                      width={Math.min(140, edge.label.length * 7 + 20)}
                      height={18}
                      rx={9}
                      fill="#0f172a"
                      stroke="rgba(129, 140, 248, 0.4)"
                    />
                    <text
                      x={0}
                      y={3}
                      textAnchor="middle"
                      fill="#c7d2fe"
                      fontSize={9.5}
                      fontFamily="ui-monospace, monospace"
                    >
                      {edge.label.length > 20 ? `${edge.label.slice(0, 18)}...` : edge.label}
                    </text>
                  </g>
                )}
              </g>
            );
          })}

          {/* Nodes */}
          {parsed.nodes.map((node) => {
            const pos = layout.positions.get(node.id);
            if (!pos) return null;
            const pal = nodePalette(node.shape);
            const highlighted = !connectedIds || connectedIds.has(node.id);
            const isSelected = activeNodeId === node.id;
            const rx =
              node.shape === "stadium" || node.shape === "circle"
                ? 25
                : node.shape === "round"
                  ? 14
                  : node.shape === "decision"
                    ? 6
                    : 10;

            return (
              <g
                key={node.id}
                transform={`translate(${pos.x}, ${pos.y})`}
                opacity={highlighted ? 1 : 0.25}
                className="cursor-pointer transition-opacity duration-150"
                onMouseEnter={() => setActiveNodeId(node.id)}
                onMouseLeave={() => setActiveNodeId(null)}
                onClick={() => setActiveNodeId(isSelected ? null : node.id)}
              >
                <rect
                  width={layout.nodeW}
                  height={layout.nodeH}
                  rx={rx}
                  fill={pal.fill}
                  stroke={isSelected ? "#f8fafc" : pal.stroke}
                  strokeWidth={isSelected ? 2.2 : 1.5}
                />
                <text
                  x={layout.nodeW / 2}
                  y={layout.nodeH / 2 + 4}
                  textAnchor="middle"
                  fill="#f8fafc"
                  fontSize={11.5}
                  fontWeight={600}
                  fontFamily="ui-sans-serif, system-ui, sans-serif"
                >
                  {node.label.length > 22 ? `${node.label.slice(0, 20)}...` : node.label}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {/* Interactive Node Inspector */}
      {activeNode && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 bg-slate-900/70 px-3.5 py-2 text-xs text-slate-300">
          <span>
            <strong className="text-cyan-300">{activeNode.label}</strong>{" "}
            <span className="font-mono text-[11px] text-slate-400">({activeNode.shape})</span>
          </span>
          <span className="font-mono text-[11px] text-slate-400">
            {parsed.edges.filter((e) => e.from === activeNode.id).length} outgoing ·{" "}
            {parsed.edges.filter((e) => e.to === activeNode.id).length} incoming
          </span>
        </div>
      )}
    </div>
  );
}
