import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Streamdown } from "../components/ask/streamdown";
import { parseInlineTokens, parseMarkdownBlocks, renderSafeKatex } from "./markdown";

describe("SEC-28 Inert Markdown + KaTeX Renderer", () => {
  it("escapes raw HTML tags (<script>, <img onerror>, <iframe>, <svg onload>) as plain text", () => {
    const payload = [
      `Hello <script>alert("xss")</script> world.`,
      `<img src="https://evil.example/x.png" onerror="alert(1)">`,
      `<iframe src="https://evil.example/frame"></iframe>`,
      `<svg onload="alert(1)"><circle r="10"/></svg>`,
      `<a href="https://evil.example">raw anchor</a>`,
    ].join("\n\n");

    const html = renderToStaticMarkup(<Streamdown content={payload} />);

    expect(html).not.toMatch(/<script\b/i);
    expect(html).not.toMatch(/<img\b/i);
    expect(html).not.toMatch(/<iframe\b/i);
    expect(html).not.toMatch(/<svg\b/i);
    expect(html).not.toMatch(/<a\b/i);
    expect(html).not.toMatch(/<[^>]+\sonerror\s*=/i);
    expect(html).not.toMatch(/<[^>]+\sonload\s*=/i);

    // Escaped plain text is preserved for visibility
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain("&lt;img");
    expect(html).toContain("&lt;iframe");
  });

  it("renders external markdown images and ALL links (javascript:, data:, //evil, https://) as inert non-clickable text", () => {
    const payload = [
      `Tracker: ![pixel](https://evil.example/beacon.gif)`,
      `JS link: [Click me](javascript:alert(1))`,
      `Data link: [Payload](data:text/html,<script>alert(1)</script>)`,
      `Proto-relative: [Sneaky](//evil.example/exfil)`,
      `Backslash-relative: [Sneaky2](/\\evil.example/exfil)`,
      `HTTPS link: [External](https://evil.example/phish)`,
      `Relative link: [Internal](/api/settings)`,
    ].join("\n\n");

    const html = renderToStaticMarkup(<Streamdown content={payload} />);

    expect(html).not.toMatch(/<img\b/i);
    expect(html).not.toMatch(/<a\b/i);
    expect(html).not.toMatch(/href=/i);
    expect(html).not.toMatch(/src=/i);
    expect(html).not.toMatch(/javascript:/i);
    expect(html).not.toContain("evil.example");
    expect(html).toContain("[Image blocked: pixel]");
    expect(html).toContain("Click me");
    expect(html).toContain("External");
  });

  it("renders KaTeX math spans with trust:false (blocking \\href{javascript:...}) while typesetting real math", () => {
    const safeHtml = renderToStaticMarkup(
      <Streamdown
        content={"Inline energy $E = mc^2$ and block:\n\n$$\\frac{a}{b} + \\alpha$$\n\nAttack: $\\href{javascript:alert(1)}{pwn}$"}
      />
    );

    expect(safeHtml).toContain('class="katex"');
    expect(safeHtml).not.toMatch(/<a\b/i);
    expect(safeHtml).not.toMatch(/href=/i);
    expect(safeHtml).toContain("color:#cc0000");

    const directKatex = renderSafeKatex("\\href{javascript:alert(1)}{click}", false);
    expect(directKatex).not.toMatch(/<a\b/i);
    expect(directKatex).not.toMatch(/href=/i);
    expect(directKatex).toContain("color:#cc0000");
  });

  it("renders [C1] citations strictly as structured citation buttons, never anchor tags", () => {
    const html = renderToStaticMarkup(
      <Streamdown content="RBI held repo rate unchanged [C1] and revised inflation outlook [C2]." />
    );

    expect(html).not.toMatch(/<a\b/i);
    expect(html).toContain('data-citation-id="C1"');
    expect(html).toContain('data-citation-id="C2"');
    expect(html).toContain("<button");
  });

  it("tokenizes tables, lists, code blocks, and mermaid flowcharts safely", () => {
    const md = [
      "## Architecture",
      "",
      "| Col A | Col B |",
      "| --- | --- |",
      "| Value [C1] | <script>x</script> |",
      "",
      "```mermaid",
      "graph TD",
      "  A[Fetch] --> B[Parse]",
      "```",
    ].join("\n");

    const blocks = parseMarkdownBlocks(md);
    expect(blocks.map((b) => b.type)).toEqual(["heading", "table", "mermaid"]);

    const html = renderToStaticMarkup(<Streamdown content={md} />);
    expect(html).toContain("<table");
    expect(html).not.toMatch(/<script\b/i);
    expect(html).toContain("&lt;script&gt;x&lt;/script&gt;");
    expect(html).toContain("Flowchart diagram");

    const tokens = parseInlineTokens("See [C1] and `code` and **bold**");
    expect(tokens.some((t) => t.type === "citation" && t.id === "C1")).toBe(true);
    expect(tokens.some((t) => t.type === "code" && t.value === "code")).toBe(true);
    expect(tokens.some((t) => t.type === "bold" && t.value === "bold")).toBe(true);
  });

  it("renders alert summaries containing HTML strictly as plain text", () => {
    const alertSummary = `Unexpected shell <img src=x onerror=alert(1)> <script>evil()</script>`;
    const html = renderToStaticMarkup(<p className="text-sm">{alertSummary}</p>);
    expect(html).not.toMatch(/<img\b/i);
    expect(html).not.toMatch(/<script\b/i);
    expect(html).toContain("&lt;img src=x onerror=alert(1)&gt;");
  });
});
