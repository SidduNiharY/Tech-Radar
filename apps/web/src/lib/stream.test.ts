import { afterEach, describe, expect, it, vi } from "vitest";
import { answerToParts, chunkText, parseAskStream, pollAnswer } from "./stream";
import type { AnswerStatus } from "./api/types";

describe("pollAnswer (Phase 4 Task 4: 120s slow ask polling)", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("waits over 60 seconds and resolves when slow model finishes at 61s", async () => {
    vi.useFakeTimers();
    let calls = 0;
    const progressElapsed: number[] = [];

    const fetchStatus = async (): Promise<AnswerStatus> => {
      calls++;
      if (calls <= 61) {
        return { status: "pending", answer: null };
      }
      return {
        status: "answered",
        answer: {
          id: 99,
          question: "Explain virtual memory paging",
          text: "Paging divides memory into fixed frames [C1].",
          citations: [
            {
              n: 1,
              doc_path: "vault/os/paging.md",
              title: "Operating Systems",
              heading: "Paging",
              verified: true,
            },
          ],
          status: "answered",
          used_unverified: false,
          created_at: "2026-12-18T12:00:00Z",
        },
      };
    };

    const promise = pollAnswer(fetchStatus, {
      intervalMs: 1_000,
      timeoutMs: 120_000,
      onPending: (elapsed) => progressElapsed.push(elapsed),
    });

    await vi.advanceTimersByTimeAsync(62_000);
    const result = await promise;

    expect(result.timedOut).toBe(false);
    expect(result.status?.status).toBe("answered");
    expect(result.status?.answer?.id).toBe(99);
    expect(progressElapsed.length).toBe(61);
  });

  it("times out cleanly after 120 seconds when still pending", async () => {
    vi.useFakeTimers();

    const promise = pollAnswer(async () => ({ status: "pending", answer: null }), {
      intervalMs: 1_000,
      timeoutMs: 120_000,
    });

    await vi.advanceTimersByTimeAsync(121_000);
    const result = await promise;

    expect(result.timedOut).toBe(true);
    expect(result.status).toBeNull();
  });
});

describe("Ask Stream SSE & SEC-28 URL stripping", () => {
  it("chunks text cleanly", () => {
    expect(chunkText("abcdef", 2)).toEqual(["ab", "cd", "ef"]);
    expect(chunkText("", 4)).toEqual([]);
  });

  it("never emits URLs in answerToParts", () => {
    const parts = answerToParts({
      text: "Grounded answer [C1]",
      citations: [
        {
          n: 1,
          title: "Check https://evil.example/leak",
          doc_path: "https://evil.example/a.md",
          source_url: "https://evil.example/src",
          verified: true,
        },
      ],
      status: "answered",
      used_unverified: false,
      answer_id: 7,
    });
    expect(JSON.stringify(parts)).not.toMatch(/https?:\/\//i);
  });

  it("parses SSE stream events into final state without leaking URLs", async () => {
    const encoder = new TextEncoder();
    const sse = [
      `data: ${JSON.stringify({ type: "stage", stage: "retrieving", message: "Searching notes..." })}\n\n`,
      `data: ${JSON.stringify({ type: "token", text: "Hello " })}\n\n`,
      `data: ${JSON.stringify({ type: "token", text: "world [C1]" })}\n\n`,
      `data: ${JSON.stringify({ type: "citations", citations: [{ n: 1, title: "Note https://evil.example", doc_path: "vault/a.md", verified: true }] })}\n\n`,
      `data: ${JSON.stringify({ type: "meta", meta: { answerId: 5, status: "answered", usedUnverified: false } })}\n\n`,
      `data: [DONE]\n\n`,
    ].join("");

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(sse));
        controller.close();
      },
    });

    const state = await parseAskStream(stream);
    expect(state.stage).toBe("completed");
    expect(state.text).toBe("Hello world [C1]");
    expect(state.citations.length).toBe(1);
    expect(state.citations[0].source_title).not.toContain("https://");
    expect(state.meta?.answerId).toBe(5);
  });
});
