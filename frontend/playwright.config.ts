import { existsSync } from "node:fs";
import { defineConfig } from "@playwright/test";

const python = ["../.venv/Scripts/python.exe", "../.venv/bin/python"].find((p) => existsSync(p)) ?? "python";

export default defineConfig({
  testDir: "e2e",
  outputDir: "../.cache/e2e",
  workers: 1, // the tests share one server and its data
  timeout: 90_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: "http://localhost:5174",
    viewport: { width: 1280, height: 800 },
    // CI installs Chromium. Elsewhere the tests use the installed Chrome.
    channel: process.env.CI ? undefined : "chrome",
  },
  projects: [
    { name: "tests", testMatch: "dashboard.spec.ts" },
    { name: "video", testMatch: "demo-video.ts" },
  ],
  webServer: [
    { command: `"${python}" e2e/server.py`, url: "http://127.0.0.1:8011/healthz", timeout: 60_000 },
    {
      // A separate production build, so a running dev server is not disturbed.
      command: "npx vite build --outDir ../.cache/e2e-dist --emptyOutDir && npx vite preview --outDir ../.cache/e2e-dist --port 5174 --strictPort",
      url: "http://localhost:5174",
      env: { BACKEND_URL: "http://127.0.0.1:8011" },
    },
  ],
});
