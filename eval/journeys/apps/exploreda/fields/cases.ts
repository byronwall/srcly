import type { Page } from "@playwright/test";
import type { Case } from "../../../harness/types.ts";

// The same app, start page and saved session as ../cases.ts.
const START = "/examples/shop-operations";
const S = `JSON.parse(localStorage.getItem("exploreda.saved-views.v1"))`;
const TAB = `document.querySelector('[role=tab][aria-selected=true]')?.textContent.trim()`;
/** The filters on the open tab, from the status bar's chips. The session has them only after the popover closes. */
const FILTERS = `[...document.querySelectorAll(".eda-filter-chips > li")].map((c) => c.textContent.trim())`;
const FLAGGED = `${TAB} === "Contribution and delivery"`;
const POPOVER = `document.querySelector(".eda-workspace-filter-popover")`;

const PARTNER = "Where the money comes from";
/** The charts of each tab name the tab, whatever it is called: Sales mix holds mix-pivot. */
const FIRST = `${S}.tabs[0].settings.charts.some((c) => c.id === "mix-pivot")`;
const NAMED = `${S}.tabs.some((t) => t.name === "${PARTNER}")`;
const MENU = `[...document.querySelectorAll("[role=menuitem]")].some((m) => m.textContent.includes("Move left"))`;

/** 18 outdoor orders are flagged, of 166; the whole shop has 68, of 500. Is 18 the count this answer gives? */
export const saysEighteen = (answer: string) => {
  const t = answer.toLowerCase().replace(/\beighteen\b/g, "18").replace(/\bsixty[- ]eight\b/g, "68")
    .replace(/\$[\d,.]+|\d+(\.\d+)?\s?(%|percent)|\b20\d\d\b/g, " ")
    .replace(/\bnot (the )?(18|68|166)\b/g, " ")
    // "18 of the 166 outdoor orders", "of 166 outdoor orders, 18 are flagged"
    .replace(/\b18\b([^.;\d]*?)\b(of|among|from|in)\b[^.;\d]*\b(68|166|500)\b/g, "18$1")
    .replace(/\b(of|among|from)\b[^.;\d]*\b(68|166|500)\b(?=[^.;\d]*\b18\b)/g, " ")
    // The other counts, when the answer says what they are.
    .replace(/\b(148|432)\b(?=[^.;,\d]*\b(not?|false|fine|ok|unflagged|without|don't|do not|didn't)\b)/g, " ")
    .replace(/\b(false|not flagged|unflagged)\b:? (148|432)\b/g, " ")
    .replace(/\b(all|total|overall|every|whole|across)\b[^.;,\d]*\b(68|500)\b(?![^.;,\d]*outdoor)/g, " ")
    .replace(/\b(68|500)\b(?=[^.;,\d]*\b(all|total|overall|every|whole|across)\b)(?![^.;,\d]*outdoor)/g, " ")
    .replace(/\b166 (total |matching )?(outdoor )?(orders|rows)\b(?![^.;,\d]*flagged)/g, " ");
  const counts = (t.match(/\d+/g) ?? []).map(Number);
  // A breakdown by reason holds only smaller numbers.
  return counts.includes(18) && Math.max(...counts) === 18;
};

const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });

export const cases: Case[] = [
  {
    id: "flagged-outdoor-orders",
    start: START,
    goal: "The shop flags some of its orders for someone to check: ones that came back, were never sent, or lost money. Find out how many of last year's outdoor orders are flagged, so you know how many you have to go through.",
    scenario: "flagged_outdoor_orders",
    path: 0,
    hits: [
      { js: FLAGGED },
      { js: `${FLAGGED} && !!${POPOVER}` },
      { js: `${FLAGGED} && /Filter Category/.test(${POPOVER}?.textContent ?? "")` },
      { js: `${FLAGGED} && ${FILTERS}.some((f) => /Category: Outdoors$/.test(f))` },
      { answer: /\b(18|eighteen)\b/i },
    ],
    oracle: ({ answer }) => saysEighteen(answer),
    golden: async (page) => {
      await tab(page, "Contribution and delivery").click();
      await page.waitForTimeout(400);
      await page.getByRole("button", { name: "Add filter" }).click();
      await page.waitForTimeout(300);
      await page.getByRole("option", { name: /^Category/ }).click();
      await page.waitForTimeout(300);
      await page.getByRole("checkbox", { name: "Outdoors" }).click();
      await page.waitForTimeout(400);
      const bar = page.getByRole("region", { name: "Which orders need review?", exact: true }).getByRole("button", { name: /^true: / });
      return `${(await bar.getAttribute("aria-label"))!.replace(/\D+/g, "")} outdoor orders are flagged.`;
    },
    tests: "A filter that stays on its own tab. Does a person who narrows the first tab see that the next one is not narrowed?",
  },
  {
    id: "sales-split-page-first",
    start: START,
    goal: "You are about to show these charts to a business partner. The page about how sales split across regions, channels and products should be the first one they see, and it should be called \"Where the money comes from\". Set that up. Leave the other pages as they are.",
    scenario: "sales_split_page_first",
    path: 0,
    hits: [
      { js: `${TAB} === "Sales mix"` },
      { js: MENU },
      { js: FIRST },
      // The menu again, after either change: a person may rename first.
      { js: `${MENU} && (${FIRST} || ${NAMED})` },
      { js: `!!document.querySelector('input[aria-label="View name"]')` },
      { js: NAMED },
    ],
    oracle: async ({ page }) => {
      const tabs: any[] = await page.evaluate(`${S}.tabs`);
      const holds = ["mix-pivot", "shop-orders", "cal-daily", "calc-chain"];
      const names = [PARTNER, "Order book", "Calendar", "Contribution and delivery"];
      const same = (a: string, b: string) => a.trim().toLowerCase() === b.toLowerCase();
      return tabs.length === 4 && tabs.every((t, i) => same(t.name, names[i]) && t.settings.charts.some((c: any) => c.id === holds[i]));
    },
    golden: async (page) => {
      await tab(page, "Sales mix").click();
      await page.waitForTimeout(400);
      await page.getByRole("button", { name: "Options for Sales mix" }).click();
      await page.waitForTimeout(300);
      await page.getByRole("menuitem", { name: "Move left" }).click();
      await page.waitForTimeout(400);
      await page.getByRole("button", { name: "Options for Sales mix" }).click();
      await page.waitForTimeout(300);
      await page.getByRole("menuitem", { name: "Rename" }).click();
      await page.waitForTimeout(300);
      await page.keyboard.type(PARTNER);
      await page.keyboard.press("Enter");
      await page.waitForTimeout(500);
      return "The page is first and has its new name.";
    },
    tests: "The pair: as many steps and about the same odds, but each wrong pick shows at once.",
  },
];
