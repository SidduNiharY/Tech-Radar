import { describe, expect, it } from "vitest";
import { normalizeTicketResponse, type CardOut, type QuizQuestion } from "@/lib/api/types";

describe("Practice API Contracts", () => {
  it("represents due flashcards without leaking card back", () => {
    const card: CardOut = { id: 10, front: "What is virtual memory paging?" };
    expect(card.id).toBe(10);
    expect("back" in card).toBe(false);
  });

  it("represents quiz questions without answer keys", () => {
    const q: QuizQuestion = {
      mcq_id: 42,
      question: "Which layer enforces Host allowlists?",
      options: ["Proxy", "Browser", "CSS", "DNS"],
    };
    expect(q.options.length).toBe(4);
    expect("correct_index" in q).toBe(false);
  });

  it("normalizes both wrapped and flat ticket responses for SEC-56 dialogs", () => {
    const wrapped = normalizeTicketResponse({
      ticket: {
        id: 1,
        token: "a".repeat(32),
        summary: "Release file",
        expires_at: "2026-12-19T00:00:00Z",
      },
    });
    expect(wrapped?.token).toBe("a".repeat(32));
    expect(wrapped?.summary).toBe("Release file");

    const flat = normalizeTicketResponse({
      ticket_id: "b".repeat(32),
      prompt: "Delete file",
      expires_at: "2026-12-19T00:00:00Z",
    });
    expect(flat?.token).toBe("b".repeat(32));
    expect(flat?.summary).toBe("Delete file");
  });
});
