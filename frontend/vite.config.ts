import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";
import { readFileSync } from "node:fs";

const target = process.env.API_PROXY_TARGET ?? "http://127.0.0.1:8000";
const proxy = { "/api": target, "/health": target };
const csp = /add_header Content-Security-Policy "([^"]+)"/.exec(
  readFileSync(new URL("./nginx.conf", import.meta.url), "utf8"),
)?.[1];
if (!csp) throw new Error("Missing static delivery CSP");

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    proxy,
  },
  preview: {
    host: "127.0.0.1",
    proxy,
    headers: { "Content-Security-Policy": csp },
  },
});
