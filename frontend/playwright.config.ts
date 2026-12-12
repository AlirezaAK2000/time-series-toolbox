import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 90_000,
  expect: { timeout: 18_000 },
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:8765",
    browserName: process.env.TS_TEST_BROWSER === "webkit" ? "webkit" : "chromium",
    launchOptions: { executablePath: process.env.TS_TEST_CHROME },
  },
  webServer: {
    command: "cd .. && .venv/bin/python -m scripts.test_host",
    url: "http://127.0.0.1:8765",
    timeout: 60_000,
  },
});
