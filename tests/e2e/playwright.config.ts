import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { defineConfig } from "@playwright/test";

// Each run gets an empty data directory and the scripted model, so results are repeatable.
const root = path.resolve(import.meta.dirname, "../..");
const python =
  process.env.PYTHON ??
  path.join(root, "backend/.venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const backendPort = 8100;
const webPort = 3100;

export default defineConfig({
  testDir: ".",
  workers: 1,
  timeout: 300_000,
  expect: { timeout: 20_000 }, // computers that also run a model are slow
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: `http://127.0.0.1:${webPort}`, trace: "retain-on-failure" },
  projects: [
    { name: "setup", testMatch: "setup.ts" },
    {
      name: "desktop",
      testMatch: "*.spec.ts",
      dependencies: ["setup"],
      use: { viewport: { width: 1366, height: 820 } },
    },
    {
      name: "phone",
      testMatch: "*.spec.ts",
      dependencies: ["setup"],
      use: {
        viewport: { width: 390, height: 844 },
        hasTouch: true,
        isMobile: true,
      },
    },
  ],
  webServer: [
    {
      command: `"${python}" -m uvicorn app.main:app --port ${backendPort}`,
      cwd: path.join(root, "backend"),
      timeout: 300_000,
      url: `http://127.0.0.1:${backendPort}/api/v1/health`,
      env: {
        DATA_DIR: process.env.E2E_DATA_DIR ?? mkdtempSync(path.join(tmpdir(), "datasense-e2e-")),
        LLM_MODE: "scripted",
        PYTHONPATH: root, // the scripted model lives in tests/fakes
      },
    },
    {
      command: `npx vite build --outDir node_modules/.e2e-dist --emptyOutDir && npx vite preview --outDir node_modules/.e2e-dist --port ${webPort} --strictPort`,
      cwd: path.join(root, "frontend"),
      timeout: 300_000,
      url: `http://127.0.0.1:${webPort}`,
      env: { BACKEND_PORT: String(backendPort) },
    },
  ],
});
