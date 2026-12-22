import { spawn, execFileSync, type ChildProcess } from "node:child_process";
import { createRequire } from "node:module";
import { copyFileSync, existsSync, mkdirSync, openSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { homedir } from "node:os";
import { join, resolve } from "node:path";
import type { Browser, BrowserContext, Page } from "@playwright/test";
import type { App, Case, Hit, RunCtx } from "./types.ts";

export const HERE = resolve(import.meta.dirname, "..");
export const ROOT = resolve(HERE, "../..");
export const TMP = join(ROOT, "tmp/journeys-eval");
/** Clones come from the checkouts beside srcly's. */
const SOURCES = process.env.EVAL_SOURCES ?? join(homedir(), "Projects");
/** EVAL_SET=fields uses apps/<app>/fields/ for the map and cases, and results-fields/ for the runs. The app stays the same, unless the set exports its own. */
export const SET = process.env.EVAL_SET ?? "";
export const RESULTS = join(HERE, SET ? `results-${SET}` : "results");
export const repoOf = (app: App) => join(TMP, "repos", app.clone ?? app.name);

export function setup(app: App) {
  const to = repoOf(app);
  const sh = (cmd: string, cwd: string) => { console.log(`${app.name}$ ${cmd}`); execFileSync("sh", ["-c", cmd], { cwd, stdio: "inherit" }); };
  if (!existsSync(to)) { mkdirSync(join(TMP, "repos"), { recursive: true }); sh(`git clone -q --local --no-checkout '${join(SOURCES, app.source)}' '${to}'`, TMP); }
  sh(`git checkout -q --detach ${app.commit}`, to);
  for (const c of app.setup) sh(c, to);
}

export const VIEW = { width: 1280, height: 800 };

const { chromium } = createRequire(join(ROOT, "client/package.json"))("@playwright/test");

export async function loadApp(name: string): Promise<{ app: App; cases: Case[] }> {
  const m = await import(join(HERE, "apps", name, "cases.ts"));
  const set = SET ? await import(join(HERE, "apps", name, SET, "cases.ts")) : m;
  return { app: set.app ?? m.app, cases: set.cases };
}

export async function openPage(url: string): Promise<{ browser: Browser; context: BrowserContext; page: Page }> {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: VIEW, permissions: ["clipboard-read", "clipboard-write"] });
  const page = await context.newPage();
  await page.goto(url, { waitUntil: "load" });
  await settle(page);
  return { browser, context, page };
}

export async function settle(page: Page) {
  await page.waitForLoadState("networkidle", { timeout: 2500 }).catch(() => {});
  await page.waitForTimeout(350);
}

const freePort = () =>
  new Promise<number>((ok) => {
    const s = createServer().listen(0, "127.0.0.1", () => {
      const { port } = s.address() as { port: number };
      s.close(() => ok(port));
    });
  });

export const startOf = (c: Case, ctx: RunCtx) => (typeof c.start === "string" ? c.start : c.start(ctx));

export type Served = { base: string; ctx: RunCtx; stop: () => Promise<void> };

/** Start the app on its own port with its own data folder. */
export async function serve(app: App, run: string): Promise<Served> {
  const dir = join(TMP, "data", run);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  const ctx = { repo: repoOf(app), dir, port: await freePort() };
  await app.prepare?.(ctx);
  const s = app.serve(ctx);
  mkdirSync(join(TMP, "logs"), { recursive: true });
  const log = openSync(join(TMP, "logs", `${run}.log`), "w");
  // Its own process group, so stop() also ends the children a script runner starts.
  const child: ChildProcess = spawn(s.cmd, s.args, {
    cwd: s.cwd, env: { ...process.env, ...s.env }, stdio: ["ignore", log, log], detached: true,
  });
  let gone = false;
  child.on("exit", () => (gone = true));
  child.on("error", () => (gone = true));
  const stop = async () => {
    try { process.kill(-child.pid!, "SIGTERM"); } catch {}
    await new Promise((r) => setTimeout(r, 400));
    try { process.kill(-child.pid!, "SIGKILL"); } catch {}
    await app.cleanup?.(ctx);
    rmSync(dir, { recursive: true, force: true });
  };
  const base = `http://127.0.0.1:${ctx.port}`;
  for (let i = 0; i < 240; i++) {
    if (gone) break;
    const r = await fetch(base + app.health).catch(() => null);
    if (r && r.status < 500) return { base, ctx, stop };
    await new Promise((r) => setTimeout(r, 500));
  }
  const tail = readFileSync(join(TMP, "logs", `${run}.log`), "utf8").slice(-1500);
  await stop();
  throw new Error(`${app.name} did not start on ${base}\n${tail}`);
}

export type Act = {
  act: string; label?: string; x?: number; y?: number; text?: string; key?: string; editable?: boolean;
  url?: string; expect?: string; last?: string; hits?: number[]; ms?: number;
};

/** Which steps hold after this action. */
export async function stepsHit(page: Page, hits: Hit[], a: Act): Promise<number[]> {
  const out: number[] = [];
  for (const [i, h] of hits.entries()) {
    if (h.answer) continue;
    if (h.act && h.act !== a.act) continue;
    if (h.target && !h.target.test(a.label ?? "")) continue;
    if (h.key && !h.key.test(a.key ?? "")) continue;
    if (h.url && !h.url.test(page.url())) continue;
    if (h.js && !(await page.evaluate(h.js).catch(() => false))) continue;
    out.push(i);
  }
  return out;
}

/** srcly's own reading of the map's screens and moves. */
export function srclyMap(app: App): { surfaces: { id: string; title: string; global?: boolean; controls?: string[] }[]; transitions: { from: string; to: string; label: string }[] } {
  const rel = `docs/journeys/screens-${process.pid}.yaml`, file = join(repoOf(app), rel);
  mkdirSync(join(repoOf(app), "docs/journeys"), { recursive: true });
  copyFileSync(join(HERE, "apps", app.name, SET, "map.yaml"), file);
  try {
    const d = JSON.parse(execFileSync("uv", ["run", "-q", "srcly", "journeys", "show", repoOf(app), "--map", rel, "--format", "json"], { cwd: join(ROOT, "server"), encoding: "utf8", maxBuffer: 1 << 26, stdio: ["ignore", "pipe", "ignore"] }));
    return { surfaces: Array.isArray(d.surfaces) ? d.surfaces : Object.entries(d.surfaces).map(([id, s]: any) => ({ id, ...s })), transitions: d.transitions };
  } finally { rmSync(file, { force: true }); }
}

/** srcly's own reading of the map: steps with their p, and the path's odds. */
export function srclyPath(app: App, c: Case): { odds: number | null; steps: { do: string; at: string; p: number | null; why?: string; outcome?: string }[] } {
  // srcly reads only maps inside the repo, so the map is copied into the clone.
  const rel = "docs/journeys/eval.yaml";
  mkdirSync(join(repoOf(app), "docs/journeys"), { recursive: true });
  copyFileSync(join(HERE, "apps", app.name, SET, "map.yaml"), join(repoOf(app), rel));
  const out = execFileSync("uv", ["run", "-q", "srcly", "journeys", "show", repoOf(app), "--map", rel, "--scenario", c.scenario, "--format", "json"],
    { cwd: join(ROOT, "server"), encoding: "utf8", maxBuffer: 1 << 26, stdio: ["ignore", "pipe", "ignore"] });
  const d = JSON.parse(out);
  const steps = d.scenario?.paths?.[c.path]?.steps;
  const a = d.analysis.scenarios.find((s: any) => s.id === c.scenario)?.paths?.[c.path];
  if (!steps || !a) throw new Error(`${app.name}: no path ${c.path} in scenario ${c.scenario}`);
  return { odds: a.odds, steps };
}
