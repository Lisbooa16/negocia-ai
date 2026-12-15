import js from "@eslint/js";
import ts from "typescript-eslint";
import globals from "globals";
export default ts.config(
  {
    ignores: [
      "dist",
      "node_modules",
      "src/shared/openapi.d.ts",
      "playwright-report",
      "synthetic-report",
      "test-results",
      "test-results-synthetic",
      "coverage",
    ],
  },
  js.configs.recommended,
  ...ts.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
  },
);
