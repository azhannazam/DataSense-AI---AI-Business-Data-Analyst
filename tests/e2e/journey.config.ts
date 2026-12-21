import { defineConfig } from "@playwright/test";

// The whole journey against an installation that is already running, with the real model. It takes the
// screenshots of the README. Needs an installation without any user:
//   BASE_URL=http://127.0.0.1:3000 npx playwright test --config journey.config.ts
export default defineConfig({
  testDir: ".",
  testMatch: "journey.ts",
  workers: 1,
  timeout: 3 * 3600_000,
  expect: { timeout: 60_000 },
  use: {
    baseURL: process.env.BASE_URL ?? "http://127.0.0.1:3000",
    viewport: { width: 1366, height: 900 },
    trace: "off",
  },
});
