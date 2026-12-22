import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import type { Case, RunCtx } from "../../../harness/types.ts";

const goals = JSON.parse(readFileSync(join(import.meta.dirname, "predictions.json"), "utf8")) as Record<string, { goal: string }>;

/** What the run saved about a routine: decisions and feedback, without the published reports. */
const saved = (ctx: RunCtx, routine: string) => {
  const dir = join(ctx.dir, "examples/workspace/reference", routine, "records");
  return readdirSync(dir).filter((f) => !f.startsWith("run-") && f.endsWith(".json")).map((f) => ({ file: f, ...JSON.parse(readFileSync(join(dir, f), "utf8")) }));
};

const mine = ["invites-canary", "demo-internal", "legacy-api"];

/** Three, claimed as the count. A different count, or a list with someone else's environment in it, is wrong. */
export function saysThree(answer: string) {
  const text = answer.toLowerCase().replace(/[*_`]/g, "").replace(/^\s*\d+[.)]\s+/gm, "")
    // Row figures (page loads, days, rates, dates) are not counts of environments.
    .replace(/\b30[- ]day\b|\d+\.\d+%?|\b\d+ (user |page )?(days?|loads?)\b|\b(jul|aug|sep)\w* \d+\b/g, "");
  if (!/\b(3|three)\b/.test(text) || /\b(not|at least|more than|about|or) (3|three)\b|\b(3|three) or\b/.test(text)) return false;
  // sandbox-alex is Sam's. It may be named only to rule it out, and then the raw count of 4 may be named too.
  const ruledOut = /sandbox-alex/.test(text) && /\bsam\b|\bnot\b|n't|exclud|except|rul(ed|ing) out/.test(text);
  if (/sandbox-alex/.test(text) && !ruledOut) return false;
  if (/\b(billing-sandbox|queue-worker|invites-load-test|sandbox-priya|legacy-cron|import-batch)/.test(text)) return false;
  const others = text.match(/\b(1|2|4|5|7|8|one|two|four|five|seven|eight)\b/g) ?? [];
  if (!others.length) return true;
  // With other counts in the text, the last count or a plain claim must be three.
  return ruledOut && /\b(answer|total|own|owns|leaves|leaving|so|is|are)\b[^.\d]{0,30}\b(3|three)\b|^\W*(3|three)\b/.test(text)
    && !/\b(answer|total|own)\b[^.\d]{0,20}\b(4|four)\b|^\W*(4|four)\b/.test(text);
}

const filter = (column: number, value: string) => `/^=?\\s*${value}$/i.test(document.querySelector('#table-viewer[open] input[data-filter-column="${column}"]')?.value.trim())`;

export const cases: Case[] = [
  {
    id: "my-idle",
    start: "/",
    goal: goals["my-idle"].goal,
    scenario: "my_idle",
    path: 0,
    hits: [
      { js: `document.querySelector("#rail-more-pop").matches(":popover-open")` },
      { url: /view=reference/ },
      { url: /environments\.md/ },
      { js: `!!document.querySelector("#table-viewer[open]")` },
      { js: filter(1, "alex") },
      { js: filter(2, "idle") },
      { answer: /\b(3|three)\b/i },
    ],
    oracle: ({ answer }) => saysThree(answer),
    golden: async (page) => {
      await page.locator("#rail-more").click();
      await page.waitForTimeout(300);
      await page.locator("#open-reference").click();
      // The runner samples the hits every 120 ms, so each screen stays up for longer than that.
      await page.waitForTimeout(400);
      await page.locator("a.library-row", { hasText: "Environments" }).click();
      await page.locator("#document-title", { hasText: "Environments" }).waitFor();
      await page.locator(".table-view-tools [data-table-expand]").first().click();
      const table = page.locator("#table-viewer");
      await table.getByLabel("Filter Owner").fill("Alex");
      await table.getByLabel("Filter 30-day usage").fill("idle");
      await page.waitForTimeout(300);
      const names = await table.locator("tbody tr:visible td:first-child").allInnerTexts();
      if (names.map((n) => n.trim()).sort().join() !== [...mine].sort().join()) throw new Error(`the filters show ${names}`);
      const count = (await table.locator("h2 span").innerText()).match(/^(\d+) of 30 rows/)?.[1];
      return `You own ${count} idle environments.`;
    },
    tests: "Marked looks-done: a filter over every column also matches an environment named after the person, so the count reads 4 of 30 rows.",
  },
  {
    id: "turn-down",
    start: "/",
    goal: goals["turn-down"].goal,
    scenario: "turn_down",
    path: 0,
    hits: [
      { url: /view=routines/ },
      { js: `!!document.querySelector('[data-routine="delivery-audit"][aria-selected="true"]')` },
      { js: `[...document.querySelectorAll('[data-rt-key$=":watch"]')].some((e) => e.checkVisibility())` },
      { js: `/disregarded/i.test(document.querySelector("#toaster").textContent)` },
    ],
    // The one suggestion is closed as turned down. The other has no decision, and no other routine changed. A note to the routine decides nothing.
    oracle: ({ ctx }) => {
      const decisions = saved(ctx, "delivery-audit").filter((r) => !r.file.startsWith("feedback-"));
      return decisions.length === 1 && /:watch$/.test(decisions[0].key) && decisions[0].decision === "disregard" && !saved(ctx, "commitments").length;
    },
    golden: async (page) => {
      await page.locator("#open-routines").click();
      await page.locator('[data-routine="delivery-audit"]').click();
      await page.waitForTimeout(400);
      await page.locator(".rt-wait-text > a", { hasText: "Extend monitoring through Friday" }).click();
      await page.locator(".rt-reader").getByRole("button", { name: "Disregard" }).waitFor();
      await page.waitForTimeout(400);
      await page.locator(".rt-reader").getByRole("button", { name: "Disregard" }).click();
      await page.locator("#toaster").getByText(/disregarded/i).waitFor();
      return "The monitoring suggestion is turned down and the other one still waits.";
    },
    tests: "The unmarked pair: a multi-step save where a wrong button says what it did.",
  },
];
