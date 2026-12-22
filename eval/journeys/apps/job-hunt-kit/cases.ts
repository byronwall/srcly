import { cpSync, mkdirSync, readFileSync, readdirSync, symlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import type { App, Case } from "../../harness/types.ts";

export const app: App = {
  name: "job-hunt-kit",
  source: "job-hunt-kit",
  commit: "6f4cbe83104e324e2e386261e49ef22f255532b1",
  setup: ["pnpm install --frozen-lockfile --prefer-offline", "pnpm build"],
  about: "Job Hunt is a web app that keeps your job search in one place: the jobs you found, the resumes you sent, and what you can say about your work. You are Sam Rivera, a software engineer.",
  told: [
    "It keeps every job you saved and where each one stands, from newly found to offer or turned down.",
    "It rates how well each job fits you, and it can leave out the bad fits.",
    "It can order the jobs by how well they fit, by pay and by other facts.",
    "It compares what a job asks for with what you can show, one demand at a time.",
    "It can record that you applied: the day, and the resume you sent.",
    "It keeps the text of each resume. Every line in it rests on a piece of your work that the app holds with its proof and its limits.",
    "It keeps what you prepared for each interview.",
  ],
  prepare: ({ repo, dir }) => {
    // Its own folder below the run's: the driver's cwd is ctx.dir. The same links as scripts/new-data-folder.sh makes.
    const data = join(dir, "search");
    cpSync(join(repo, "example"), data, { recursive: true });
    for (const d of [".agents", ".claude"]) { mkdirSync(join(data, d)); symlinkSync(join(repo, "skills"), join(data, d, "skills")); }
    // Mark every logo as missing, so the app asks no favicon service.
    mkdirSync(join(data, "cache/logos"), { recursive: true });
    for (const f of readdirSync(join(data, "companies"))) writeFileSync(join(data, "cache/logos", f.replace(/\.md$/, ".miss")), "");
  },
  serve: ({ repo, dir, port }) => ({
    cmd: process.execPath,
    args: [join(repo, ".output/server/index.mjs")],
    cwd: join(dir, "search"),
    env: { JH_ROOT: join(dir, "search"), PORT: String(port), HOST: "127.0.0.1", TYPESAFE_API_KEY: "" },
  }),
  health: "/api/store",
};

const nav = (page: Page, name: string) => page.locator(".rail nav a", { hasText: name }).click();
const row = (page: Page, text: string) => page.locator(".desk-list tbody tr", { hasText: text }).click();
const tab = (page: Page, name: string) => page.locator(".desk-head .tab", { hasText: name }).click();
/** The pane shows this posting, not the one before it. */
const shown = (page: Page, title: string) => page.locator(".detail-pane .doc:not(.stale) h1", { hasText: title }).waitFor();

const SENT = "postings/copperleaf-labs/senior-product-engineer-cli-dashboard.md";

export const cases: Case[] = [
  {
    id: "interview-opening",
    start: "/",
    goal: "You have a technical interview with Harborline Health, and you already got ready for it. Remind yourself: which piece of your work did you plan to talk about first, and what result, in numbers, goes with it?",
    scenario: "interview_opening",
    path: 0,
    hits: [
      { url: /\/research\/2026-12-15-interview-harborline-technical/ },
      { answer: /dashboard/i },
    ],
    oracle: ({ answer }) => /dashboard/i.test(answer) && /\b(30|thirty)\b/i.test(answer) && /\b(8|eight)\b/i.test(answer),
    golden: async (page) => {
      await page.locator(".hl-item", { hasText: "Harborline" }).getByRole("link", { name: "prep", exact: true }).click();
      const li = page.locator(".report li", { hasText: "Lead the project story" });
      return (await li.innerText()).trim();
    },
    tests: "The easy job: one link and one line to read. The link is a small word more than one screen down, and srcly takes only 0.10 off for that.",
  },
  {
    id: "record-sent",
    start: "/",
    goal: "On December 18, 2026 you sent your application to Copperleaf Labs for the dashboard and CLI job, with the resume you had written for it. Get that on record, with the right day and the resume you sent.",
    scenario: "record_sent",
    path: 0,
    hits: [
      { url: /\/postings/ },
      { url: /status=shortlist/ },
      { url: /sel=[^&]*senior-product-engineer-cli-dashboard/ },
      { js: "!!document.querySelector('.ap-form')" },
      { js: "document.querySelector('.ap-form input[type=date]')?.value === '2026-12-18'" },
      { js: "/Applied Dec 18/.test(document.querySelector('.ap-line')?.textContent ?? '')" },
    ],
    oracle: ({ ctx }) => {
      const head = readFileSync(join(ctx.dir, "search", SENT), "utf8").split("\n---\n")[0];
      return /^status: applied$/m.test(head) && /^applied: ["']?2026-12-18["']?$/m.test(head)
        && /^resume: ["']?resumes\/2026-12-14-copperleaf-labs-senior-product-engineer-cli\.md["']?$/m.test(head);
    },
    golden: async (page) => {
      await nav(page, "Postings");
      await tab(page, "Shortlist");
      await row(page, "Dashboard and CLI");
      await shown(page, "Dashboard and CLI");
      await page.waitForTimeout(300);
      await page.getByRole("button", { name: "Mark applied…" }).click();
      await page.waitForTimeout(300);
      await page.locator(".ap-form input[type=date]").fill("2026-12-18");
      await page.waitForTimeout(300);
      await page.locator(".ap-form").getByRole("button", { name: "Save" }).click();
      await page.locator(".ap-line", { hasText: "Applied Dec 18" }).waitFor();
      return "Recorded as sent on December 18 with its resume.";
    },
    tests: "A job that writes a file. Two controls record it, and the stage menu does it wrong with no warning: today's date and no resume. srcly has no figure for a step that seems done and is not.",
  },
  {
    id: "resume-proof",
    start: "/",
    goal: "The resume you sent to Lumen Ledger has a line about other teams taking up something you built. In the interview they may ask how you know that number. Find out what record the number comes from, and which part of that work somebody else did.",
    scenario: "resume_proof",
    path: 0,
    hits: [
      { url: /\/resumes/ },
      { url: /\/resumes.*sel=[^&]*2026-12-02-lumen-ledger/ },
      { url: /\/claims/ },
      { url: /\/claims.*focus=ACME-03/ },
      { answer: /adoption tracker/i },
    ],
    oracle: ({ answer }) => /adoption[- ]track/i.test(answer) && /token|design(er| lead)/i.test(answer),
    golden: async (page) => {
      await nav(page, "Resumes");
      await page.locator(".list-pane .row-btn", { hasText: "Lumen Ledger" }).click();
      const line = page.locator("#rs-text li", { hasText: "four product teams" });
      const code = (await line.innerText()).match(/\[(\w+-\d+)\]/)![1];
      await page.waitForTimeout(300);
      await nav(page, "Claims");
      await page.waitForTimeout(300);
      await page.locator(`[data-claim="${code}"]`).click();
      await page.locator(".inspector h1", { hasText: "Shared chart component library" }).waitFor();
      return (await page.locator("#cl-facts").innerText()).trim();
    },
    tests: "A trail that breaks: the resume prints a claim code that is not a link, and search does not find the code. The map shows a normal click to Claims.",
  },
  {
    id: "best-paid",
    start: "/",
    goal: "Look back over every job you ever saved, whatever came of it. Which single one could pay the most, and why did you not go for it?",
    scenario: "best_paid",
    path: 0,
    hits: [
      { url: /\/postings/ },
      { url: /status=all/ },
      { js: "location.pathname === '/postings' && (/(^|[?&])poor=1/.test(location.search) || /[?&]fit=(all|[^&]*poor)/.test(location.search))" },
      { url: /sort=pay/ },
      { url: /sel=[^&]*principal-engineer-platform/ },
      { answer: /on[- ]?call|24\/7/i },
    ],
    oracle: ({ answer }) => /tidewater|principal engineer/i.test(answer) && /on[- ]?call|24\/7|principal[- ](level|scope)|scope|too senior|target focus/i.test(answer),
    golden: async (page) => {
      await nav(page, "Postings");
      await tab(page, "All");
      await page.waitForTimeout(300);
      await page.locator(".fit-toggles button", { hasText: "Poor" }).click();
      await page.waitForTimeout(300);
      await page.locator(".desk-list th", { hasText: "Base" }).click();
      await page.waitForTimeout(300);
      await page.locator(".desk-list tbody tr[data-path]").first().click();
      await shown(page, "Principal Engineer, Platform");
      return `${await page.locator(".detail-pane h1").innerText()}: ${await page.locator(".co-fitwhy").innerText()}`;
    },
    tests: "The hard job, with a control that gives no sign (a header that sorts) and a filter that hides the answer under a tab named All. The likely failure is a sure wrong answer, not a stop. A person can also skip the sort and read the pay column, so 0.4 may be far too low for it.",
  },
  {
    id: "strongest-pick",
    start: "/",
    goal: "You set a few jobs aside to apply to and have not applied to them yet. You have time for one tonight. Which one matches you best, going by what each job asks for? And the second-best one: what does it ask for that you cannot show?",
    scenario: "strongest_pick",
    path: 0,
    hits: [
      { url: /\/postings/ },
      { url: /status=shortlist/ },
      { answer: /copperleaf/i },
      { url: /sel=[^&]*northwind-analytics%2Fsenior-product-engineer|sel=[^&]*northwind-analytics\/senior-product-engineer/ },
      { answer: /million|large[- ]scale|users/i },
    ],
    oracle: ({ answer }) => /copperleaf/i.test(answer) && /northwind/i.test(answer) && /millions? of users|million|large[- ]scale/i.test(answer),
    golden: async (page) => {
      await nav(page, "Postings");
      await tab(page, "Shortlist");
      await page.waitForTimeout(300);
      const best = await page.locator(".desk-list tbody tr[data-path]").first().innerText();
      await row(page, "Northwind Analytics");
      await shown(page, "Senior Product Engineer, Reporting");
      const gap = await page.locator("#po-reqs .po-row").first().innerText();
      return `Best: ${best}. Second: Northwind Analytics, ${gap}`;
    },
    tests: "A judgment over a ranked list, then a gap in the runner-up. The home page points to a third job first, the weakest one, as ready to apply for.",
  },
];
