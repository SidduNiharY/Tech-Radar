"use client";

import React, { useMemo } from "react";
import {
  parseInlineTokens,
  parseMarkdownBlocks,
  renderSafeKatex,
  type InlineToken,
  type MarkdownBlock,
} from "../../lib/markdown";
import { InteractiveDiagram } from "../diagrams/interactive-diagram";

export interface StreamdownProps {
  content: string;
  onCitationClick?: (citationId: string) => void;
  isStreaming?: boolean;
  className?: string;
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
    <pre className="my-3 overflow-x-auto rounded-md border border-slate-700/60 bg-slate-900/90 p-3 text-center font-mono text-xs text-indigo-300">
      {tex}
    </pre>
  ) : (
    <code className="mx-0.5 rounded border border-slate-700/60 bg-slate-900/70 px-1.5 py-0.5 font-mono text-xs text-indigo-300">
      {tex}
    </code>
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
      return <InteractiveDiagram key={`b-${idx}`} code={block.code} />;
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
