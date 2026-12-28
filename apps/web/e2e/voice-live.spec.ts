import { expect, test, type Page } from "playwright/test";

async function emitVoiceLiveEvent(
  page: Page,
  detail: Record<string, unknown>
): Promise<void> {
  await page.evaluate((payload) => {
    window.dispatchEvent(
      new CustomEvent("tr:voice-live-event", { detail: payload })
    );
  }, detail);
}

test.describe("Live Voice Coach screen (/voice/live, Phase 9 Task 4)", () => {
  test("orb data-state transitions follow live session events and captions escape HTML", async ({
    page,
  }) => {
    await page.goto("/voice/live?mock=1");
    await expect(page.locator("main [data-state='idle']")).toBeVisible();

    await page.getByRole("button", { name: "Start" }).click();
    await expect(page.locator("main [data-state='listening']")).toBeVisible();

    await emitVoiceLiveEvent(page, { type: "bot-thinking" });
    await expect(page.locator("main [data-state='thinking']")).toBeVisible();

    await emitVoiceLiveEvent(page, { type: "bot-started-speaking" });
    await expect(page.locator("main [data-state='talking']")).toBeVisible();

    await emitVoiceLiveEvent(page, {
      type: "user-transcription",
      text: "Hello coach <img src=x onerror=alert(1)>",
      final: true,
    });
    await emitVoiceLiveEvent(page, {
      type: "bot-transcription",
      text: "Welcome back! Tell me about your system design.",
      final: true,
    });

    await expect(
      page.locator("[data-speaker='user']").getByText("Hello coach <img src=x onerror=alert(1)>")
    ).toBeVisible();
    await expect(
      page.locator("[data-speaker='coach']").getByText("Welcome back! Tell me about your system design.")
    ).toBeVisible();
    expect(await page.locator("[data-speaker='user'] img").count()).toBe(0);

    await page.getByRole("button", { name: "Stop" }).click();
    await expect(page.locator("main [data-state='idle']")).toBeVisible();
  });

  test("prefers-reduced-motion renders the 2D fallback orb", async ({
    browser,
  }) => {
    const ctx = await browser.newContext({ reducedMotion: "reduce" });
    const page = await ctx.newPage();
    try {
      await page.goto("/voice/live?mock=1");
      await expect(page.locator("main [data-fallback='2d']")).toBeVisible();
    } finally {
      await ctx.close();
    }
  });

  test("read-aloud highlights word timings and shadowing renders pitch contours", async ({
    page,
  }) => {
    await page.goto("/voice/live?mock=1");

    await page.getByRole("button", { name: /Read Aloud/i }).click();
    await page.getByRole("button", { name: "Start" }).click();
    await expect(page.locator("main [data-state='listening']")).toBeVisible();

    await emitVoiceLiveEvent(page, {
      type: "passage",
      passage: "Monetary policy anchors inflation expectations.",
    });
    await emitVoiceLiveEvent(page, {
      type: "word-timings",
      currentTimeS: 0.45,
      words: [
        { word: "Monetary", start_s: 0.0, end_s: 0.35, score: 0.95 },
        { word: "policy", start_s: 0.36, end_s: 0.7, score: 0.91 },
      ],
    });

    await expect(
      page.locator("[data-word-index='0'][data-word-state='spoken']")
    ).toBeVisible();
    await expect(
      page.locator("[data-word-index='1'][data-word-state='active']")
    ).toBeVisible();

    await page.getByRole("button", { name: "Stop" }).click();
    await expect(page.locator("main [data-state='idle']")).toBeVisible();
    await page.getByRole("button", { name: /Shadowing/i }).click();
    await page.getByRole("button", { name: "Start" }).click();
    await expect(page.locator("main [data-state='listening']")).toBeVisible();

    await emitVoiceLiveEvent(page, {
      type: "shadowing-pitch",
      userPitch: [
        [0.0, 185],
        [0.2, 210],
        [0.4, 198],
      ],
      coachPitch: [
        [0.0, 190],
        [0.2, 215],
        [0.4, 200],
      ],
    });

    await expect(page.locator("svg polyline[data-series='user']")).toBeVisible();
    await expect(page.locator("svg polyline[data-series='coach']")).toBeVisible();
  });

  test("non-voice pages and idle /voice/live never request microphone access", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      const win = window as unknown as { __trGumCalls: number };
      win.__trGumCalls = 0;
      if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
        const orig = navigator.mediaDevices.getUserMedia.bind(
          navigator.mediaDevices
        );
        navigator.mediaDevices.getUserMedia = (constraints) => {
          win.__trGumCalls += 1;
          return orig(constraints);
        };
      }
    });

    for (const route of [
      "/today",
      "/ask",
      "/library",
      "/practice",
      "/world",
      "/exams",
      "/voice",
      "/voice/live",
    ]) {
      await page.goto(route);
    }

    const gumCalls = await page.evaluate(
      () => (window as unknown as { __trGumCalls: number }).__trGumCalls
    );
    expect(gumCalls).toBe(0);
  });
});
