import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.{ts,tsx}"],
    setupFiles: ["./tests/setup.ts"],
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/shared/openapi.d.ts"],
      thresholds: {
        "src/shared/money.ts": { lines: 100, branches: 100, functions: 100 },
        "src/shared/api.ts": { lines: 85, branches: 85 },
        "src/shared/boundary.tsx": { lines: 90 },
        "src/shared/useExpired.ts": { lines: 100 },
        "src/shared/dates.ts": { lines: 100 },
      },
    },
  },
});
