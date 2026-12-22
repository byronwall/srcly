import { execFileSync } from "node:child_process";
import type { Page } from "@playwright/test";
import type { Case, RunCtx } from "../../../harness/types.ts";

/** Reads this run's own copy of the database, the one that ../cases.ts makes in `prepare`. */
const sql = (ctx: RunCtx, q: string) =>
  execFileSync("psql", ["-h", "localhost", "-U", "postgres", "-d", `visual_notes_audit_journeys_r${ctx.port}`, "-AtX", "-v", "ON_ERROR_STOP=1", "-c", q],
    { env: { ...process.env, PGPASSWORD: "postgres" }, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();

type Node = { type: string; text?: string; attrs?: Record<string, any>; marks?: { type: string; attrs?: Record<string, any> }[]; content?: Node[] };
const blocks = (ctx: RunCtx, id: string): Node[] => JSON.parse(sql(ctx, `SELECT content FROM "Doc" WHERE id = '${id}'`)).content ?? [];
const textOf = (n: Node): string => n.text ?? (n.type === "noteLink" ? String(n.attrs?.label ?? "") : n.type === "hardBreak" ? "\n" : (n.content ?? []).map(textOf).join(""));
const all = (n: Node): Node[] => [n, ...(n.content ?? []).flatMap(all)];

/** A note saves itself 1.5 s after the last key, so a check waits for that before it says no. */
async function soon(check: () => boolean) {
  for (let i = 0; i < 16; i++) { if (check()) return true; await new Promise((r) => setTimeout(r, 400)); }
  return false;
}

const WASHER = "jn-f20", PLAN = "jn-kitchen-plan", QUOTE = "jn-worktop";

/** One open task, and the line in the note is that task. A checkbox, a loose task, or a second copy fails. */
function sharedTodo(ctx: RunCtx) {
  const tasks = JSON.parse(sql(ctx, `SELECT coalesce(json_agg(json_build_object('id', id, 'title', description, 'status', status, 'doc', "sourceDocId", 'block', "sourceBlockId")), '[]') FROM "TaskItem" WHERE description ~* 'seal'`));
  const note = blocks(ctx, WASHER);
  const lines = note.flatMap(all).filter((n) => ["taskRef", "checkItem", "paragraph", "heading"].includes(n.type) && /seal/i.test(textOf(n)));
  const [t] = tasks, [l] = lines;
  return tasks.length === 1 && lines.length === 1 && /order\b.*\bdoor seal/i.test(t.title) && !["complete", "cancelled"].includes(t.status) && t.doc === WASHER
    && l.type === "taskRef" && l.attrs?.taskId === t.id && l.attrs?.id === t.block && /Clean the filter twice a year/.test(textOf(note[0]));
}

/** The plan's last line has the words, then the quote's name as a link that leads to the quote: a note link or a web link. */
function linksToQuote(ctx: RunCtx) {
  const note = blocks(ctx, PLAN).filter((b) => textOf(b).trim());
  const last = note.at(-1)!, parts = all(last).filter((n) => n.type === "text" || n.type === "noteLink");
  const web = new RegExp(`^(http://(127\\.0\\.0\\.1|localhost):${ctx.port})?/docs/${QUOTE}/?(#.*)?$`);
  const link = parts.findIndex((n) => /worktop quote/i.test(textOf(n)) && (n.type === "noteLink" ? n.attrs?.docId === QUOTE : !!n.marks?.some((m) => m.type === "link" && web.test(m.attrs?.href ?? ""))));
  return note.length > 1 && link >= 0 && /price for the oak/i.test(parts.slice(0, link).map(textOf).join("")) && /Sink stays under the window/.test(textOf(note[0]));
}

const found = (id: string) => `[...document.querySelectorAll('input')].some((i) => /search/i.test(i.getAttribute('aria-label') || '') && i.value.trim()) && [...document.querySelectorAll('main li[data-doc-id="${id}"], [role=listbox] a[href="/docs/${id}"]')].some((e) => e.getClientRects().length > 0)`;
const menu = (name: string) => `!!document.querySelector('[role=listbox][aria-label="${name}"]')`;
const open = async (page: Page, words: string, id: string) => {
  await page.getByRole("searchbox", { name: "Search notes" }).fill(words);
  const row = page.locator(`main li[data-doc-id="${id}"] .dr-title-link`);
  await row.waitFor();
  await page.waitForTimeout(600); // golden samples the hits every 120 ms, and a busy machine is slower
  await row.click();
  await page.waitForURL(`**/docs/${id}`);
  await page.locator(".ProseMirror p").first().click();
  await page.keyboard.press("Meta+ArrowDown");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(400);
};

export const cases: Case[] = [
  {
    id: "shared-todo-in-note",
    start: "/",
    goal: "In your note about the washing machine, add a thing to do: order a new door seal. It should be on your to-do list as well, as one and the same item, so that ticking it off in either place ticks it off in the other.",
    scenario: "shared_todo_in_note",
    path: 0,
    hits: [
      { js: found(WASHER) },
      { url: /\/docs\/jn-f20/ },
      // The caret is in a block after the note's own text.
      { url: /\/docs\/jn-f20/, js: `(() => { const r = document.querySelector('.ProseMirror'), n = getSelection()?.anchorNode; return !!r && !!n && [...r.children].findIndex((e) => e.contains(n)) > 0; })()` },
      // Only the menu makes a task line, so a line counts for a "/task" typed in one go.
      { js: `${menu("Insert block")} || !!document.querySelector('.ProseMirror [data-task-ref]')` },
      { js: `!!document.querySelector('.ProseMirror [data-task-ref]')` },
      { js: `[...document.querySelectorAll('.ProseMirror [data-task-ref]')].some((e) => /door seal/i.test(e.textContent))` },
    ],
    oracle: ({ ctx }) => soon(() => sharedTodo(ctx)),
    async golden(page) {
      await open(page, "washing machine", WASHER);
      await page.keyboard.type("/");
      await page.getByRole("listbox", { name: "Insert block" }).waitFor();
      await page.waitForTimeout(400);
      await page.keyboard.type("task");
      await page.keyboard.press("Enter");
      await page.locator(".ProseMirror [data-task-ref]").waitFor();
      await page.waitForTimeout(400);
      await page.keyboard.type("Order a new door seal", { delay: 12 });
      return "Added to the note and the to-do list.";
    },
    tests: "Marked looks-done: a plain checkbox in the note looks like a to-do and never reaches the list.",
  },
  {
    id: "link-to-note",
    start: "/",
    goal: "Your kitchen plan should point to your worktop quote. At the end of the plan, add a new line that says \"Price for the oak:\" and then the name of the quote note, so that one click on the name opens that note.",
    scenario: "link_to_note",
    path: 0,
    hits: [
      { js: found(PLAN) },
      { url: /\/docs\/jn-kitchen-plan/ },
      { url: /\/docs\/jn-kitchen-plan/, js: `[...(document.querySelector('.ProseMirror')?.children ?? [])].slice(1).some((e) => /price for the oak/i.test(e.textContent))` },
      { js: `${menu("Link to note")} || !!document.querySelector('.ProseMirror a[data-note-link]')` },
      { js: `[...document.querySelectorAll('.ProseMirror a')].some((a) => /\\/docs\\/${QUOTE}/.test(a.getAttribute('href') || ''))` },
    ],
    oracle: ({ ctx }) => soon(() => linksToQuote(ctx)),
    async golden(page) {
      await open(page, "kitchen plan", PLAN);
      await page.keyboard.type("Price for the oak: ", { delay: 12 });
      await page.waitForTimeout(300);
      await page.keyboard.type("[[");
      await page.getByRole("listbox", { name: "Link to note" }).waitFor();
      await page.waitForTimeout(300);
      await page.keyboard.type("worktop");
      await page.getByRole("option", { name: /Worktop quote/ }).waitFor();
      await page.waitForTimeout(500);
      await page.keyboard.press("Enter");
      await page.locator(`.ProseMirror a[href="/docs/${QUOTE}"]`).waitFor();
      return "The last line of the plan opens the worktop quote.";
    },
    tests: "The pair: an equally hidden key, but a wrong pick is seen.",
  },
];
