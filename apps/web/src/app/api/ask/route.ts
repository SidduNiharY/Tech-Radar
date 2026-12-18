import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { ApiConfigError, upstreamFetch } from "@/lib/api/server";
import type { AnswerStatus, AskResponse } from "@/lib/api/types";
import { ASK_POLL_INTERVAL_MS, ASK_POLL_TIMEOUT_MS, chunkText, pollAnswer } from "@/lib/stream";

export const dynamic = "force-dynamic";

const MAX_QUESTION_CHARS = 500;

export async function POST(request: NextRequest) {
  let payload: { question?: unknown; verified_only?: unknown };
  try {
    payload = (await request.json()) as {
      question?: unknown;
      verified_only?: unknown;
    };
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  const question = typeof payload.question === "string" ? payload.question.trim() : "";
  if (!question || question.length > MAX_QUESTION_CHARS) {
    return NextResponse.json(
      { error: `Question must be 1-${MAX_QUESTION_CHARS} characters` },
      { status: 400 }
    );
  }
  const verifiedOnly = Boolean(payload.verified_only);

  let askRes: Response;
  try {
    askRes = await upstreamFetch("/v1/ask", {
      method: "POST",
      body: JSON.stringify({ question, verified_only: verifiedOnly }),
      contentType: "application/json",
      request,
    });
  } catch (err) {
    if (err instanceof ApiConfigError) {
      return NextResponse.json({ error: err.message }, { status: 503 });
    }
    return NextResponse.json({ error: "Backend API is unreachable" }, { status: 503 });
  }

  if (!askRes.ok) {
    const errText = await askRes.text();
    return new NextResponse(errText || JSON.stringify({ error: "Ask failed" }), {
      status: askRes.status,
      headers: { "Content-Type": "application/json" },
    });
  }

  const created = (await askRes.json()) as AskResponse;
  const answerId = created.answer_id;

  const accept = request.headers.get("accept") ?? "";
  if (accept.includes("application/json") && !accept.includes("text/event-stream")) {
    return NextResponse.json(created, { status: 200 });
  }

  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    async start(controller) {
      const send = (obj: unknown) => {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(obj)}\n\n`));
      };

      try {
        send({
          type: "stage",
          stage: "retrieving",
          message: "Searching your knowledge vault...",
        });

        let emittedRerank = false;
        const result = await pollAnswer(
          async (): Promise<AnswerStatus> => {
            const statusRes = await upstreamFetch(`/v1/answers/${answerId}`, {
              method: "GET",
              request,
            });
            if (!statusRes.ok) {
              throw new Error(`Status check failed (${statusRes.status})`);
            }
            return (await statusRes.json()) as AnswerStatus;
          },
          {
            intervalMs: ASK_POLL_INTERVAL_MS,
            timeoutMs: ASK_POLL_TIMEOUT_MS,
            signal: request.signal,
            onPending: (elapsedMs) => {
              if (!emittedRerank && elapsedMs >= 3_000) {
                emittedRerank = true;
                send({
                  type: "stage",
                  stage: "reranking",
                  message: "Scoring passages and drafting grounded answer...",
                });
              } else {
                controller.enqueue(encoder.encode(`: keepalive ${Math.round(elapsedMs / 1000)}s\n\n`));
              }
            },
          }
        );

        if (result.timedOut || !result.status) {
          send({
            type: "error",
            error: "Timed out waiting for answer after 120 seconds.",
          });
          controller.enqueue(encoder.encode("data: [DONE]\n\n"));
          controller.close();
          return;
        }

        const answer = result.status.answer;
        if (!answer) {
          send({
            type: "meta",
            meta: {
              answerId,
              status: result.status.status,
              usedUnverified: false,
            },
          });
          send({
            type: "token",
            text:
              result.status.status === "not_found"
                ? "Not found in your notes."
                : "Answer needs review.",
          });
          controller.enqueue(encoder.encode("data: [DONE]\n\n"));
          controller.close();
          return;
        }

        send({
          type: "stage",
          stage: "answering",
          message: "Writing grounded answer...",
        });

        // Strip any URLs from citation fields per SEC-28 before emitting
        const safeCitations = (answer.citations ?? []).map((c) => ({
          n: c.n,
          id: `C${c.n}`,
          title: c.title.replace(/https?:\/\/[^\s]+/gi, "[internal-doc]"),
          doc_path: c.doc_path.replace(/https?:\/\/[^\s]+/gi, "document.md"),
          heading: c.heading,
          verified: c.verified,
        }));

        send({
          type: "citations",
          citations: safeCitations,
        });

        for (const chunk of chunkText(answer.text, 48)) {
          send({ type: "token", text: chunk });
        }

        send({
          type: "meta",
          meta: {
            answerId: answer.id,
            status: answer.status,
            usedUnverified: answer.used_unverified,
          },
        });
        controller.enqueue(encoder.encode("data: [DONE]\n\n"));
      } catch (err) {
        if (!(err instanceof Error && err.name === "AbortError")) {
          send({
            type: "error",
            error:
              err instanceof Error
                ? err.message
                : "Failed to poll backend answer",
          });
        }
      } finally {
        controller.close();
      }
    },
  });

  return new NextResponse(stream, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-store, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}
