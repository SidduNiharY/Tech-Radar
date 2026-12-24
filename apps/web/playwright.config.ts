import { defineConfig, devices } from "playwright/test";

const BASE_URL = process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3000";
const OWNER_LOGIN = process.env.TR_OWNER_LOGIN || "owner@tailnet.ts.net";
const CHROME_CHANNEL = process.env.PLAYWRIGHT_CHROME_CHANNEL || undefined;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI ? "github" : "list",
  timeout: 30_000,
  use: {
    baseURL: BASE_URL,
    extraHTTPHeaders: {
      "Tailscale-User-Login": OWNER_LOGIN,
    },
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        ...(CHROME_CHANNEL ? { channel: CHROME_CHANNEL } : {}),
        launchOptions: {
          args: [
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
          ],
        },
      },
    },
  ],
  webServer:
    process.env.PLAYWRIGHT_SKIP_WEBSERVER === "1"
      ? undefined
      : {
          command:
            "node -e \"const fs=require('node:fs');if(fs.existsSync('public'))fs.cpSync('public','.next/standalone/public',{recursive:true});if(fs.existsSync('.next/static'))fs.cpSync('.next/static','.next/standalone/.next/static',{recursive:true});\" && node .next/standalone/server.js",
          port: 3000,
          reuseExistingServer: !process.env.CI,
          timeout: 60_000,
          env: {
            ...process.env,
            NODE_ENV: "production",
            HOSTNAME: "127.0.0.1",
            PORT: "3000",
            TR_OWNER_LOGIN: OWNER_LOGIN,
            TR_ALLOWED_HOSTS:
              process.env.TR_ALLOWED_HOSTS || "127.0.0.1:3000,localhost:3000",
            TR_PUBLIC_ORIGIN: process.env.TR_PUBLIC_ORIGIN || BASE_URL,
          },
        },
});
