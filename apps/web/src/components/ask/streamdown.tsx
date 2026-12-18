"use client";

import React, { useMemo, useState } from "react";
import {
  parseInlineTokens,
  parseMarkdownBlocks,
  renderSafeKatex,
  type InlineToken,
  type MarkdownBlock,
} from "../../lib/markdown";

export interface StreamdownProps {
  content: string;
  onCitationClick?: (citationId: string) => void;
  isStreaming?: boolean;
  className?: string;
}

interface MermaidNode {
  id: string;
  label: string;
  shape: "rect" | "round" | "decision" | "stadium";
}

interface MermaidEdge {
  from: string;
  to: string;
  label?: string;
  style: "arrow" | "line";
}

/**
 * KaTeX Math Component (SEC-28):
 * Calls `katex.renderToString(..., { throwOnError: false, trust: false, strict: "ignore" })`
 * synchronously ONLY on extracted math spans.
 */
function LatexMath({
  tex,
  displayMode = false,
}: {
  tex: string;
  displayMode?: boolean;
}): React.JSX.Element {
  const renderedHtml = useMemo(
    () => renderSafeKatex(tex, displayMode),
    [tex, displayMode]
  );

  if (renderedHtml) {
    return displayMode ? (
      <div
        className="my-3 overflow-x-auto rounded-md border border-zinc-800 bg-zinc-900/70 px-4 py-3 text-center"
        dangerouslySetInnerHTML={{ __html: renderedHtml }}
      />
    ) : (
      <span
        className="inline-block px-0.5 align-baseline"
        dangerouslySetInnerHTML={{ __html: renderedHtml }}
      />
    );
  }

  // Fallback renders raw TeX safely as escaped React text
  return displayMode ? (
    <pre className="my-3 overflow-x-auto rounded-md border border-zinc-800 bg-zinc-900/90 p-3 text-center font-mono text-xs text-indigo-300">
      {tex}
    </pre>
  ) : (
    <code className="mx-0.5 rounded border border-zinc-800 bg-zinc-900/70 px-1.5 py-0.5 font-mono text-xs text-indigo-300">
      {tex}
    </code>
  );
}

/**
 * Safe Mermaid Flowchart Renderer (SEC-28):
 * Parses nodes & edges into escaped React SVG nodes without script execution.
 */
function MermaidDiagram({ code }: { code: string }): React.JSX.Element {
  const [showRaw, setShowRaw] = useState(false);

  const parsed = useMemo(() => {
    const lines = code
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l && !l.startsWith("%%"));
    const nodes = new Map<string, MermaidNode>();
    const edges: MermaidEdge[] = [];
    let direction: "TD" | "LR" = "TD";

    const edgeRegex =
      /([A-Za-z0-9_-]+)(?:\[(.*?)\]|\((.*?)\)|\{(.*?)\}|\(\[(.*?)\]\))?\s*(-->|---|-.->|==>)(?:\|(.*?)\|)?\s*([A-Za-z0-9_-]+)(?:\[(.*?)\]|\((.*?)\)|\{(.*?)\}|\(\[(.*?)\]\))?/;

    for (const line of lines) {
      if (line.startsWith("graph") || line.startsWith("flowchart")) {
        if (line.includes("LR")) direction = "LR";
        continue;
      }
      const match = line.match(edgeRegex);
      if (match) {
        const fromId = match[1];
        const fromLabel =
          match[2] || match[3] || match[4] || match[5] || fromId;
        const fromShape = match[4]
          ? "decision"
          : match[5]
            ? "stadium"
            : match[3]
              ? "round"
              : "rect";
        if (!nodes.has(fromId)) {
          nodes.set(fromId, { id: fromId, label: fromLabel, shape: fromShape });
        }

        const toId = match[8];
        const toLabel =
          match[9] || match[10] || match[11] || match[12] || toId;
        const toShape = match[11]
          ? "decision"
          : match[12]
            ? "stadium"
            : match[10]
              ? "round"
              : "rect";
        if (!nodes.has(toId)) {
          nodes.set(toId, { id: toId, label: toLabel, shape: toShape });
        }

        edges.push({
          from: fromId,
          to: toId,
          label: match[7]?.trim(),
          style: match[6].includes(">") ? "arrow" : "line",
        });
      }
    }
    return { direction, nodes: Array.from(nodes.values()), edges };
  }, [code]);

  if (showRaw || parsed.nodes.length === 0) {
    return (
      <div className="my-4 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950 font-mono text-xs">
        <div className="flex items-center justify-between border-b border-zinc-800 bg-zinc-900 px-3 py-2">
          <span className="text-zinc-400">Mermaid Diagram</span>
          {parsed.nodes.length > 0 && (
            <button
              type="button"
              onClick={() => setShowRaw(false)}
              className="text-indigo-400 hover:text-indigo-300"
            >
              View Diagram
            </button>
          )}
        </div>
        <pre className="overflow-x-auto p-3.5 text-zinc-300">{code}</pre>
      </div>
    );
  }

  const isTD = parsed.direction === "TD";
  const nodeWidth = 156;
  const nodeHeight = 42;
  const gapX = isTD ? 36 : 72;
  const gapY = isTD ? 56 : 36;

  const positions = new Map<string, { x: number; y: number }>();
  parsed.nodes.forEach((node, index) => {
    const col = isTD ? index % 2 : Math.floor(index / 2);
    const row = isTD ? Math.floor(index / 2) : index % 2;
    positions.set(node.id, {
      x: 24 + col * (nodeWidth + gapX),
      y: 24 + row * (nodeHeight + gapY),
    });
  });

  const maxCols = isTD
    ? Math.min(2, parsed.nodes.length)
    : Math.ceil(parsed.nodes.length / 2);
  const maxRows = isTD
    ? Math.ceil(parsed.nodes.length / 2)
    : Math.min(2, parsed.nodes.length);
  const svgWidth = Math.max(320, 48 + maxCols * (nodeWidth + gapX));
  const svgHeight = Math.max(140, 48 + maxRows * (nodeHeight + gapY));

  return (
    <div className="my-4 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950">
      <div className="flex items-center justify-between border-b border-zinc-800 bg-zinc-900/80 px-3 py-2 font-mono text-xs">
        <span className="text-zinc-300">
          DIAGRAM ({parsed.direction} · {parsed.nodes.length} nodes)
        </span>
        <button
          type="button"
          onClick={() => setShowRaw(true)}
          className="text-indigo-400 hover:text-indigo-300"
        >
          Raw
        </button>
      </div>
      <div className="flex justify-center overflow-x-auto bg-[#09090b] p-3">
        <svg
          width={svgWidth}
          height={svgHeight}
          className="max-w-full"
          role="img"
          aria-label="Flowchart diagram"
        >
          {parsed.edges.map((edge, idx) => {
            const fromPos = positions.get(edge.from);
            const toPos = positions.get(edge.to);
            if (!fromPos || !toPos) return null;
            const startX = fromPos.x + nodeWidth / 2;
            const startY = fromPos.y + nodeHeight;
            const endX = toPos.x + nodeWidth / 2;
            const endY = toPos.y;
            const midY = (startY + endY) / 2;
            return (
              <g key={`edge-${idx}`}>
                <path
                  d={`M ${startX} ${startY} C ${startX} ${midY}, ${endX} ${midY}, ${endX} ${endY}`}
                  fill="none"
                  stroke="#6366f1"
                  strokeWidth="1.5"
                  strokeDasharray={edge.style === "line" ? "4,4" : undefined}
                />
                {edge.label && (
                  <text
                    x={(startX + endX) / 2}
                    y={midY}
                    textAnchor="middle"
                    fill="#c4b5fd"
                    fontSize="10"
                    fontFamily="monospace"
                  >
                    {edge.label}
                  </text>
                )}
              </g>
            );
          })}
          {parsed.nodes.map((node) => {
            const pos = positions.get(node.id);
            if (!pos) return null;
            const rx =
              node.shape === "stadium" ? 20 : node.shape === "round" ? 10 : 4;
            return (
              <g key={node.id} transform={`translate(${pos.x}, ${pos.y})`}>
                <rect
                  width={nodeWidth}
                  height={nodeHeight}
                  rx={rx}
                  fill="#18181b"
                  stroke={node.shape === "decision" ? "#10b981" : "#6366f1"}
                  strokeWidth="1.5"
                />
                <text
                  x={nodeWidth / 2}
                  y={nodeHeight / 2 + 4}
                  textAnchor="middle"
                  fill="#f4f4f5"
                  fontSize="11"
                >
                  {node.label.length > 20
                    ? `${node.label.slice(0, 18)}...`
                    : node.label}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

function renderInlineNodes(
  text: string,
  onCitationClick?: (citationId: string) => void
): React.ReactNode[] {
  const tokens: InlineToken[] = parseInlineTokens(text);

  return tokens.map((token, idx) => {
    switch (token.type) {
      case "citation":
        return (
          <button
            key={`cite-${idx}`}
            type="button"
            data-citation-id={token.id}
            onClick={() => onCitationClick?.(token.id)}
            className="mx-0.5 inline-flex items-center rounded border border-emerald-800/80 bg-emerald-950/80 px-1.5 py-0.5 align-baseline font-mono text-xs font-semibold text-emerald-400 transition-colors hover:border-emerald-500 hover:bg-emerald-900 hover:text-emerald-200"
            title={`Jump to citation [${token.id}]`}
          >
            [{token.id}]
          </button>
        );
      case "math":
        return <LatexMath key={`math-${idx}`} tex={token.tex} displayMode={false} />;
      case "blocked_image":
        return (
          <span
            key={`img-${idx}`}
            className="mx-0.5 inline-flex items-center rounded border border-zinc-700/80 bg-zinc-900 px-2 py-0.5 font-mono text-xs text-zinc-400"
            title="External images are blocked in answers (SEC-28)"
          >
            [Image blocked: {token.alt}]
          </span>
        );
      case "inert_link":
        return (
          <span
            key={`link-${idx}`}
            className="text-zinc-200 underline decoration-zinc-600 decoration-dotted underline-offset-2"
            title="Links are disabled in answers (SEC-28)"
          >
            {token.label}
          </span>
        );
      case "code":
        return (
          <code
            key={`code-${idx}`}
            className="rounded border border-zinc-800 bg-zinc-900 px-1.5 py-0.5 font-mono text-xs text-indigo-300"
          >
            {token.value}
          </code>
        );
      case "bold":
        return (
          <strong key={`bold-${idx}`} className="font-semibold text-zinc-100">
            {token.value}
          </strong>
        );
      case "italic":
        return (
          <em key={`italic-${idx}`} className="italic text-zinc-200">
            {token.value}
          </em>
        );
      case "text":
      default:
        return <React.Fragment key={`txt-${idx}`}>{token.value}</React.Fragment>;
    }
  });
}

function renderBlock(
  block: MarkdownBlock,
  idx: number,
  onCitationClick?: (citationId: string) => void
): React.JSX.Element {
  switch (block.type) {
    case "mermaid":
      return <MermaidDiagram key={`b-${idx}`} code={block.code} />;
    case "math":
      return <LatexMath key={`b-${idx}`} tex={block.tex} displayMode={true} />;
    case "code":
      return (
        <div
          key={`b-${idx}`}
          className="my-3 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950 font-mono text-xs"
        >
          {block.lang && (
            <div className="border-b border-zinc-800 bg-zinc-900 px-3 py-1.5 text-[11px] uppercase tracking-wider text-zinc-400">
              {block.lang}
            </div>
          )}
          <pre className="overflow-x-auto p-3.5 text-zinc-200">{block.code}</pre>
        </div>
      );
    case "heading": {
      const inline = renderInlineNodes(block.text, onCitationClick);
      if (block.level === 1) {
        return (
          <h1
            key={`b-${idx}`}
            className="mb-3 mt-5 border-b border-zinc-800 pb-2 text-xl font-bold text-zinc-100"
          >
            {inline}
          </h1>
        );
      }
      if (block.level === 2) {
        return (
          <h2
            key={`b-${idx}`}
            className="mb-2 mt-4 text-lg font-semibold text-zinc-100"
          >
            {inline}
          </h2>
        );
      }
      if (block.level === 3) {
        return (
          <h3
            key={`b-${idx}`}
            className="mb-1.5 mt-3 text-base font-semibold text-zinc-200"
          >
            {inline}
          </h3>
        );
      }
      return (
        <h4
          key={`b-${idx}`}
          className="mb-1 mt-3 text-sm font-semibold text-zinc-300"
        >
          {inline}
        </h4>
      );
    }
    case "hr":
      return <hr key={`b-${idx}`} className="my-4 border-zinc-800" />;
    case "blockquote":
      return (
        <blockquote
          key={`b-${idx}`}
          className="my-3 border-l-2 border-indigo-500/70 bg-zinc-900/40 py-2 pl-4 pr-3 text-sm text-zinc-300"
        >
          {block.lines.map((l, li) => (
            <p key={li} className={li > 0 ? "mt-1" : undefined}>
              {renderInlineNodes(l, onCitationClick)}
            </p>
          ))}
        </blockquote>
      );
    case "list":
      return block.ordered ? (
        <ol
          key={`b-${idx}`}
          className="my-3 list-decimal space-y-1.5 pl-6 text-sm text-zinc-200"
        >
          {block.items.map((item, ii) => (
            <li key={ii}>{renderInlineNodes(item, onCitationClick)}</li>
          ))}
        </ol>
      ) : (
        <ul
          key={`b-${idx}`}
          className="my-3 list-disc space-y-1.5 pl-6 text-sm text-zinc-200"
        >
          {block.items.map((item, ii) => (
            <li key={ii}>{renderInlineNodes(item, onCitationClick)}</li>
          ))}
        </ul>
      );
    case "table":
      return (
        <div
          key={`b-${idx}`}
          className="my-3 overflow-x-auto rounded-lg border border-zinc-800"
        >
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-zinc-900/90 text-zinc-300">
              <tr>
                {block.headers.map((h, hi) => (
                  <th
                    key={hi}
                    className="border-b border-zinc-800 px-3 py-2 font-semibold"
                  >
                    {renderInlineNodes(h, onCitationClick)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70 bg-zinc-950/60 text-zinc-300">
              {block.rows.map((row, ri) => (
                <tr key={ri}>
                  {row.map((cell, ci) => (
                    <td key={ci} className="px-3 py-2">
                      {renderInlineNodes(cell, onCitationClick)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "paragraph":
    default:
      return (
        <p key={`b-${idx}`} className="my-2.5 text-sm leading-relaxed text-zinc-200">
          {renderInlineNodes(block.text, onCitationClick)}
        </p>
      );
  }
}

/**
 * Streamdown: SEC-28 Inert Markdown + KaTeX renderer.
 * Zero raw HTML, zero external images, zero clickable links in answer bodies.
 */
export function Streamdown({
  content,
  onCitationClick,
  isStreaming = false,
  className = "",
}: StreamdownProps): React.JSX.Element {
  const blocks = useMemo(() => parseMarkdownBlocks(content), [content]);

  return (
    <div className={`break-words text-zinc-200 ${className}`}>
      {blocks.map((block, idx) => renderBlock(block, idx, onCitationClick))}
      {isStreaming && (
        <span
          aria-hidden="true"
          className="ml-1 inline-block h-4 w-2 animate-pulse rounded-sm bg-emerald-400 align-middle"
        />
      )}
    </div>
  );
}

export default Streamdown;
