/**
 * SEC-28 Inert Markdown + KaTeX Parser & Tokenizer.
 *
 * Security invariants:
 * 1. Raw HTML (<script>, <img>, <iframe>, <svg>, <a>, etc.) is NEVER parsed as HTML;
 *    it remains plain text and is escaped by React.
 * 2. Markdown images ![alt](url) are NEVER rendered as <img> tags.
 * 3. ALL Markdown links [text](url) inside answers render as inert non-clickable text
 *    (never <a href=...>), blocking javascript:, data:, //evil.example, and https:// links.
 * 4. KaTeX runs ONLY on extracted $...$ / $$...$$ / \(...\) / \[...\] spans with
 *    `{ throwOnError: false, trust: false, strict: "ignore" }`.
 * 5. Citations [C1], [C2] are tokenized as structured citation buttons targeting only
 *    the citation cards rendered below the answer.
 */

import katex from "katex";

export type InlineToken =
  | { type: "text"; value: string }
  | { type: "citation"; id: string; number: number }
  | { type: "math"; tex: string }
  | { type: "blocked_image"; alt: string }
  | { type: "inert_link"; label: string }
  | { type: "code"; value: string }
  | { type: "bold"; value: string }
  | { type: "italic"; value: string };

export type MarkdownBlock =
  | { type: "code"; lang: string; code: string }
  | { type: "mermaid"; code: string }
  | { type: "math"; tex: string }
  | { type: "heading"; level: 1 | 2 | 3 | 4 | 5 | 6; text: string }
  | { type: "hr" }
  | { type: "blockquote"; lines: string[] }
  | { type: "list"; ordered: boolean; items: string[] }
  | { type: "table"; headers: string[]; rows: string[][] }
  | { type: "paragraph"; text: string };

/**
 * Renders LaTeX using KaTeX with SEC-28 hardened flags (`trust: false`, `strict: "ignore"`).
 * Only ever invoked on extracted math spans, never on arbitrary markdown or raw HTML.
 */
export function renderSafeKatex(tex: string, displayMode: boolean): string | null {
  const cleaned = tex.trim();
  if (!cleaned) return null;
  try {
    return katex.renderToString(cleaned, {
      displayMode,
      throwOnError: false,
      trust: false,
      strict: "ignore",
      maxExpand: 200,
    });
  } catch {
    return null;
  }
}

/**
 * Tokenizes inline markdown safely without emitting raw HTML, <img>, or <a href>.
 */
export function parseInlineTokens(text: string): InlineToken[] {
  // Ordered alternation:
  // 1. Citation marker [C1], [C2], ...
  // 2. Inline math $...$ (non-empty, non-space-padded or single char) or \(...\)
  // 3. Markdown image ![alt](url) -> inert blocked_image
  // 4. Inline code `...`
  // 5. Bold **...**
  // 6. Italic *...*
  // 7. Markdown link [label](url) -> inert_link
  const tokenRegex =
    /(\[C(\d+)\])|(\$(?!\s)(?:\\\$|[^$\n])+?(?<!\s)\$|\\\((?:[\s\S]+?)\\\))|(!\[([^\]]*)\]\(([^)\n]*)\))|(`([^`\n]+)`)|(\*\*([^*\n]+)\*\*)|(\*([^*\n]+)\*)|(\[([^\]]+)\]\(([^)\n]*)\))/g;

  const tokens: InlineToken[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({ type: "text", value: text.slice(lastIndex, match.index) });
    }

    const [
      fullMatch,
      citationFull,
      citationNum,
      mathMatch,
      imageMatch,
      imgAlt,
      ,
      codeMatch,
      codeInner,
      boldMatch,
      boldInner,
      italicMatch,
      italicInner,
      linkMatch,
      linkLabel,
    ] = match;

    if (citationFull && citationNum) {
      tokens.push({
        type: "citation",
        id: `C${citationNum}`,
        number: Number.parseInt(citationNum, 10),
      });
    } else if (mathMatch) {
      let tex = mathMatch;
      if (tex.startsWith("$") && tex.endsWith("$")) {
        tex = tex.slice(1, -1);
      } else if (tex.startsWith("\\(") && tex.endsWith("\\)")) {
        tex = tex.slice(2, -2);
      }
      tokens.push({ type: "math", tex });
    } else if (imageMatch) {
      tokens.push({
        type: "blocked_image",
        alt: (imgAlt ?? "").trim() || "external image",
      });
    } else if (codeMatch && codeInner !== undefined) {
      tokens.push({ type: "code", value: codeInner });
    } else if (boldMatch && boldInner !== undefined) {
      tokens.push({ type: "bold", value: boldInner });
    } else if (italicMatch && italicInner !== undefined) {
      tokens.push({ type: "italic", value: italicInner });
    } else if (linkMatch && linkLabel !== undefined) {
      tokens.push({ type: "inert_link", label: linkLabel });
    } else {
      tokens.push({ type: "text", value: fullMatch });
    }

    lastIndex = tokenRegex.lastIndex;
  }

  if (lastIndex < text.length) {
    tokens.push({ type: "text", value: text.slice(lastIndex) });
  }

  return tokens;
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  return /^\|?(\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?$/.test(trimmed);
}

/**
 * Parses markdown into block AST nodes. Raw HTML lines stay inside paragraph blocks
 * so React escapes them cleanly as literal text.
 */
export function parseMarkdownBlocks(markdown: string): MarkdownBlock[] {
  const raw = (markdown || "").replace(/\r\n/g, "\n");
  const lines = raw.split("\n");
  const blocks: MarkdownBlock[] = [];

  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    // 1. Fenced code block ```lang
    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim().toLowerCase();
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length) i++;
      const code = codeLines.join("\n");
      if (lang === "mermaid") {
        blocks.push({ type: "mermaid", code });
      } else if (lang === "math" || lang === "latex") {
        blocks.push({ type: "math", tex: code });
      } else {
        blocks.push({ type: "code", lang, code });
      }
      continue;
    }

    // 2. Display math block $$ ... $$ or \[ ... \]
    if (trimmed.startsWith("$$") || trimmed.startsWith("\\[")) {
      const isBracket = trimmed.startsWith("\\[");
      const opener = isBracket ? "\\[" : "$$";
      const closer = isBracket ? "\\]" : "$$";

      if (
        trimmed.length > opener.length + closer.length &&
        trimmed.endsWith(closer)
      ) {
        blocks.push({
          type: "math",
          tex: trimmed.slice(opener.length, -closer.length),
        });
        i++;
        continue;
      }

      const mathLines: string[] = [];
      if (trimmed.length > opener.length) {
        mathLines.push(trimmed.slice(opener.length));
      }
      i++;
      while (i < lines.length && !lines[i].trim().endsWith(closer)) {
        mathLines.push(lines[i]);
        i++;
      }
      if (i < lines.length) {
        const endLine = lines[i].trim();
        if (endLine.length > closer.length) {
          mathLines.push(endLine.slice(0, -closer.length));
        }
        i++;
      }
      blocks.push({ type: "math", tex: mathLines.join("\n") });
      continue;
    }

    // 3. Headings # .. ######
    const headingMatch = line.match(/^(#{1,6})\s+(.*)$/);
    if (headingMatch) {
      blocks.push({
        type: "heading",
        level: headingMatch[1].length as 1 | 2 | 3 | 4 | 5 | 6,
        text: headingMatch[2],
      });
      i++;
      continue;
    }

    // 4. Horizontal rule
    if (/^(\*{3,}|-{3,}|_{3,})$/.test(trimmed)) {
      blocks.push({ type: "hr" });
      i++;
      continue;
    }

    // 5. Blockquotes
    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      blocks.push({ type: "blockquote", lines: quoteLines });
      continue;
    }

    // 6. Tables
    if (
      trimmed.includes("|") &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const headers = splitTableRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes("|")) {
        rows.push(splitTableRow(lines[i]));
        i++;
      }
      blocks.push({ type: "table", headers, rows });
      continue;
    }

    // 7. Lists (unordered or ordered)
    const ulMatch = line.match(/^\s*[-*+]\s+(.*)$/);
    const olMatch = line.match(/^\s*\d+\.\s+(.*)$/);
    if (ulMatch || olMatch) {
      const ordered = Boolean(olMatch);
      const itemRegex = ordered ? /^\s*\d+\.\s+(.*)$/ : /^\s*[-*+]\s+(.*)$/;
      const items: string[] = [];
      while (i < lines.length) {
        const m = lines[i].match(itemRegex);
        if (!m) break;
        items.push(m[1]);
        i++;
      }
      blocks.push({ type: "list", ordered, items });
      continue;
    }

    // 8. Paragraph (accumulates until blank line or block boundary)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const cur = lines[i];
      const curTrim = cur.trim();
      if (
        !curTrim ||
        curTrim.startsWith("```") ||
        curTrim.startsWith("$$") ||
        curTrim.startsWith("\\[") ||
        /^#{1,6}\s+/.test(cur) ||
        curTrim.startsWith(">") ||
        /^(\*{3,}|-{3,}|_{3,})$/.test(curTrim) ||
        /^\s*[-*+]\s+/.test(cur) ||
        /^\s*\d+\.\s+/.test(cur)
      ) {
        break;
      }
      paraLines.push(cur);
      i++;
    }
    if (paraLines.length > 0) {
      blocks.push({ type: "paragraph", text: paraLines.join(" ") });
    }
  }

  return blocks;
}
