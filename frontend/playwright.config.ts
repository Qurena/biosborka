import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 30_000,
  expect: { timeout: 8000 },
  reporter: "list",
  use: {
    viewport: { width: 1440, height: 900 },
    locale: "ru-RU",
    timezoneId: "Europe/Moscow",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "mock",
      testMatch: ["**/mock.spec.ts", "**/v9.spec.ts"],
      use: { baseURL: "http://127.0.0.1:5175" },
    },
    {
      name: "http",
      testMatch: "**/http.spec.ts",
      use: { baseURL: "http://127.0.0.1:5176" },
    },
  ],
  webServer: [
    {
      command: "npm run dev -- --port 5175 --strictPort",
      url: "http://127.0.0.1:5175",
      reuseExistingServer: false,
      env: { VITE_API_MODE: "mock", VITE_DEV_PANEL: "true" },
    },
    {
      command: "npm run dev -- --port 5176 --strictPort",
      url: "http://127.0.0.1:5176",
      reuseExistingServer: false,
      env: { VITE_API_MODE: "http", VITE_DEV_PANEL: "false" },
    },
  ],
});
