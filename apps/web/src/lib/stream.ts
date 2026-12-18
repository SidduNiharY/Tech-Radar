/**
 * Ask polling (up to 120 s) and SSE stream parser for `/api/ask`.
 * Spec: Phase 4 Task 4, SEC-28.
 */

import type { AnswerStatus } from "./api/types";

export type StreamStage =
  | "idle"
  | "retrieving"
  | "reranking"
  | "answering"
  | "completed"
  | "error";

export interface CitationItem {
  id: string; // "C1", "C2"
  number: number; // 1, 2
  source_id?: string;
  source_title: string;
  doc_path?: string;
  heading?: string;
  page_number?: number;
  timestamp_s?: number;
  excerpt?: string;
  verified?: boolean;
  score?: number;
  doc_kind?: string;
}

export interface StreamMeta {
  answerId?: number;
  status?: string;
  usedUnverified?: boolean;
  latencyMs?: number;
  model?: string;
  candidateCount?: number;
}

export interface StreamState {
  stage: StreamStage;
  text: string;
  citations: CitationItem[];
  statusMessage?: string;
  error?: string;
  meta?: StreamMeta;
}

export interface UIPart {
  type: "data-status" | "text" | "source-document" | "data-meta";
  value?: unknown;
  text?: string;
  title?: string;
  filename?: string;
  data?: Record<string, unknown>;
}

export interface AnswerPayload {
  text: string;
  citations?: Array<{
    n?: number;
    title?: string;
    source_title?: string;
    doc_path?: string;
    filename?: string;
    heading?: string;
    source_id?: string;
    source_url?: string;
    page_number?: number;
    timestamp_s?: number;
    excerpt?: string;
    verified?: boolean | null;
    score?: number;
  }>;
  status?: string;
  used_unverified?: boolean;
  usedUnverified?: boolean;
  answer_id?: number;
  answerId?: number;
}

export const ASK_POLL_INTERVAL_MS = 1_000;
export const ASK_POLL_TIMEOUT_MS = 120_000;

export interface PollAnswerOptions {
  intervalMs?: number;
  timeoutMs?: number;
  signal?: AbortSignal;
  onPending?: (elapsedMs: number) => void;
}

export type PollAnswerResult =
  | { timedOut: false; status: AnswerStatus }
  | { timedOut: true; status: null };

/**
 * Polls `/v1/answers/{id}` until it transitions out of `"pending"` or hits `timeoutMs` (default 120 s).
 * Guarantees slow model answers (e.g., 60 s) do not time out prematurely.
 */
export async function pollAnswer(
  fetchStatus: () => Promise<AnswerStatus>,
  options: PollAnswerOptions = {}
): Promise<PollAnswerResult> {
  const intervalMs = options.intervalMs ?? ASK_POLL_INTERVAL_MS;
  const timeoutMs = options.timeoutMs ?? ASK_POLL_TIMEOUT_MS;
  const startMs = Date.now();

  while (true) {
    if (options.signal?.aborted) {
      throw new DOMException("Aborted", "AbortError");
    }

    const res = await fetchStatus();
    if (res.status !== "pending") {
      return { timedOut: false, status: res };
    }

    const elapsed = Date.now() - startMs;
    if (elapsed >= timeoutMs) {
      return { timedOut: true, status: null };
    }

    options.onPending?.(elapsed);

    const remaining = timeoutMs - elapsed;
    const waitMs = Math.min(intervalMs, remaining);
    await new Promise<void>((resolve, reject) => {
      const onAbort = () => {
        clearTimeout(timer);
        reject(new DOMException("Aborted", "AbortError"));
      };
      const timer = setTimeout(() => {
        options.signal?.removeEventListener("abort", onAbort);
        resolve();
      }, waitMs);
      options.signal?.addEventListener("abort", onAbort, { once: true });
    });
  }
}

/**
 * Split text into evenly sized chunks for SSE streaming.
 */
export function chunkText(s: string, size = 24): string[] {
  if (!s || size <= 0) return [];
  const chunks: string[] = [];
  for (let i = 0; i < s.length; i += size) {
    chunks.push(s.slice(i, i + size));
  }
  return chunks;
}

/**
 * Transform an Answer into UI parts for streaming responses.
 * Strict SEC-28 enforcement: Strips all raw URLs from citations.
 */
export function answerToParts(a: AnswerPayload): UIPart[] {
  const parts: UIPart[] = [];

  parts.push({
    type: "data-status",
    value: a.status || "answered",
  });

  const textChunks = chunkText(a.text);
  for (const chunk of textChunks) {
    parts.push({
      type: "text",
      text: chunk,
    });
  }

  if (Array.isArray(a.citations)) {
    for (const c of a.citations) {
      const title = c.title || c.source_title || "Untitled Document";
      const filename =
        c.doc_path ||
        c.filename ||
        (c.source_id ? `doc_${c.source_id}.md` : "source.md");
      parts.push({
        type: "source-document",
        title: title.replace(/https?:\/\/[^\s]+/gi, "[internal-doc]"),
        filename: filename.replace(/https?:\/\/[^\s]+/gi, "document.md"),
      });
    }
  }

  const usedUnverified = Boolean(a.used_unverified ?? a.usedUnverified ?? false);
  const answerId = a.answer_id ?? a.answerId;
  parts.push({
    type: "data-meta",
    data: {
      status: a.status || "answered",
      usedUnverified,
      answerId,
    },
  });

  return parts;
}

/**
 * Extract [C1], [C2] citation markers from text and match to known citations.
 */
export function extractCitationsFromText(
  text: string,
  knownCitations: CitationItem[] = []
): CitationItem[] {
  const matches = text.matchAll(/\[(C\d+)\]/g);
  const foundIds = new Set<string>();
  for (const m of matches) {
    foundIds.add(m[1]);
  }

  const lookup = new Map<string, CitationItem>();
  for (const c of knownCitations) {
    lookup.set(c.id, c);
  }

  const results: CitationItem[] = [];
  const sortedIds = Array.from(foundIds).sort((a, b) => {
    const numA = parseInt(a.slice(1), 10);
    const numB = parseInt(b.slice(1), 10);
    return numA - numB;
  });

  for (const id of sortedIds) {
    const existing = lookup.get(id);
    if (existing) {
      results.push(existing);
    } else {
      const num = parseInt(id.slice(1), 10);
      results.push({
        id,
        number: Number.isNaN(num) ? 1 : num,
        source_title: `Citation [${id}]`,
        verified: undefined,
      });
    }
  }

  return results;
}

/**
 * Format stage message for Ask status indicator.
 */
export function getStageDescription(stage: StreamStage): string {
  switch (stage) {
    case "retrieving":
      return "Searching your vault notes...";
    case "reranking":
      return "Ranking candidate passages...";
    case "answering":
      return "Writing grounded answer...";
    case "completed":
      return "Answer complete.";
    case "error":
      return "Request failed.";
    case "idle":
    default:
      return "Ready.";
  }
}

export interface StreamCallbacks {
  onUpdate?: (state: StreamState) => void;
  onToken?: (token: string) => void;
  onStageChange?: (stage: StreamStage) => void;
}

/**
 * Parse an incoming SSE stream from `/api/ask`.
 */
export async function parseAskStream(
  streamSource: ReadableStream<Uint8Array> | Response,
  callbacks?: StreamCallbacks
): Promise<StreamState> {
  const stream: ReadableStream<Uint8Array> =
    streamSource instanceof Response
      ? streamSource.body || new ReadableStream()
      : streamSource;

  const reader = stream.getReader();
  const decoder = new TextDecoder();

  const state: StreamState = {
    stage: "retrieving",
    text: "",
    citations: [],
    statusMessage: getStageDescription("retrieving"),
  };

  const notify = () => {
    callbacks?.onUpdate?.({ ...state, citations: [...state.citations] });
  };

  notify();
  callbacks?.onStageChange?.(state.stage);

  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith(":")) continue;

        let payloadText = trimmed;
        if (payloadText.startsWith("data:")) {
          payloadText = payloadText.slice(5).trim();
        }
        if (!payloadText) continue;

        if (payloadText === "[DONE]") {
          if (state.stage !== "error") {
            state.stage = "completed";
            state.statusMessage = getStageDescription("completed");
            notify();
            callbacks?.onStageChange?.("completed");
          }
          continue;
        }

        const parsed = JSON.parse(payloadText) as Record<string, unknown>;

        if (parsed.type === "error") {
          state.stage = "error";
          state.error =
            typeof parsed.error === "string"
              ? parsed.error
              : "Ask pipeline failed";
          state.statusMessage = state.error;
          notify();
          callbacks?.onStageChange?.("error");
          continue;
        }

        if (parsed.type === "stage" || parsed.type === "status") {
          const rawStage = String(parsed.stage ?? parsed.status ?? "");
          if (
            rawStage === "retrieving" ||
            rawStage === "reranking" ||
            rawStage === "answering" ||
            rawStage === "completed"
          ) {
            state.stage = rawStage;
            state.statusMessage =
              typeof parsed.message === "string"
                ? parsed.message
                : getStageDescription(rawStage);
            notify();
            callbacks?.onStageChange?.(rawStage);
          }
        }

        if (parsed.type === "token" && typeof parsed.text === "string") {
          if (state.stage !== "answering" && state.stage !== "completed") {
            state.stage = "answering";
            state.statusMessage = getStageDescription("answering");
            callbacks?.onStageChange?.("answering");
          }
          state.text += parsed.text;
          callbacks?.onToken?.(parsed.text);
          notify();
        }

        if (parsed.type === "citations" && Array.isArray(parsed.citations)) {
          for (let idx = 0; idx < parsed.citations.length; idx++) {
            const c = parsed.citations[idx] as Record<string, unknown>;
            const num = typeof c.n === "number" ? c.n : idx + 1;
            const id = typeof c.id === "string" ? c.id : `C${num}`;
            const rawTitle = String(c.title ?? c.source_title ?? "Source Note");
            const rawPath = c.doc_path ? String(c.doc_path) : undefined;
            const item: CitationItem = {
              id,
              number: num,
              source_title: rawTitle.replace(/https?:\/\/[^\s]+/gi, "[internal-doc]"),
              doc_path: rawPath?.replace(/https?:\/\/[^\s]+/gi, "document.md"),
              heading: typeof c.heading === "string" ? c.heading : undefined,
              verified:
                typeof c.verified === "boolean" ? c.verified : undefined,
            };
            if (!state.citations.some((x) => x.id === item.id)) {
              state.citations.push(item);
            }
          }
          notify();
        }

        if (parsed.type === "meta" && parsed.meta && typeof parsed.meta === "object") {
          state.meta = {
            ...state.meta,
            ...(parsed.meta as StreamMeta),
          };
          notify();
        }
      }
    }

    if (state.stage !== "completed" && state.stage !== "error") {
      state.stage = "completed";
      state.statusMessage = getStageDescription("completed");
      notify();
      callbacks?.onStageChange?.("completed");
    }
  } catch (err) {
    state.stage = "error";
    state.error = err instanceof Error ? err.message : String(err);
    state.statusMessage = state.error;
    notify();
    callbacks?.onStageChange?.("error");
  }

  return state;
}
