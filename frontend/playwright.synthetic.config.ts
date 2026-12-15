import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e-synthetic",
  outputDir: "test-results-synthetic",
  workers: 1,
  use: {
    locale: "pt-BR",
    timezoneId: "America/Sao_Paulo",
    baseURL: "http://127.0.0.1:5174",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "synthetic-chromium", use: { ...devices["Desktop Chrome"] } },
    {
      name: "synthetic-mobile-320",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 320, height: 740 },
      },
    },
  ],
  webServer: {
    command: "npm run preview -- --port 5174 --strictPort",
    url: "http://127.0.0.1:5174",
    env: { API_PROXY_TARGET: "http://127.0.0.1:8001" },
    reuseExistingServer: false,
  },
  reporter: [
    ["list"],
    ["html", { outputFolder: "synthetic-report", open: "never" }],
  ],
});
