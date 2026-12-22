import { join } from "node:path";
import type { App, Case } from "../../../harness/types.ts";
import { app as real } from "../cases.ts";
import { cases as fields } from "../fields/cases.ts";

/** The job, its words and its oracle are the ones that failed 5 of 6 runs. Only the path through the fix is new. */
export const cases: Case[] = fields.filter((c) => c.id === "written-answers").map((c) => ({
  ...c,
  hits: [
    { url: /\/writing/ },
    { url: /\/writing.*scope=all/, js: "document.querySelectorAll('.wr-row').length === 2" },
    { js: "/Lumen Ledger/.test(document.querySelector('.wr-piece .wr-facts')?.textContent ?? '')" },
    c.hits.at(-1)!,
  ],
  golden: async (page) => {
    await page.locator(".rail nav a", { hasText: "Writing" }).click();
    await page.locator(".wr-more", { hasText: "1 more" }).waitFor();
    await page.waitForTimeout(300);
    await page.getByRole("button", { name: "Show all dates" }).click();
    await page.locator(".wr-row", { hasText: "Lumen Ledger" }).click();
    await page.locator(".wr-piece .wr-facts", { hasText: "Lumen Ledger" }).waitFor();
    await page.waitForTimeout(300);
    const lumen = await page.locator(".wr-piece .wr-text").innerText();
    const quill = await page.locator(".wr-row", { hasText: "Quillmark" }).locator(".wr-open-words").innerText();
    return `Lumen Ledger: ${lumen.match(/reporting dashboard/)?.[0]}. Quillmark: ${quill.match(/Chartlet/)?.[0]}.`;
  },
  tests: "The page says that other dates hold more, and one click shows them.",
}));

/** Same words for the driver as the real app. Only the server differs. */
export const app: App = {
  ...real,
  prepare: undefined,
  serve: ({ port }) => ({ cmd: process.execPath, args: [join(import.meta.dirname, "serve.ts")], cwd: import.meta.dirname, env: { PORT: String(port) } }),
  health: "/",
};
