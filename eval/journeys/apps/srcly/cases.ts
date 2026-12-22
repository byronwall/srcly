import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import type { App, Case, RunCtx } from "../../harness/types.ts";

const shop = (ctx: RunCtx) => join(ctx.dir, "lantern-shop");

export const app: App = {
  name: "srcly",
  source: "srcly",
  commit: "197bb4c449cd2303475536c4f49497f27c5864a2",
  // The engine binds TypeScript names. Without it, the symbol index misses each call inside a template string.
  setup: ["cd client && pnpm install --frozen-lockfile && pnpm build", "cd engine && pnpm install --frozen-lockfile && pnpm bundle", "cd server && uv sync --locked"],
  about: "Srcly is a web app that reads a code repository and shows how big, tangled and connected its files and functions are. A small shop's repository is open in it.",
  told: [
    "It can put files in order from the most complicated down, and it knows which function makes a file complicated.",
    "It can show the code of any file or function.",
    "It knows, for each function, what uses it and what it uses.",
    "It can read written walkthroughs of what an app's users do, with an estimate of how many people get through each one.",
    "You can leave a file out of the map.",
    "You can choose which measures it always lists when you look at a file, and it remembers them.",
  ],
  prepare(ctx) {
    const dir = shop(ctx);
    cpSync(join(import.meta.dirname, "shop"), dir, { recursive: true });
    // One table that is far bigger than all the other files together.
    const rows = Array.from({ length: 1400 }, (_, i) => `  { zone: "Z${1000 + i}", grams: ${(i % 40) * 250 + 250}, price: ${((i * 37) % 900) / 10 + 4} },`);
    mkdirSync(join(dir, "src/data"));
    writeFileSync(join(dir, "src/data/country-rates.ts"), `export const COUNTRY_RATES = [\n${rows.join("\n")}\n];\n`);
    // Fixed author, dates and settings, so that each run scans the same commit.
    const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith("GIT_")));
    const git = (...args: string[]) => execFileSync("git", args, {
      cwd: dir, stdio: "ignore",
      env: { ...env, GIT_CONFIG_GLOBAL: "/dev/null", GIT_CONFIG_SYSTEM: "/dev/null", GIT_AUTHOR_NAME: "Ada Reed", GIT_AUTHOR_EMAIL: "ada@example.com", GIT_COMMITTER_NAME: "Ada Reed", GIT_COMMITTER_EMAIL: "ada@example.com", GIT_AUTHOR_DATE: "2026-03-02T10:00:00Z", GIT_COMMITTER_DATE: "2026-03-02T10:00:00Z" },
    });
    git("init", "-q", "-b", "main");
    git("add", ".");
    git("commit", "-q", "-m", "Lantern Shop");
  },
  serve: (ctx) => ({
    cmd: join(ctx.repo, "server/.venv/bin/srcly"),
    args: [shop(ctx), "--port", String(ctx.port), "--no-open"],
    cwd: join(ctx.repo, "server"),
    // The scan cache goes in the run's folder. The background data-flow check would start Node for nothing.
    env: { SRCLY_CACHE_DIR: join(ctx.dir, "cache"), SRCLY_DATAFLOW_AUTO: "0" },
  }),
  health: "/api-status",
};

const start = (ctx: RunCtx) => `/?repo=${encodeURIComponent(shop(ctx))}`;
const ready = (page: Page) => page.locator('[data-scan-state="ready"] [data-treemap-legend]').waitFor({ timeout: 60_000 });
const tab = (page: Page, name: string) => page.getByRole("tab", { name });
const row = (page: Page, end: string) => page.locator(`[data-explorer-path$="${end}"]`);
const CALLERS = ["cartSummary", "buildInvoice", "refundNotice", "shelfTag"];

export const cases: Case[] = [
  {
    id: "find_worst_function",
    start,
    goal: "You are new to this code and were asked to start cleaning up where it is most tangled. Find the most complicated file and the function in it that makes it so. Get that function's code on the screen and read it. Tell me the file, the function, and which carrier it returns when none of its conditions match.",
    scenario: "find_worst_function",
    path: 0,
    hits: [
      { js: `[...document.querySelectorAll('[role=tab][aria-selected=true]')].some((t) => t.textContent.includes('Hot Spots'))` },
      { answer: /carriers(\.ts)?/i },
      { url: /[?&]code=[^&]*carriers\.ts/ },
      { answer: /bluefin/i },
    ],
    oracle: ({ page, answer }) => /[?&]code=[^&]*carriers\.ts/.test(page.url()) && /carriers/i.test(answer) && /chooseCarrier/i.test(answer) && /bluefin/i.test(answer),
    golden: async (page) => {
      await ready(page);
      await tab(page, "Hot Spots").click();
      const top = page.locator("[data-hotspot-path]").first();
      const file = (await top.getAttribute("data-hotspot-path"))!.split("/").pop();
      const link = top.getByRole("button", { name: /^in / });
      const fn = (await link.innerText()).replace(/^in\s+/, "").split(/[\s·]/)[0];
      await link.click();
      const last = page.getByText('return "bluefin-freight"');
      await last.first().waitFor();
      return `${file}, ${fn}, returns ${(await last.first().innerText()).match(/bluefin-freight/)![0]}`;
    },
    tests: "The scenario whose odds were written before this eval. Is the small 'in <function>' link as hard as 0.6, and is the Hot Spots tab as easy as 0.8?",
  },
  {
    id: "find_callers",
    start,
    goal: "You are about to change what the function formatMoney takes, so each function that calls it must change too. Tell me the names of all the functions that call it. Leave out any that only mention it.",
    scenario: "find_callers",
    path: 0,
    hits: [
      { js: `[...document.querySelectorAll('input[type=search]')].some((i) => /^(Filter files|Filter hot spots)$/.test(i.getAttribute('aria-label')) && /money/i.test(i.value))` },
      { url: /[?&]sel=[^&]*money\.ts[^&]*formatMoney/ },
      { url: /[?&]symbols=[^&]*formatMoney/ },
      { answer: /(?=[\s\S]*cartSummary)(?=[\s\S]*buildInvoice)(?=[\s\S]*refundNotice)(?=[\s\S]*shelfTag)/i },
    ],
    oracle: ({ answer }) => CALLERS.every((n) => new RegExp(n, "i").test(answer)) && !/shortDate|daysBetween|cartTotal|stockLabel|invoiceHeading|refundAllowed/i.test(answer),
    golden: async (page) => {
      await ready(page);
      await page.getByRole("searchbox", { name: "Filter files" }).fill("formatMoney");
      await row(page, "formatMoney").click();
      await page.getByRole("button", { name: "References", exact: true }).click();
      const refs = page.locator("[data-symbol-inspector] [data-ref-row]");
      await refs.first().waitFor({ timeout: 60_000 });
      const ids = await refs.evaluateAll((els) => els.map((e) => e.getAttribute("data-ref-row")!));
      return CALLERS.filter((n) => ids.some((id) => id.endsWith(`#${n}`))).join(", ");
    },
    tests: "Is the unlabelled References icon the hard step (0.65), or do people never select the function and go to Graph and Symbols instead?",
  },
  {
    id: "hardest_job",
    start,
    goal: "You look after this shop's website. The team wrote down the jobs that customers come to do, step by step, with a guess of how many get through. Find the job that customers are least likely to finish. Tell me which job it is, how likely they are to finish it, and at which page most of them give up.",
    scenario: "hardest_job",
    path: 0,
    hits: [
      { url: /[?&]view=journeys/ },
      { answer: /gift/i },
      { answer: /returns form/i },
    ],
    oracle: ({ answer }) => /gift/i.test(answer) && /\b1[78](\.\d+)?\s*(%|percent|in 100|of 100)/i.test(answer) && /returns form/i.test(answer),
    golden: async (page) => {
      await ready(page);
      await page.getByRole("radio", { name: "Journeys" }).click();
      const rows = page.locator("[data-journey-score-row]");
      await rows.first().waitFor();
      const all = await rows.evaluateAll((els) => els.map((e) => (e as HTMLElement).innerText.replace(/\s+/g, " ")));
      return all.sort((a, b) => Number(a.match(/(\d+)%/)![1]) - Number(b.match(/(\d+)%/)![1]))[0];
    },
    tests: "The case expected to be easy, and a judgment about what is on screen: does a table that is not sorted by odds still give the right row?",
  },
  {
    id: "hide_file",
    start,
    goal: "The picture of this code is nearly all one file, country-rates.ts, which is only a table of numbers. Take that file out of the picture so that you can see the others at a useful size. Every other file must stay in the picture.",
    scenario: "hide_file",
    path: 0,
    hits: [
      { js: `[...document.querySelectorAll('[data-explorer-path$="country-rates.ts"] button[aria-label^="Hide"]')].some((b) => b.offsetParent)` },
      { js: `[...document.querySelectorAll('button')].some((b) => /^Filters · /.test(b.innerText.trim()))` },
    ],
    // Either way of leaving it out counts: the file's own exclusion, or a line limit that only this file is over.
    oracle: async ({ page }) => {
      const url = new URL(page.url());
      if (url.searchParams.get("at") || (url.searchParams.get("view") ?? "treemap") !== "treemap" || url.searchParams.get("code")) return false;
      if (await page.locator('input[aria-label^="Filter "]').first().inputValue()) return false;
      const menu = page.getByRole("button", { name: /^Filters · / });
      if (!(await menu.count())) return false;
      const limit = page.getByLabel("Exclude Large Files");
      if (!(await limit.isVisible())) await menu.click();
      await limit.waitFor({ timeout: 5000 });
      const out = await page.getByRole("button", { name: "Remove exclusion" }).evaluateAll((els) => els.map((e) => e.previousElementSibling!.getAttribute("title")!));
      const max = (await limit.isChecked()) ? Number(await page.getByRole("spinbutton").inputValue()) : null;
      // The menu's count also holds file types, which would take other files out.
      if (Number((await menu.innerText()).match(/\d+/)![0]) !== out.length + (max === null ? 0 : 1)) return false;
      if (out.some((p) => !/\/src\/data(\/country-rates\.ts)?$/.test(p))) return false;
      // The next biggest file has 71 lines.
      return max === null ? out.length > 0 : max >= 71 && (max < 1402 || out.length > 0);
    },
    golden: async (page) => {
      await ready(page);
      // The button shows only over the name, not over the numbers of the same row.
      await row(page, "country-rates.ts").getByText("country-rates.ts").hover();
      await page.waitForTimeout(400);
      await page.getByRole("button", { name: "Hide country-rates.ts from treemap" }).click();
      return "";
    },
    tests: "A control that the screen shows only on hover. Clicking the row also leaves the mouse on it, so 0.4 may be too low.",
  },
  {
    id: "keep_metric",
    start,
    goal: "When you look at a file here, you get a short list of facts about it. You care most about how deeply nested the code is, and that is not in the list. Make it part of that list for every file, so that it is still there when you come back tomorrow.",
    scenario: "keep_metric",
    path: 0,
    hits: [
      { js: `!!document.querySelector('[role=listbox] [data-pin-metric]')` },
      { js: `(JSON.parse(localStorage.getItem('srcly.pinnedMetrics') || '[]')).includes('max_nesting_depth')` },
    ],
    oracle: async ({ page }) => {
      const kept = await page.evaluate(() => JSON.parse(localStorage.getItem("srcly.pinnedMetrics") ?? "[]") as string[]);
      return kept.includes("max_nesting_depth");
    },
    golden: async (page) => {
      await ready(page);
      await page.locator("[data-treemap-legend]").getByRole("button", { name: /^Color/ }).click();
      await page.locator('[data-pin-metric="max_nesting_depth"]').click();
      return "";
    },
    tests: "Saved data. The setting for a file's summary lives in a menu about color, and two nearby controls (the metric itself, Choose columns) look right but do not last.",
  },
];
