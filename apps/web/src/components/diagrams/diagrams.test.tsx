import { describe, expect, it } from "vitest";
import { parseMermaidDiagram } from "./interactive-diagram";

describe("parseMermaidDiagram (SEC-28 pure AST)", () => {
  it("parses layered flowchart nodes, shapes, and labeled edges", () => {
    const code = `
      flowchart LR
        A([User Query]) --> B[Hybrid Search]
        B -->|top 12| C{Reranker}
        C -.-> D[(Local Vault)]
        C ==> E(Grounded Answer)
    `;
    const parsed = parseMermaidDiagram(code);
    expect(parsed.kind).toBe("flowchart");
    expect(parsed.direction).toBe("LR");
    expect(parsed.nodes).toHaveLength(5);
    expect(parsed.nodes.find((n) => n.id === "A")?.shape).toBe("stadium");
    expect(parsed.nodes.find((n) => n.id === "C")?.shape).toBe("decision");
    expect(parsed.nodes.find((n) => n.id === "D")?.shape).toBe("database");
    expect(parsed.edges).toHaveLength(4);
    expect(parsed.edges[1]).toMatchObject({ from: "B", to: "C", label: "top 12", style: "arrow" });
    expect(parsed.edges[2]).toMatchObject({ from: "C", to: "D", style: "dashed" });
    expect(parsed.edges[3]).toMatchObject({ from: "C", to: "E", style: "thick" });
  });

  it("parses sequenceDiagram participants and dashed replies", () => {
    const code = `
      sequenceDiagram
        participant U as User
        participant J as Jarvis
        U->>J: Record local voice clip
        J-->>U: Kokoro spoken reply
    `;
    const parsed = parseMermaidDiagram(code);
    expect(parsed.kind).toBe("sequence");
    expect(parsed.participants).toEqual(["User", "Jarvis"]);
    expect(parsed.messages).toHaveLength(2);
    expect(parsed.messages[1].dashed).toBe(true);
  });
});
