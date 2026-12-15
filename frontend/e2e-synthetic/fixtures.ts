import { expect, test as base } from "@playwright/test";
import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, openSync, closeSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
export const test = base.extend<object, { syntheticBackend: void }>({
  syntheticBackend: [
    async ({ browserName }, use, workerInfo) => {
      const ready = "http://127.0.0.1:8001/health/ready/";
      let occupied = false;
      try {
        await fetch(ready, { signal: AbortSignal.timeout(1000) });
        occupied = true;
      } catch {
        /* No process owns the dedicated port. */
      }
      if (occupied)
        throw new Error(
          "Port 8001 is occupied; stop the manually started synthetic server before this suite.",
        );
      mkdirSync(workerInfo.project.outputDir, { recursive: true });
      const log = openSync(
        join(
          workerInfo.project.outputDir,
          `backend-${browserName}-${workerInfo.project.name}.log`,
        ),
        "w",
      );
      const child = spawn("uv", ["run", "python", "tests/e2e_server.py"], {
        cwd: fileURLToPath(new URL("../..", import.meta.url)),
        windowsHide: true,
        stdio: ["ignore", log, log],
      });
      try {
        let available = false;
        for (
          let attempt = 0;
          attempt < 120 && child.exitCode === null;
          attempt++
        ) {
          try {
            if (
              (await fetch(ready, { signal: AbortSignal.timeout(1000) })).ok
            ) {
              available = true;
              break;
            }
          } catch {
            /* Startup is still in progress. */
          }
          await new Promise((resolve) => setTimeout(resolve, 250));
        }
        if (!available)
          throw new Error(
            "Synthetic backend did not become ready; see the per-project backend log.",
          );
        await use();
      } finally {
        if (child.pid && child.exitCode === null) {
          if (process.platform === "win32")
            execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], {
              windowsHide: true,
              stdio: "ignore",
            });
          else child.kill("SIGTERM");
        }
        closeSync(log);
      }
    },
    { scope: "worker", auto: true, timeout: 60000 },
  ],
  page: async ({ page }, use) => {
    const violations: string[] = [];
    const errors: string[] = [];
    page.on("console", (message) => {
      if (message.text().toLowerCase().includes("content security policy"))
        violations.push(message.text());
    });
    page.on("pageerror", (error) => errors.push(error.message));
    await use(page);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
      "page must fit its viewport",
    ).toBe(true);
    expect(
      violations,
      "production CSP must work without inline stylesheet exceptions",
    ).toEqual([]);
    expect(
      errors,
      "browser must not raise uncaught application errors",
    ).toEqual([]);
  },
});
export { expect };
