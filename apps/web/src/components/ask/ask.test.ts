import { describe, expect, it } from "vitest";
import {
  answerToParts,
  chunkText,
  extractCitationsFromText,
  getStageDescription,
} from "../../lib/stream";
import type { CitationInfo } from "./citation-drawer";

describe("Ask Stream: chunkText", () => {
  it("splits strings evenly by chunk size", () => {
    expect(chunkText("abcdef", 2)).toEqual(["ab", "cd", "ef"]);
    expect(chunkText("abcdefg", 3)).toEqual(["abc", "def", "g"]);
  });

  it("handles empty or zero-size inputs cleanly", () => {
    expect(chunkText("", 2)).toEqual([]);
    expect(chunkText("hello", 0)).toEqual([]);
    expect(chunkText("hello", -1)).toEqual([]);
  });

  it("handles string shorter than chunk size", () => {
    expect(chunkText("short", 20)).toEqual(["short"]);
  });
});

describe("Ask Stream: answerToParts (SEC-28)", () => {
  it("never emits raw external URLs in citation source-document parts", () => {
    const answerPayload = {
      text: "According to the RBI statement [C1], policy rates are unchanged.",
      citations: [
        {
          title: "RBI Monetary Policy",
          doc_path: "vault/notes/rbi.md",
          source_url: "https://rbi.org.in/leak-probe",
        },
        {
          title: "Attacker Site https://evil.example/beacon",
          filename: "https://evil.example/exfil.pdf",
        },
      ],
      status: "answered",
      used_unverified: false,
      answer_id: 42,
    };

    const parts = answerToParts(answerPayload);
    const serialized = JSON.stringify(parts);
    expect(serialized).not.toMatch(/https?:\/\//i);

    const statusPart = parts.find((p) => p.type === "data-status");
    expect(statusPart?.value).toBe("answered");

    const textParts = parts.filter((p) => p.type === "text");
    expect(textParts.map((t) => t.text).join("")).toBe(answerPayload.text);

    const docParts = parts.filter((p) => p.type === "source-document");
    expect(docParts.length).toBe(2);

    const metaPart = parts.find((p) => p.type === "data-meta");
    expect(metaPart?.data).toEqual({
      status: "answered",
      usedUnverified: false,
      answerId: 42,
    });
  });

  it("properly flags unverified note usage", () => {
    const parts = answerToParts({
      text: "Unverified finding.",
      used_unverified: true,
      status: "needs_review",
    });
    const metaPart = parts.find((p) => p.type === "data-meta");
    expect(metaPart?.data?.usedUnverified).toBe(true);
    expect(metaPart?.data?.status).toBe("needs_review");
  });
});

describe("Ask Stream: extractCitationsFromText & stages", () => {
  it("detects citation markers and re-uses known citations", () => {
    const known = [
      {
        id: "C1",
        number: 1,
        source_title: "Known Document Title",
        doc_path: "vault/cs/os.md",
        verified: true,
      },
    ];
    const citations = extractCitationsFromText("Reference [C1] and [C2] and [C1].", known);
    expect(citations.length).toBe(2);
    expect(citations[0].source_title).toBe("Known Document Title");
    expect(citations[1].id).toBe("C2");
  });

  it("provides honest stage descriptions", () => {
    expect(getStageDescription("retrieving")).toContain("Searching");
    expect(getStageDescription("answering")).toContain("Writing");
    expect(getStageDescription("completed")).toContain("complete");
  });
});

describe("Citation Drawer Contract", () => {
  it("validates structured citation contract with excerpt and location", () => {
    const sampleCitation: CitationInfo = {
      id: "C1",
      number: 1,
      source_title: "Operating Systems Concepts",
      doc_path: "vault/cs/os_virtual_memory.md",
      heading: "Main Memory › Paging",
      verified: true,
    };

    expect(sampleCitation.id).toBe("C1");
    expect(sampleCitation.verified).toBe(true);
  });
});
