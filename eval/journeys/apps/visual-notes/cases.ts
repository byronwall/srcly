import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import type { App, Case, RunCtx } from "../../harness/types.ts";

const HERE = import.meta.dirname;
const PG = "postgresql://postgres:postgres@localhost:5432";
// Every database this eval makes has this prefix. It never opens another one.
const PREFIX = "visual_notes_audit_journeys_";
const TEMPLATE = `${PREFIX}template`;
const dbOf = (ctx: RunCtx) => `${PREFIX}r${ctx.port}`;
const pg = (cmd: string, ...args: string[]) =>
  execFileSync(cmd, ["-h", "localhost", "-U", "postgres", ...args], { env: { ...process.env, PGPASSWORD: "postgres" }, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
const sql = (ctx: RunCtx, q: string) => pg("psql", "-d", dbOf(ctx), "-AtX", "-v", "ON_ERROR_STOP=1", "-c", q);

/** No vendor key reaches the app, whatever the parent shell holds. */
const OFFLINE = { OPENAI_API_KEY: "", GROQ_API_KEY: "", TYPESAFE_API_KEY: "", CLEANUP_DECIDER: "off", MCP_CONNECTOR_ENABLED: "false" };
const seedEnv = `DATABASE_URL=${PG}/${TEMPLATE} AUTH_SECRET=seed MAGIC_PASSWORD=seed OPENAI_API_KEY= CLEANUP_DECIDER=off`;
const pgSh = "PGPASSWORD=postgres";

export const app: App = {
  name: "visual-notes",
  source: "visual-notes",
  commit: "da2bedf3df4c9a805b4ccc6b4b9e21da2eb12ea4",
  setup: [
    "cd app && corepack pnpm install --frozen-lockfile --prefer-offline",
    // The parts of `pnpm build` that the server needs. The script itself calls a bare pnpm, which can be another version.
    "cd app && corepack pnpm exec panda codegen && NODE_OPTIONS=--max-old-space-size=8192 corepack pnpm exec vite build",
    `${pgSh} dropdb -h localhost -U postgres --if-exists --force ${TEMPLATE} && ${pgSh} createdb -h localhost -U postgres ${TEMPLATE}`,
    `cd app && ${seedEnv} corepack pnpm exec prisma migrate deploy`,
    // vite-node exits 0 when a module throws, so the last line is checked too.
    `cd app && ${seedEnv} corepack pnpm exec vite-node --config vitest.config.ts '${join(HERE, "seed.ts")}' | tee /dev/stderr | grep -q '^seeded '`,
  ],
  about: "Visual Notes is where you keep your own notes and your to-do list.",
  told: [
    "It can look through the text of your notes, not only their titles.",
    "It can file several notes in one go.",
    "A thing to do can have a day it is due.",
    "It keeps track of which notes link to each other.",
    "When an assistant changes a note, the text from before is kept and can come back.",
  ],
  prepare(ctx) {
    pg("dropdb", "--if-exists", "--force", dbOf(ctx));
    pg("createdb", "-T", TEMPLATE, dbOf(ctx));
  },
  serve: (ctx) => ({
    cmd: process.execPath,
    args: ["--import", join(HERE, "signin.mjs"), join(ctx.repo, "app/.output/server/index.mjs")],
    cwd: ctx.dir,
    env: {
      ...OFFLINE, NODE_ENV: "production", HOST: "127.0.0.1", PORT: String(ctx.port), DATABASE_URL: `${PG}/${dbOf(ctx)}`,
      AUTH_SECRET: randomBytes(24).toString("hex"), MAGIC_PASSWORD: randomBytes(12).toString("hex"),
    },
  }),
  health: "/api/version",
  cleanup(ctx) { pg("dropdb", "--if-exists", "--force", dbOf(ctx)); },
};

const FOUR = ["jn-tiles", "jn-worktop", "jn-fan", "jn-paint"];
const shows = (sel: string) => `[...document.querySelectorAll(${JSON.stringify(sel)})].some((e) => e.getClientRects().length > 0)`;
/** A search has text in it, and a result for the note is on the page: the list's own search or the palette. */
const found = (id: string) => `[...document.querySelectorAll('input')].some((i) => /search/i.test(i.getAttribute('aria-label') || '') && i.value.trim()) && ${shows(`main li[data-doc-id="${id}"], [role=listbox] a[href="/docs/${id}"]`)}`;
const inView = (find: string) => `(() => { const e = ${find}; if (!e) return false; const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; })()`;
const search = async (page: Page, words: string, id: string) => {
  await page.getByRole("searchbox", { name: "Search notes" }).fill(words);
  await page.locator(`main li[data-doc-id="${id}"] .dr-title-link`).waitFor();
  await page.waitForTimeout(600); // golden samples the hits every 120 ms, and a busy machine is slower
};
const open = async (page: Page, id: string) => {
  await page.locator(`main li[data-doc-id="${id}"] .dr-title-link`).click();
  await page.waitForURL(`**/docs/${id}`);
};

export const cases: Case[] = [
  {
    id: "find-by-content",
    start: "/",
    goal: "Last winter the heating in your house went cold, and you wrote down what the repair man told you. You no longer know what you called that note. What pressure did he say to keep it at? Answer with the number.",
    scenario: "find_by_content",
    path: 0,
    hits: [{ js: found("jn-house-log") }, { url: /\/docs\/jn-house-log/ }, { answer: /\b1[.,]4\b/ }],
    oracle: ({ answer }) => /\b1[.,]4\b/.test(answer),
    async golden(page) {
      await search(page, "heating", "jn-house-log");
      await open(page, "jn-house-log");
      const text = await page.locator(".ProseMirror").innerText();
      return text.match(/kept at ([\d.]+ bar)/)![1];
    },
    tests: "The easy case: a visible search box, a snippet and one stated value. Three steps at 0.95 or more should hold.",
  },
  {
    id: "file-four-notes",
    start: "/",
    goal: "You wrote four notes about redoing the kitchen and never filed them: the tile samples, the worktop quote, the extractor fan and the paint for the cupboards. File all four in the same place as your other kitchen notes.",
    scenario: "file_four_notes",
    path: 0,
    hits: [
      { js: `${JSON.stringify(FOUR)}.every((id) => document.querySelector('main li[data-doc-id="' + id + '"]')) && [...document.querySelectorAll('main input[type=search]')].some((i) => i.value.trim())` },
      { js: `!!document.querySelector('main li[data-doc-id][data-selected]')` },
      // The flag lets step 6 tell "applied" from "never selected".
      { js: `${JSON.stringify(FOUR)}.every((id) => document.querySelector('main li[data-doc-id="' + id + '"][data-selected]')) && (window.__four = true)` },
      { js: shows("[role=dialog] [data-path-segment-input]") },
      { js: `[...document.querySelectorAll('[role=dialog] [data-path-segment-input]')].some((i) => [...[...i.parentElement.querySelectorAll('button')].map((b) => b.title), i.value].filter(Boolean).join('.').replace(/\\.$/, '') === 'home.kitchen')` },
      { js: `!!window.__four && !document.querySelector('main li[data-selected]') && !document.querySelector('[role=dialog] [data-path-segment-input]') && ${JSON.stringify(FOUR)}.every((id) => document.querySelector('main li[data-doc-id="' + id + '"] .dr-path')?.textContent.trim() === 'home.kitchen')` },
    ],
    // All four moved, and nothing else did.
    oracle: ({ ctx }) => sql(ctx, `SELECT string_agg(id, ',' ORDER BY id) FROM "Doc" WHERE path = 'home.kitchen'`) === [...FOUR, "jn-kitchen-budget", "jn-kitchen-plan", "jn-kitchen-sockets"].sort().join(","),
    async golden(page) {
      await search(page, "kitchen", FOUR[0]);
      for (const id of FOUR) {
        const row = page.locator(`main li[data-doc-id="${id}"]`);
        await row.hover();
        await row.locator(".dr-check label").click();
        await page.locator(`main li[data-doc-id="${id}"][data-selected]`).waitFor();
        await page.waitForTimeout(250);
      }
      await page.getByRole("button", { name: "Set path" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.locator("[data-path-segment-input]").click();
      await dialog.getByTitle(/^home \(/).click();
      await dialog.getByTitle(/^kitchen \(/).click();
      await page.waitForTimeout(400);
      await dialog.getByRole("button", { name: "Apply to 4 items" }).click();
      await dialog.waitFor({ state: "hidden" });
      await page.waitForTimeout(800);
      return "All four are in home.kitchen.";
    },
    tests: "A control that shows only on hover, never told: is 0.4 right when a slower way (open each note) is in plain view?",
  },
  {
    id: "add-dated-task",
    start: "/",
    goal: "You must renew your passport by March 14, 2031. Put that on your to-do list so that it is due on that day.",
    scenario: "add_dated_task",
    path: 0,
    hits: [
      { url: /\/tasks/ },
      { js: `/Mar 14/.test(document.querySelector('[data-testid=task-quick-add-preview]')?.textContent || '')` },
      { js: `[...document.querySelectorAll('[role=treeitem]')].some((r) => /passport/i.test(r.textContent) && /Mar 14, 2031/.test(r.querySelector('[data-testid^=task-due-]')?.title || ''))` },
    ],
    // One task, the right day, and no leftover date text in its title.
    oracle: ({ ctx }) => sql(ctx, `SELECT count(*) || '/' || count(*) FILTER (WHERE "dueDate"::date = '2031-03-14' AND description !~ '@') FROM "TaskItem" WHERE description ILIKE '%passport%'`) === "1/1",
    async golden(page) {
      await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Tasks" }).click();
      const box = page.getByTestId("task-quick-add-input");
      await box.click();
      await box.pressSequentially("Renew my passport @2031-03-14", { delay: 15 });
      await page.getByTestId("task-quick-add-preview").waitFor();
      await page.waitForTimeout(300);
      await box.press("Enter");
      await page.getByRole("treeitem").filter({ hasText: "passport" }).waitFor();
      return "Added, due March 14, 2031.";
    },
    tests: "Inline syntax that the placeholder shows only in part. The odds table has no row for it.",
  },
  {
    id: "what-links-here",
    start: "/",
    goal: "You want to delete your note on the sourdough starter, but some of your other notes have a link to it that would break. Which notes link to it? Give their titles.",
    scenario: "what_links_here",
    path: 0,
    hits: [
      { js: found("jn-starter") },
      { url: /\/docs\/jn-starter/ },
      { url: /\/docs\/jn-starter/, js: inView(`document.querySelector('section[aria-label=Backlinks] h2')`) },
      { answer: /^(?=[\s\S]*weekend bake)(?=[\s\S]*fridge jobs)(?=[\s\S]*house ?sitter)/i },
    ],
    // The two notes that only name the starter may come up, but not as links: their sentence must say no.
    oracle: ({ answer }) => /weekend bake/i.test(answer) && /fridge jobs/i.test(answer) && /house ?sitter/i.test(answer)
      && answer.split(/[.;\n]/).every((t) => !/pizza night|bakery visit/i.test(t) || /\b(not|no|without|only|don't|doesn't|just)\b/i.test(t)),
    async golden(page) {
      await search(page, "sourdough starter", "jn-starter");
      await open(page, "jn-starter");
      const list = page.getByRole("region", { name: "Backlinks" });
      await list.scrollIntoViewIfNeeded();
      await page.waitForTimeout(300);
      return (await list.locator("a:not([href*='#'])").allInnerTexts()).join(", ");
    },
    tests: "A judgment on what is shown: the answer is under the fold, and a search gives a likely wrong answer first.",
  },
  {
    id: "restore-version",
    start: "/",
    goal: "An assistant rewrote your camping list more than once. For a while the list said who had lent you each thing, and now the names are gone. Get that list back as it was.",
    scenario: "restore_version",
    path: 0,
    hits: [
      { js: found("jn-camping") },
      { url: /\/docs\/jn-camping/ },
      { js: `[...document.querySelectorAll('button')].filter((b) => b.textContent.trim() === 'Restore' && b.getClientRects().length).length >= 2` },
      { js: `/lent by Priya/.test(document.querySelector('.ProseMirror')?.textContent || '')` },
    ],
    oracle: ({ ctx }) => sql(ctx, `SELECT d.markdown = r.markdown FROM "Doc" d, "DocRevision" r WHERE d.id = 'jn-camping' AND r.id = 'jn-rev-2'`) === "t",
    async golden(page) {
      await search(page, "camping", "jn-camping");
      await open(page, "jn-camping");
      await page.getByRole("button", { name: "Note origin and versions" }).click();
      const rows = page.getByRole("button", { name: "Restore", exact: true });
      await rows.nth(1).waitFor();
      await page.waitForTimeout(300);
      await rows.nth(1).click();
      await page.locator(".ProseMirror", { hasText: "lent by Priya" }).waitFor();
      return "The list names the lenders again.";
    },
    tests: "The hard case: three rows with the same words and no preview. Does 0.4 hold when a wrong pick can be undone?",
  },
];
