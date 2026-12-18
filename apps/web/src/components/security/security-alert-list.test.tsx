import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  HEARTBEAT_STALE_MS,
  HeartbeatCard,
  SecurityAlertList,
  isHeartbeatStale,
} from "./security-alert-list";
import type { AlertOut } from "@/lib/api/types";

describe("SecurityAlertList (SEC-28 inert alert rendering)", () => {
  it("escapes raw HTML, scripts, images, and links in alert payloads as plain text", () => {
    const maliciousAlerts: AlertOut[] = [
      {
        level: "critical",
        source: 'falco<script>alert("src")</script>',
        rule: '<img src=x onerror="alert(1)">',
        service: '<iframe src="https://evil.example"></iframe>',
        summary:
          'Unexpected exec: <script>fetch("https://evil.example")</script> ' +
          '<a href="javascript:alert(1)">click</a> ' +
          '<img src="https://evil.example/px.png" onerror="alert(2)"> ' +
          "https://evil.example/steal",
        at: "2026-12-18T10:00:00Z",
      },
    ];

    const html = renderToStaticMarkup(
      <SecurityAlertList alerts={maliciousAlerts} />
    );

    // Must contain ZERO executable HTML elements or link/image elements
    expect(html).not.toMatch(/<script\b/i);
    expect(html).not.toMatch(/<img\b/i);
    expect(html).not.toMatch(/<iframe\b/i);
    expect(html).not.toMatch(/<a\b/i);
    expect(html).not.toMatch(/<[^>]+ href=/i);
    expect(html).not.toMatch(/<[^>]+ onerror=/i);

    // Raw text is preserved in escaped form for operator inspection
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain("&lt;img src=x");
    expect(html).toContain("&lt;a href=&quot;javascript:alert(1)&quot;&gt;");
    expect(html).toContain("https://evil.example/steal");
  });
});

describe("HeartbeatCard (>26h stale threshold)", () => {
  const nowMs = Date.parse("2026-12-19T12:00:00Z");

  it("treats null, invalid, and >26h timestamps as stale", () => {
    expect(isHeartbeatStale(null, nowMs)).toBe(true);
    expect(isHeartbeatStale("not-a-date", nowMs)).toBe(true);

    const staleTime = new Date(nowMs - HEARTBEAT_STALE_MS - 60_000).toISOString();
    expect(isHeartbeatStale(staleTime, nowMs)).toBe(true);

    const freshTime = new Date(nowMs - 2 * 60 * 60 * 1000).toISOString();
    expect(isHeartbeatStale(freshTime, nowMs)).toBe(false);
  });

  it("renders red stale highlight when heartbeat is missing or older than 26h", () => {
    const staleHtml = renderToStaticMarkup(
      <HeartbeatCard
        heartbeat={{
          last_sent: null,
          critical_24h: 2,
          warnings_24h: 5,
        }}
        nowMs={nowMs}
      />
    );
    expect(staleHtml).toContain('data-heartbeat-stale="true"');
    expect(staleHtml).toContain("Stale / Missing");
    expect(staleHtml).toContain("text-rose-300");

    const freshHtml = renderToStaticMarkup(
      <HeartbeatCard
        heartbeat={{
          last_sent: new Date(nowMs - 3600_000).toISOString(),
          critical_24h: 0,
          warnings_24h: 1,
        }}
        nowMs={nowMs}
      />
    );
    expect(freshHtml).toContain('data-heartbeat-stale="false"');
    expect(freshHtml).toContain("Fresh");
  });
});
