// Browser smoke for Data flow mode (`e2e/`): the real engine on
// engine/examples/solid-route, through the Python API and a Vite preview of the built client.
// `pnpm e2e` runs it; CI runs it as the `browser` job. Screenshots land in
// ../tmp/e2e (ignored), so a PR can attach them.
import { defineConfig, devices } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
// CI uses fixed ports. Locally each worktree runs on its own pair (its dev ports
// + 800, see scripts/dev-ports.sh), so e2e runs in two worktrees don't collide.
const [API_PORT, CLIENT_PORT] = process.env.CI
  ? [8765, 5199]
  : execFileSync("bash", [path.join(here, "../scripts/dev-ports.sh")], { encoding: "utf8" })
      .trim()
      .split(" ")
      .map((port) => Number(port) + 800);
// A cold analysis cache every run: the smoke must scan and trace from nothing, as CI does.
// Each worker loads this file again and inherits the runner's env, so it reuses the runner's folder:
// a spec that runs the CLI against the same server (`srcly describe --apply`) writes to that cache.
const cacheDir = process.env.SRCLY_E2E_CACHE_DIR ?? fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-cache-"));
process.env.SRCLY_E2E_CACHE_DIR = cacheDir;
// dataflow.spec.ts (about half the suite's time) runs on a server pair of its own, beside the other specs:
// its own engines and cache, so no other spec's engine evicts one of its engines mid-request (the
// registry keeps two alive). The specs that read the same example repos run after it, because its
// Stale sources test edits one of their files.
const [FLOW_API_PORT, FLOW_CLIENT_PORT] = [API_PORT + 50, CLIENT_PORT + 50];
const flowCacheDir = process.env.SRCLY_E2E_FLOW_CACHE_DIR ?? fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-flow-cache-"));
process.env.SRCLY_E2E_FLOW_CACHE_DIR = flowCacheDir;
const SHARED_ROOTS = ["symbols.spec.ts", "return-latency.spec.ts", "treemap.spec.ts", "scatter.spec.ts"];
const chrome = { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } };
// A production build, not the dev server: on a cold cache Vite finds new deps mid-test and reloads the page.
const preview = (dist: string, port: number) =>
  `pnpm exec vite build --outDir ../tmp/e2e/${dist} --emptyOutDir && pnpm exec vite preview --outDir ../tmp/e2e/${dist} --port ${port} --strictPort`;

export default defineConfig({
  testDir: "./e2e",
  outputDir: "../tmp/e2e/results",
  fullyParallel: false,
  workers: 2,
  retries: process.env.CI ? 1 : 0,
  timeout: 90_000,
  expect: { timeout: 30_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never", outputFolder: "../tmp/e2e/report" }]] : "list",
  use: {
    baseURL: `http://localhost:${CLIENT_PORT}`,
    trace: "retain-on-failure",
  },
  projects: [
    { name: "dataflow", testMatch: "dataflow.spec.ts", use: { ...chrome, baseURL: `http://localhost:${FLOW_CLIENT_PORT}` } },
    { name: "chromium", testIgnore: ["dataflow.spec.ts", ...SHARED_ROOTS], use: chrome },
    { name: "shared-roots", testMatch: SHARED_ROOTS, dependencies: ["dataflow"], use: chrome },
  ],
  webServer: [
    {
      command: `uv run --directory ../server uvicorn app.main:app --port ${API_PORT}`,
      url: `http://localhost:${API_PORT}/api/metrics/catalog`,
      cwd: here,
      env: { SRCLY_ENGINE_DEV: "1", SRCLY_CACHE_DIR: cacheDir },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: preview("dist", CLIENT_PORT),
      url: `http://localhost:${CLIENT_PORT}`,
      cwd: here,
      env: { SRCLY_API_PORT: String(API_PORT) },
      reuseExistingServer: false,
      timeout: 240_000,
    },
    {
      command: `uv run --directory ../server uvicorn app.main:app --port ${FLOW_API_PORT}`,
      url: `http://localhost:${FLOW_API_PORT}/api/metrics/catalog`,
      cwd: here,
      env: { SRCLY_ENGINE_DEV: "1", SRCLY_CACHE_DIR: flowCacheDir },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: preview("dist-flow", FLOW_CLIENT_PORT),
      url: `http://localhost:${FLOW_CLIENT_PORT}`,
      cwd: here,
      env: { SRCLY_API_PORT: String(FLOW_API_PORT) },
      reuseExistingServer: false,
      timeout: 240_000,
    },
  ],
});
