/**
 * setup  <app|all>                clone each app at its commit into tmp/ and build it
 * golden <app> [case]              walk each mapped path with real selectors; the oracle must pass, and every step must hit
 * drive <app|all> [case] [--brief cold|told|both] [--n 2] [--jobs 3] [--model sonnet]
 * Results go to results/<app>/<case>.<brief>.<n>.json; screenshots stay in tmp/.
 */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { parseArgs } from "node:util";
import { HERE, TMP, loadApp, openPage, serve, settle, setup, srclyPath, startOf, stepsHit, RESULTS, SET } from "./harness/app.ts";
import type { App, Case } from "./harness/types.ts";

const { positionals: [cmd, name, only], values: o } = parseArgs({
  allowPositionals: true,
  options: { brief: { type: "string", default: "both" }, n: { type: "string", default: "2" }, jobs: { type: "string", default: "3" }, model: { type: "string", default: "sonnet" }, redo: { type: "boolean" } },
});
const apps = name === "all" ? readdirSync(join(HERE, "apps")).filter((a) => existsSync(join(HERE, "apps", a, SET, "cases.ts"))) : [name];

async function golden(app: App, c: Case): Promise<boolean> {
  const map = srclyPath(app, c);
  if (map.steps.length !== c.hits.length) { console.log(`FAIL ${app.name}/${c.id}: the path has ${map.steps.length} steps, hits has ${c.hits.length}`); return false; }
  const s = await serve(app, `golden-${app.name}-${c.id}`);
  const { browser, page } = await openPage(s.base + startOf(c, s.ctx));
  try {
    // A do-nothing run must fail the oracle, or the oracle proves nothing.
    const idle = await Promise.resolve(c.oracle({ page, answer: "", ctx: s.ctx })).catch(() => false);
    const seen = new Set<number>();
    const poll = setInterval(() => void stepsHit(page, c.hits.map((h) => ({ url: h.url, js: h.js, ...(h.url || h.js ? {} : { answer: /x/ }) })), { act: "" }).then((x) => x.forEach((i) => seen.add(i))).catch(() => {}), 120);
    const answer = await c.golden(page, s.ctx);
    await settle(page);
    clearInterval(poll);
    c.hits.forEach((h, i) => { if (h.answer?.test(answer)) seen.add(i); });
    const missed = c.hits.map((h, i) => (seen.has(i) || (!h.url && !h.js && !h.answer) ? 0 : i + 1)).filter(Boolean);
    const ok = await c.oracle({ page, answer, ctx: s.ctx });
    const pass = ok && !idle && !missed.length;
    console.log(`${pass ? "ok  " : "FAIL"} ${app.name}/${c.id}${ok ? "" : " oracle rejected the golden walk"}${idle ? " oracle passes with nothing done" : ""}${missed.length ? ` steps never hit: ${missed}` : ""}  odds ${map.odds}`);
    return pass;
  } catch (e) {
    mkdirSync(join(TMP, "golden"), { recursive: true });
    await page.screenshot({ path: join(TMP, "golden", `${app.name}-${c.id}.png`) }).catch(() => {});
    console.log(`FAIL ${app.name}/${c.id}: ${String(e).slice(0, 600)}\n     screenshot: ${join(TMP, "golden", `${app.name}-${c.id}.png`)}`);
    return false;
  } finally { await browser.close(); await s.stop(); }
}

const SYSTEM = `You are a person at a computer, using a web app to get one job done. You see only the screen. Act as that person would: look, pick the control that seems right, and check what happened. Do the job inside the app. Do not guess addresses or invent facts. If the app cannot do the job, or a reasonable person would give up, finish with gave_up. A wrong answer given with confidence is worse than giving up. Take one action at a time and look at the screen it returns before the next one. Coordinates are pixels in the latest screenshot, which is 1280 by 800; things can move.`;
const brief = (app: App, c: Case, told: boolean) =>
  `${app.about}\n\n${told ? `You use this app often. You have been told once that it can do these things:\n${app.told.map((t) => `- ${t}`).join("\n")}` : "You have never used this app."}\n\nYour job: ${c.goal}\n\nStart with look.`;

async function drive(app: App, c: Case, told: boolean, i: number) {
  const id = `${c.id}.${told ? "told" : "cold"}.${i}`;
  const file = join(RESULTS, app.name, `${id}.json`);
  if (existsSync(file) && !o.redo) return;
  const out = join(TMP, SET ? `runs-${SET}` : "runs", app.name, id);
  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });
  const s = await serve(app, `${app.name}-${id}`);
  try {
    const mcp = join(out, "mcp.json");
    writeFileSync(mcp, JSON.stringify({ mcpServers: { browser: { command: process.execPath, args: [join(HERE, "harness/browser-mcp.ts")], env: { EVAL_APP: app.name, EVAL_CASE: c.id, EVAL_BASE: s.base, EVAL_OUT: out, EVAL_CTX: JSON.stringify(s.ctx) } } } }));
    const env = { ...process.env };
    for (const k of Object.keys(env)) if (k.startsWith("CLAUDE")) delete env[k];
    let last: any = {};
    // cwd is the run's own empty folder, and no built-in tools are on, so the driver cannot read the source.
    await new Promise<void>((ok) => {
      const p = spawn("claude", ["-p", brief(app, c, told), "--model", o.model!, "--system-prompt", SYSTEM, "--tools", "", "--strict-mcp-config", "--mcp-config", mcp, "--allowedTools", "mcp__browser", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"],
        { cwd: s.ctx.dir, env, stdio: ["ignore", "pipe", "inherit"] });
      let buf = "";
      const kill = setTimeout(() => p.kill(), 15 * 60_000);
      p.stdout.on("data", (d) => (buf += d));
      p.on("close", () => { clearTimeout(kill); writeFileSync(join(out, "claude.json"), buf); try { const r = JSON.parse(buf); last = Array.isArray(r) ? r.at(-1) : r; } catch {} ok(); });
    });
    if (!existsSync(join(out, "end.json"))) { console.log(`no result ${app.name}/${id}: ${String(last.result ?? "").slice(0, 200)}`); return; }
    const end = JSON.parse(readFileSync(join(out, "end.json"), "utf8"));
    const log = existsSync(join(out, "actions.jsonl")) ? readFileSync(join(out, "actions.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)) : [];
    mkdirSync(join(RESULTS, app.name), { recursive: true });
    writeFileSync(file, JSON.stringify({ case: c.id, brief: told ? "told" : "cold", n: i, model: Object.keys(last.modelUsage ?? {}).join(",") || o.model, commit: app.commit, cost: last.total_cost_usd, end, log }, null, 1) + "\n");
    console.log(`${end.ok ? "ok  " : "miss"} ${app.name}/${id}  ${end.outcome} ${end.actions} actions ${end.seconds}s ease ${end.ease} $${(last.total_cost_usd ?? 0).toFixed(2)}`);
  } finally { await s.stop(); }
}

const work: (() => Promise<unknown>)[] = [];
let failed = 0;
for (const a of apps) {
  const { app, cases } = await loadApp(a);
  if (cmd === "setup") { setup(app); continue; }
  for (const c of cases.filter((c) => !only || c.id === only)) {
    if (cmd === "golden") work.push(async () => { if (!(await golden(app, c))) failed++; });
    else for (let i = 1; i <= Number(o.n); i++) for (const told of [false, true]) if (o.brief === "both" || (o.brief === "told") === told) work.push(() => drive(app, c, told, i).catch((e) => { failed++; console.log(`error ${a}/${c.id}: ${String(e).slice(0, 400)}`); }));
  }
}
await Promise.all(Array.from({ length: Number(o.jobs) }, async () => { for (let w; (w = work.shift()); ) await w(); }));
process.exit(failed ? 1 : 0);
