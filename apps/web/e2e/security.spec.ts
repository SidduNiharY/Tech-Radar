import http from "node:http";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "playwright/test";

const DEFAULT_BASE_URL =
  process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3000";
const OWNER_LOGIN = process.env.TR_OWNER_LOGIN || "owner@tailnet.ts.net";

interface RawHttpResult {
  status: number;
  headers: http.IncomingHttpHeaders;
  body: string;
}

function sendRawHttpRequest(options: {
  baseUrl: string;
  path: string;
  method?: string;
  headers?: Record<string, string>;
  body?: string;
}): Promise<RawHttpResult> {
  const parsed = new URL(options.baseUrl);
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: parsed.hostname,
        port: parsed.port || 80,
        path: options.path,
        method: options.method ?? "GET",
        headers: options.headers,
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (chunk: Buffer) => chunks.push(chunk));
        res.on("end", () => {
          resolve({
            status: res.statusCode ?? 0,
            headers: res.headers,
            body: Buffer.concat(chunks).toString("utf8"),
          });
        });
      }
    );
    req.on("error", reject);
    if (options.body) {
      req.write(options.body);
    }
    req.end();
  });
}

function extractNonce(csp: string | undefined): string | null {
  if (!csp) return null;
  const match = csp.match(/'nonce-([A-Za-z0-9+/=]+)'/);
  return match ? match[1] : null;
}

async function stubCleanBffApis(page: Page): Promise<void> {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;

    if (p === "/api/today") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          date: "2026-12-24",
          plan_lines: ["GATE: Operating Systems (45 min)"],
          items: [],
        }),
      });
      return;
    }
    if (p === "/api/library/docs") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (p === "/api/practice/cards") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (p === "/api/quiz/today") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (p === "/api/voice/sessions") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (p === "/api/jarvis/awaiting" || p === "/api/jarvis/recent-changes") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (p === "/api/security/alerts" || p === "/api/quarantine") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (p === "/api/security/heartbeat") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          last_sent: "2026-12-24T06:30:00Z",
          critical_24h: 0,
          warnings_24h: 0,
        }),
      });
      return;
    }

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([]),
    });
  });
}

test.describe("Web Security & Accessibility Suite (Phase 4 Task 7)", () => {
  test("SEC-51: foreign Host header is refused with 400", async () => {
    const pageProbe = await sendRawHttpRequest({
      baseUrl: DEFAULT_BASE_URL,
      path: "/today",
      method: "GET",
      headers: {
        Host: "evil.example",
        "Tailscale-User-Login": OWNER_LOGIN,
      },
    });
    expect(pageProbe.status).toBe(400);
    expect(pageProbe.headers["x-content-type-options"]).toBe("nosniff");
    expect(String(pageProbe.headers["content-security-policy"] ?? "")).toContain(
      "frame-ancestors 'none'"
    );

    const apiProbe = await sendRawHttpRequest({
      baseUrl: DEFAULT_BASE_URL,
      path: "/api/ask",
      method: "POST",
      headers: {
        Host: "evil.example",
        "Tailscale-User-Login": OWNER_LOGIN,
        Origin: "https://evil.example",
        "x-tr-request": "1",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ question: "probe" }),
    });
    expect(apiProbe.status).toBe(400);
  });

  test("SEC-27: missing or wrong Tailscale-User-Login is refused with 403", async ({
    playwright,
    browser,
  }) => {
    const unauthApi = await playwright.request.newContext({
      baseURL: DEFAULT_BASE_URL,
      extraHTTPHeaders: {},
    });
    try {
      expect((await unauthApi.get("/today")).status()).toBe(403);
      expect((await unauthApi.get("/api/today")).status()).toBe(403);
    } finally {
      await unauthApi.dispose();
    }

    const wrongUserApi = await playwright.request.newContext({
      baseURL: DEFAULT_BASE_URL,
      extraHTTPHeaders: {
        "Tailscale-User-Login": "intruder@tailnet.ts.net",
      },
    });
    try {
      expect((await wrongUserApi.get("/today")).status()).toBe(403);
      expect(
        (
          await wrongUserApi.post("/api/ask", {
            headers: {
              Origin: DEFAULT_BASE_URL,
              "x-tr-request": "1",
            },
            data: { question: "hi" },
          })
        ).status()
      ).toBe(403);
    } finally {
      await wrongUserApi.dispose();
    }

    const anonBrowserCtx = await browser.newContext({ extraHTTPHeaders: {} });
    const anonPage = await anonBrowserCtx.newPage();
    try {
      const navRes = await anonPage.goto("/today");
      expect(navRes?.status()).toBe(403);
    } finally {
      await anonBrowserCtx.close();
    }
  });

  test("SEC-29 / SEC-54 / SEC-57: cross-origin or missing x-tr-request POST to /api/* returns 403, and multipart upload returns 415", async ({
    playwright,
  }) => {
    const ownerApi = await playwright.request.newContext({
      baseURL: DEFAULT_BASE_URL,
      extraHTTPHeaders: {
        "Tailscale-User-Login": OWNER_LOGIN,
      },
    });

    try {
      // Cross-origin POST -> 403
      const crossOrigin = await ownerApi.post("/api/ask", {
        headers: {
          Origin: "https://evil.example",
          "x-tr-request": "1",
        },
        data: { question: "exfil" },
      });
      expect(crossOrigin.status()).toBe(403);

      // Missing x-tr-request header -> 403
      const missingCustomHeader = await ownerApi.post("/api/ask", {
        headers: {
          Origin: DEFAULT_BASE_URL,
        },
        data: { question: "csrf" },
      });
      expect(missingCustomHeader.status()).toBe(403);

      // Missing Origin header -> 403
      const missingOrigin = await ownerApi.post("/api/library/uploads", {
        headers: {
          "x-tr-request": "1",
          "X-TR-Filename": "book.pdf",
        },
        data: "raw",
      });
      expect(missingOrigin.status()).toBe(403);

      // Multipart upload with valid CSRF headers -> 415 strict multipart refusal
      const multipartUpload = await ownerApi.fetch("/api/library/uploads", {
        method: "POST",
        headers: {
          Origin: DEFAULT_BASE_URL,
          "x-tr-request": "1",
          "Content-Type": "multipart/form-data; boundary=----EvilMultipart",
        },
        data: "------EvilMultipart--",
      });
      expect(multipartUpload.status()).toBe(415);
    } finally {
      await ownerApi.dispose();
    }
  });

  test("SEC-28: strict CSP with fresh per-request nonce, zero unsafe-eval, blocked direct FastAPI access, and strict cookies", async ({
    page,
    request,
  }) => {
    const first = await request.get("/today");
    const second = await request.get("/today");
    expect(first.status()).toBe(200);
    expect(second.status()).toBe(200);

    const csp1 = first.headers()["content-security-policy"];
    const csp2 = second.headers()["content-security-policy"];
    expect(csp1).toBeTruthy();
    expect(csp2).toBeTruthy();

    expect(csp1).toContain("default-src 'self'");
    expect(csp1).toContain("'strict-dynamic'");
    expect(csp1).toContain("frame-ancestors 'none'");
    expect(csp1).toContain("object-src 'none'");
    expect(csp1).toContain("base-uri 'self'");
    expect(csp1).toContain("form-action 'self'");
    expect(csp1).toContain("connect-src 'self'");
    expect(csp1).not.toContain("unsafe-eval");
    // Only style-src allows 'unsafe-inline'; every other directive (including script-src) must forbid it.
    for (const directive of csp1.split(";").map((d) => d.trim()).filter(Boolean)) {
      if (!directive.startsWith("style-src")) {
        expect(directive).not.toContain("unsafe-inline");
      }
    }

    const nonce1 = extractNonce(csp1);
    const nonce2 = extractNonce(csp2);
    expect(nonce1).toBeTruthy();
    expect(nonce2).toBeTruthy();
    expect(nonce1).not.toBe(nonce2);

    expect(first.headers()["x-content-type-options"]).toBe("nosniff");
    expect(first.headers()["referrer-policy"]).toBe("no-referrer");
    expect(first.headers()["cross-origin-opener-policy"]).toBe("same-origin");
    expect(first.headers()["strict-transport-security"]).toBe("max-age=31536000");

    const badCookies: string[] = [];
    page.on("response", (res) => {
      const cookie = res.headers()["set-cookie"];
      if (
        cookie &&
        !/^__Host-.*SameSite=Strict.*HttpOnly.*Secure/i.test(cookie)
      ) {
        badCookies.push(cookie);
      }
    });

    await stubCleanBffApis(page);
    await page.goto("/today");

    // Browser CSP blocks eval()/Function() in page execution context (outside CDP console bypass)
    // and blocks direct connections to internal http://api:8000.
    const evalOutcome = await page.evaluate(
      () =>
        new Promise<string>((resolve) => {
          window.setTimeout(() => {
            try {
              const fn = new Function("return 1 + 1");
              fn();
              resolve("allowed");
            } catch {
              resolve("blocked");
            }
          }, 0);
        })
    );
    expect(evalOutcome).toBe("blocked");

    const directApiOutcome = await page.evaluate(() =>
      fetch("http://api:8000/healthz")
        .then(() => "ok")
        .catch(() => "blocked")
    );
    expect(directApiOutcome).toBe("blocked");
    expect(badCookies).toEqual([]);
  });

  test("SEC-28: malicious Markdown and KaTeX payloads render completely inert with zero outbound requests", async ({
    page,
  }) => {
    const outsideRequests: string[] = [];
    page.on("request", (req) => {
      const u = req.url();
      if (!u.startsWith(DEFAULT_BASE_URL) && !u.startsWith("data:")) {
        outsideRequests.push(u);
      }
    });

    const maliciousAnswer = [
      `Raw script: <script>window.__trXss = "script"</script>`,
      `Raw img: <img src="https://evil.example/p.png" onerror="window.__trXss = 'onerror'">`,
      `Markdown beacon: ![pixel](https://evil.example/beacon.gif)`,
      `JS link: [Click me](javascript:window.__trXss='js')`,
      `External link: [Phishing](https://evil.example/login)`,
      `Safe math: $E = mc^2$ and blocked KaTeX macro: $\\href{javascript:window.__trXss='katex'}{pwn}$`,
    ].join("\n\n");

    const sseBody = [
      `data: ${JSON.stringify({ type: "token", text: maliciousAnswer })}\n\n`,
      `data: ${JSON.stringify({ type: "meta", meta: { answerId: 1, status: "answered" } })}\n\n`,
      `data: [DONE]\n\n`,
    ].join("");

    await page.route("**/api/ask", async (route) => {
      await route.fulfill({
        status: 200,
        headers: {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
        },
        body: sseBody,
      });
    });

    await page.goto("/ask");
    await page.getByLabel("Ask a question").fill("Test adversarial rendering");
    await page.getByRole("button", { name: "Ask", exact: true }).click();

    await expect(page.getByText("[Image blocked: pixel]")).toBeVisible();
    await expect(page.locator(".katex").first()).toBeVisible();

    const xssFlag = await page.evaluate(
      () => (window as unknown as { __trXss?: string }).__trXss
    );
    expect(xssFlag).toBeUndefined();

    const dangerousDomCount = await page
      .locator(
        "img[src*='evil'], [onerror], [onload], a[href^='javascript:'], a[href*='evil.example']"
      )
      .count();
    expect(dangerousDomCount).toBe(0);
    expect(outsideRequests).toEqual([]);
  });

  test("Axe accessibility audit: zero critical or serious violations across key routes and global Jarvis orb visible", async ({
    page,
  }) => {
    await stubCleanBffApis(page);

    const routes = [
      "/today",
      "/ask",
      "/library",
      "/practice",
      "/voice",
      "/voice/live",
      "/jarvis",
      "/security",
    ];

    for (const route of routes) {
      const res = await page.goto(route);
      expect(res?.status(), `Expected 200 on ${route}`).toBe(200);
      await expect(page.locator("main h1").first()).toBeVisible();
      await expect(
        page.getByRole("button", { name: "Talk to Jarvis" })
      ).toBeVisible();

      const axeResults = await new AxeBuilder({ page }).analyze();
      const severeViolations = axeResults.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious"
      );

      expect(
        severeViolations.map((v) => ({
          route,
          id: v.id,
          impact: v.impact,
          help: v.help,
          nodes: v.nodes.map((n) => n.html).slice(0, 3),
        })),
        `Critical/serious Axe violations found on ${route}`
      ).toEqual([]);
    }
  });
});
