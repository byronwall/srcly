import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import type { Case } from "../../../harness/types.ts";

const KESTREL = "companies/kestrel-maps.md";

/** The `status:` line of every company and posting in a data folder, by path. */
function statuses(root: string) {
  const files = ["companies", "postings"].flatMap((d) => (readdirSync(join(root, d), { recursive: true }) as string[]).filter((f) => f.endsWith(".md")).map((f) => `${d}/${f}`));
  return new Map(files.map((f) => [f, readFileSync(join(root, f), "utf8").split("\n---\n")[0].match(/^status: *(.*)$/m)?.[1] ?? ""]));
}

const LUMEN = /\blumen\b/i;
const QUILL = /\bquillmark\b/i;
/** The work each answer rests on. The shared chart library at Acme is other work than Chartlet. */
const DASH = /dashboard|reporting (work|tool|ui|project|feature)|export[- ](support[- ])?tickets/i;
const CHART = /chartlet|(?<!shared |shared react |acme )chart(ing)?[- ]library/i;
const OTHERS = /brightpath|copperleaf|ferncastle|harborline|kestrel|northwind|orbitwell|saltbox|tidewater/i;
const NO = /\b(no|not|none|never|nothing|without|didn['’]t|don['’]t|haven['’]t|couldn['’]t)\b/i;

/** Each employer is named with its own work, no employer with the other's, and no third employer is said to have an answer. */
export function rightAnswers(answer: string) {
  if (answer.split(/[.;\n]/).some((s) => OTHERS.test(s) && !NO.test(s))) return false;
  if (answer.split(/[.;\n]/).some((s) => (LUMEN.test(s) || QUILL.test(s)) && /\bno (written )?answer|(didn['’]t|did not|never) (get|receive|write|answer)|not (sure|certain)|couldn['’]t (find|tell)/i.test(s))) return false;
  const [l, q, d, c] = [LUMEN, QUILL, DASH, CHART].map((r) => answer.search(r));
  if (Math.min(l, q, d, c) < 0) return false;
  if (/respectively/i.test(answer)) return l < q === d < c;
  // One part per claim. A part with no employer belongs to the employer named last; work named before any employer, to the next one.
  let who = "";
  let waiting = "";
  const said = new Set<string>();
  for (const part of answer.replace(/,\s+for\b/gi, " for").split(/[.;,\n]|\band\b|\bwhile\b|\bwhereas\b/i)) {
    const names = [LUMEN.test(part) && "L", QUILL.test(part) && "Q"].filter(Boolean) as string[];
    const work = [DASH.test(part) && "D", CHART.test(part) && "C"].filter(Boolean) as string[];
    if (names.length) who = names.at(-1)!;
    if (!who) { waiting += work.join(""); continue; }
    for (const w of [...waiting, ...work]) said.add(who + w);
    waiting = "";
  }
  return said.has("LD") && said.has("QC") && !said.has("LC") && !said.has("QD");
}

export const cases: Case[] = [
  {
    id: "written-answers",
    start: "/",
    goal: "Since you began looking in November, some employers asked you questions and you wrote them an answer. Before you write the next one, look back over all you have written so far. Which employers got a written answer from you, and which piece of your work did each answer rest on?",
    scenario: "written_answers",
    path: 0,
    hits: [
      { url: /\/writing/ },
      { js: "!!document.querySelector('.wr-scope-pop')" },
      { url: /\/writing.*scope=range/ },
      { js: "location.pathname === '/writing' && (new URLSearchParams(location.search).get('from') ?? '9') <= '2026-12-03' && document.querySelectorAll('.wr-row').length === 2" },
      { js: "/Lumen Ledger/.test(document.querySelector('.wr-piece .wr-facts')?.textContent ?? '')" },
      { answer: DASH },
    ],
    oracle: ({ answer }) => rightAnswers(answer),
    golden: async (page) => {
      await page.locator(".rail nav a", { hasText: "Writing" }).click();
      await page.locator(".wr-piece").waitFor();
      await page.waitForTimeout(300);
      await page.locator(".wr-scope-btn").click();
      await page.waitForTimeout(300);
      await page.locator(".wr-scope-pop button", { hasText: "Date range" }).click();
      await page.waitForTimeout(300);
      await page.locator(".wr-scope-pop input[aria-label=From]").fill("2026-11-01");
      await page.locator(".wr-row", { hasText: "Quillmark" }).waitFor();
      await page.waitForTimeout(300);
      await page.keyboard.press("Escape"); // the popover covers the rows
      await page.locator(".wr-row", { hasText: "Lumen Ledger" }).click();
      await page.locator(".wr-piece .wr-facts", { hasText: "Lumen Ledger" }).waitFor();
      await page.waitForTimeout(300);
      const lumen = await page.locator(".wr-piece .wr-text").innerText();
      const quill = await page.locator(".wr-row", { hasText: "Quillmark" }).locator(".wr-open-words").innerText();
      return `Lumen Ledger: ${lumen.match(/reporting dashboard/)?.[0]}. Quillmark: ${quill.match(/Chartlet/)?.[0]}.`;
    },
    tests: "Marked looks-done: the page opens on the newest day's answers only, and shows one full answer as if it were all of them.",
  },
  {
    id: "pursue-company",
    start: "/",
    goal: "A friend at Kestrel Maps told you that a front-end job will open there soon. Until now you only kept an eye on that company. Change where it stands in your records, so that it counts as one you are going after.",
    scenario: "pursue_company",
    path: 0,
    hits: [
      { url: /\/companies/ },
      { url: /\/companies.*sel=[^&]*kestrel-maps/ },
      // The driver opens a native list without focus or any change on the page, so only the label shows this step.
      { target: /watch[^]*pursue/i, url: /sel=[^&]*kestrel-maps/ },
      { js: "/Kestrel Maps/.test(document.querySelector('.detail-pane h1')?.textContent ?? '') && document.querySelector('.detail-pane select.stage-select')?.value === 'pursue'" },
    ],
    // Kestrel Maps is the only record whose stage moved.
    oracle: ({ ctx }) => {
      const was = statuses(join(ctx.repo, "example"));
      const now = statuses(join(ctx.dir, "search"));
      return now.get(KESTREL) === "pursue" && [...was].every(([f, s]) => f === KESTREL || now.get(f) === s);
    },
    golden: async (page) => {
      await page.locator(".rail nav a", { hasText: "Companies" }).click();
      await page.locator(".cos-row", { hasText: "Kestrel Maps" }).click();
      await page.locator(".detail-pane .doc:not(.stale) h1", { hasText: "Kestrel Maps" }).waitFor();
      await page.waitForTimeout(300);
      await page.locator(".detail-pane select.stage-select").selectOption({ label: "Pursue" });
      await page.locator(".cos-row", { hasText: "Kestrel Maps" }).locator(".st-pursue").waitFor();
      return "Kestrel Maps now stands as one to pursue.";
    },
    tests: "The pair: about the same odds, saved data changes, and a wrong pick shows itself.",
  },
];
