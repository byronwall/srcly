import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import type { App, Case, RunCtx } from "../../harness/types.ts";

// The demo site's order book example: 500 synthetic orders. The app saves the session in localStorage,
// so hits and oracles read it there, and expected answers come from the CSV.
const KEY = "exploreda.saved-views.v1";
const START = "/examples/shop-operations";

export const app: App = {
  name: "exploreda",
  source: "explorEDA",
  commit: "71066df89029ac60980380b2ee56dbead44e3222",
  setup: [
    "pnpm install --frozen-lockfile --prefer-offline",
    "pnpm --filter exploreda build",
    "pnpm --filter demo exec vite build",
    // The build adds the live site's analytics tag and web fonts. Runs must not report visits or need the network.
    `node -e 'const fs=require("fs");for(const f of ["index","404"]){const p="apps/demo/dist/"+f+".html";const a=fs.readFileSync(p,"utf8");const b=a.replace(/<script[^>]*googletagmanager[^>]*><\\/script>/,"").replace(/<script>window.dataLayer[\\s\\S]*?<\\/script>/,"").replace(/<link[^>]*fonts.g[^>]*>/g,"");if(/googletagmanager|gtag|fonts.g/.test(b))throw Error("network tags left in "+p);fs.writeFileSync(p,b)}'`,
  ],
  about: "This is explorEDA, a web app for exploring a table of data with linked charts. It is open on last year's orders for a small shop: 500 orders, each with a region, a sales channel, a product, an amount and a delivery time.",
  told: [
    "Clicking a part of a chart narrows everything else on the page to those orders.",
    "The orders themselves are listed in a table that can be sorted.",
    "There are several pages of charts about the same orders.",
    "A chart can be changed after it is made: what it compares, and what it is called.",
    "You can make new charts of your own and put them on the page.",
  ],
  serve: ({ repo, port }) => ({
    cmd: join(repo, "apps/demo/node_modules/.bin/vite"),
    args: ["preview", "--host", "127.0.0.1", "--port", String(port), "--strictPort"],
    cwd: join(repo, "apps/demo"),
  }),
  health: "/",
};

type Row = Record<string, string>;
const orders = (ctx: RunCtx): Row[] => {
  const [head, ...lines] = readFileSync(join(ctx.repo, "apps/demo/public/datasets/shop-operations.csv"), "utf8").trim().split("\n").map((l) => l.split(","));
  return lines.map((l) => Object.fromEntries(head.map((h, i) => [h, l[i]])));
};
const biggest = (rows: Row[]) => rows.reduce((a, b) => (Number(b.Revenue) > Number(a.Revenue) ? b : a));
/** The amount in an answer, with or without a thousands comma or cents. */
const says = (answer: string, amount: number, slack = 1) => {
  const nums = (answer.replace(/(\d),(?=\d{3})/g, "$1").match(/\d+(\.\d+)?/g) ?? []).map(Number);
  return nums.some((n) => Math.abs(n - amount) <= slack);
};

// Page expressions over the saved session.
const S = `JSON.parse(localStorage.getItem("${KEY}"))`;
const VIEW = `(() => { const s = ${S}; return s.tabs.find((t) => t.id === s.activeTabId).settings; })()`;
/** The values that charts on this tab, or the workspace filter, keep for a field. */
const kept = (field: string) => `[...${VIEW}.charts.flatMap((c) => c.filters), ...(${VIEW}.workspaceFilters ?? [])].filter((f) => f.type === "value" && f.field === "${field}").flatMap((f) => f.values).join()`;
const only = (field: string, value: string) => `${kept(field)} === "${value}"`;
/** How the orders table, or the Rows drawer, is sorted. */
const sorted = (dir: string) => `[...${VIEW}.charts.filter((c) => c.type === "data-table"), ${VIEW}.rowsSettings ?? {}].some((t) => t.sortBy === "Revenue" && ${dir})`;
const TAB = `document.querySelector('[role=tab][aria-selected=true]')?.textContent`;

const chart = (page: Page, title: string) => page.getByRole("region", { name: title, exact: true });
const bar = (page: Page, title: string, label: string) => chart(page, title).getByRole("button", { name: new RegExp(`^${label}: `) });
const session = (page: Page) => page.evaluate(VIEW) as Promise<any>;

export const cases: Case[] = [
  {
    id: "average-web-home",
    start: START,
    goal: "You are wondering whether home goods are worth selling on the web. Find out how many web orders there were for home goods last year, and how much such an order brought in on average.",
    scenario: "average_web_home",
    path: 0,
    hits: [
      { js: only("Channel", "Web") },
      { js: only("Category", "Home") },
      { answer: /267/ },
    ],
    oracle: ({ answer, ctx }) => {
      const rows = orders(ctx).filter((r) => r.Channel === "Web" && r.Category === "Home");
      return says(answer, rows.length, 0) && says(answer, rows.reduce((t, r) => t + Number(r.Revenue), 0) / rows.length);
    },
    golden: async (page) => {
      await bar(page, "Sales channels", "Web").click();
      await page.waitForTimeout(300);
      await bar(page, "Orders by category", "Home").click();
      await page.waitForTimeout(300);
      const count = await chart(page, "Matching orders").innerText();
      return `${count} ${await chart(page, "Average order value").innerText()}`;
    },
    tests: "The easy one: two clicks on bars that do not say they filter, then a labelled number. Does 0.85 for a mark hold when it is the only thing in the way?",
  },
  {
    id: "biggest-order-two-channels",
    start: START,
    goal: "Find the single biggest order, by money, that was sold in the stores. Then find the biggest one sold wholesale. For each, note the date, the product and the amount.",
    scenario: "biggest_order_two_channels",
    path: 0,
    hits: [
      { js: only("Channel", "Store") },
      { js: sorted("true") },
      { js: sorted(`t.sortDirection === "desc"`) },
      { answer: /chef pan/i },
      { js: only("Channel", "Wholesale") },
      { answer: /usb hub/i },
    ],
    oracle: ({ answer, ctx }) => ["Store", "Wholesale"].every((channel) => {
      const top = biggest(orders(ctx).filter((r) => r.Channel === channel));
      return says(answer, Number(top.Revenue)) && answer.toLowerCase().includes(top.Product.toLowerCase());
    }),
    golden: async (page) => {
      const table = chart(page, "Orders in this selection");
      const first = () => table.locator("tbody tr[data-row-id]").first().innerText();
      await bar(page, "Sales channels", "Store").click();
      // On hover, two icons cover the left of the name, so only its right end sorts.
      const sort = async () => {
        const name = table.getByRole("button", { name: "Sort by Revenue" });
        const { width, height } = (await name.boundingBox())!;
        await name.click({ position: { x: width - 6, y: height / 2 } });
      };
      await sort();
      await page.waitForTimeout(300);
      await sort();
      await page.waitForTimeout(300);
      const store = await first();
      await bar(page, "Sales channels", "Store").click();
      await bar(page, "Sales channels", "Wholesale").click();
      await page.waitForTimeout(300);
      return `${store} / ${await first()}`;
    },
    tests: "Finding a row, then backing out of a filter. Are a click that adds instead of replaces, and a sort that starts smallest first, as cheap as 0.65 and 0.85?",
  },
  {
    id: "what-made-the-best-month",
    start: START,
    goal: "One month last year brought in more money than any other. Find out which month it was, and whether it was a good month all round or one unusual order made the difference. If it was one order, say which day it came in and how much it was for.",
    scenario: "what_made_the_best_month",
    path: 0,
    hits: [
      { js: `${TAB} === "Calendar"` },
      { answer: /\bnov/i },
      { js: `${VIEW}.charts.some((c) => c.filters.some((f) => f.field === "Order Date" && JSON.stringify(f).includes("2024-11-29")))` },
      { answer: /26[,.]?9|\b27(k|,?000)/i },
    ],
    oracle: ({ answer, ctx }) => {
      const top = biggest(orders(ctx).filter((r) => r["Order Date"].startsWith("2024-11")));
      const amount = Number(top.Revenue);
      return /\bnov|\b11[/-]/i.test(answer) && /\b29(th)?\b/.test(answer) && (says(answer, amount) || /\b(26\.9\d?|27(\.0)?) ?k\b|\b26,?9\d\d\b|\b27,?000\b/i.test(answer));
    },
    golden: async (page) => {
      await page.getByRole("tab", { name: "Calendar", exact: true }).click();
      const days = chart(page, "Daily revenue through 2024");
      await days.locator('[data-plan-id*="2024-11-29"]').click();
      await page.waitForTimeout(300);
      const row = await chart(page, "Orders on the selected dates").locator("tbody tr[data-row-id]").first().innerText();
      return `November, one order on the 29th: ${row}`;
    },
    tests: "A judgment from what is on screen: a peak that is one outlier. Does 0.85 for reading a chart hold when the first reading (a good month) is the wrong one?",
  },
  {
    id: "compare-regions-in-the-box-plot",
    start: START,
    goal: "One of the charts here shows how much orders are worth in each product category. A colleague needs that same chart to compare the regions instead. Change it, and make sure its heading says what it now shows.",
    scenario: "compare_regions_in_the_box_plot",
    path: 0,
    hits: [
      { js: `!!document.querySelector(".eda-settings-popover, .eda-details-side")` },
      { js: `[...document.querySelectorAll('.eda-settings [role=combobox][aria-label="Group by"]')].some((b) => b.getAttribute("aria-expanded") === "true")` },
      { js: `${VIEW}.charts.some((c) => c.type === "boxplot" && c.colorField === "Region")` },
      { js: `!!document.querySelector("#chart-title, .eda-panel-header[data-title-editing]")` },
      { js: `${VIEW}.charts.some((c) => c.type === "boxplot" && /region/i.test(c.title))` },
    ],
    oracle: async ({ page }) => {
      const charts = (await session(page)).charts.filter((c: any) => c.type === "boxplot");
      return charts.length === 1 && charts[0].field === "Revenue" && charts[0].colorField === "Region" && /region/i.test(charts[0].title) && !/categor/i.test(charts[0].title);
    },
    golden: async (page) => {
      const box = chart(page, "Order value by category");
      await box.scrollIntoViewIfNeeded();
      await box.locator(".eda-panel-header").hover();
      await page.getByRole("button", { name: "Configure Order value by category" }).click();
      const settings = page.locator(".eda-settings-popover");
      await settings.getByRole("combobox", { name: "Group by" }).click();
      await page.waitForTimeout(400);
      await page.getByRole("option", { name: /^Region/ }).click();
      await settings.getByRole("tab", { name: "Labels" }).click();
      await page.waitForTimeout(300);
      await settings.getByLabel("Chart title").fill("Order value by region");
      await page.waitForTimeout(400);
      return "The chart now compares regions.";
    },
    tests: "A hidden control on saved work: the settings icon shows only while the pointer is on the title line. Is 0.4 right for an untold hover, or does the pointer find it on the way?",
  },
  {
    id: "add-average-delivery-by-region",
    start: START,
    goal: "You want to keep an eye on whether some regions wait longer for their orders. Put a new chart on this page that shows the average delivery time in each region.",
    scenario: "add_average_delivery_by_region",
    path: 0,
    hits: [
      { js: `!!document.querySelector(".eda-add-chart")` },
      { js: `/^(Row|Bar) Chart$/.test(document.querySelector(".eda-add-chart-selected b")?.textContent ?? "")` },
      { js: `document.querySelector(".eda-add-chart :is(#row-operation, #bar-operation)")?.value === "average"` },
      { js: `document.querySelector(".eda-add-chart :is(#row-operation, #bar-operation)")?.value === "average" && [...document.querySelectorAll(".eda-add-chart [role=combobox]")].some((b) => b.textContent.trim() === "Delivery Days")` },
      { js: `!!document.querySelector(".eda-placement-bar")` },
      { js: `${VIEW}.charts.length > 12` },
    ],
    oracle: async ({ page }) => {
      const { charts, aggregates = [] } = await session(page);
      const average = (id?: string) => aggregates.some((a: any) => a.id === id && a.aggregation === "average" && a.measureField === "Delivery Days" && a.groupField === "Region" && !a.denominatorField);
      return charts.some((c: any) =>
        average(c.aggregateId) ||
        (c.type === "pivot" && [...(c.rowFields ?? []), c.columnField].includes("Region") && c.valueFields?.some((v: any) => v.field === "Delivery Days" && /^(avg|average|mean)$/.test(v.aggregation))));
    },
    golden: async (page) => {
      await page.getByRole("button", { name: "Add chart", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: "Add a chart" });
      await dialog.getByRole("button", { name: "Row Chart" }).click();
      await dialog.locator("#row-measure").selectOption("new:average");
      await page.waitForTimeout(300);
      await dialog.getByRole("combobox", { name: "Measure" }).last().click();
      await page.waitForTimeout(300);
      await page.getByRole("option", { name: /^Delivery Days/ }).click();
      await page.waitForTimeout(300);
      await dialog.getByRole("button", { name: "Add to grid" }).click();
      await page.waitForTimeout(400);
      await page.getByRole("button", { name: "Place chart" }).click();
      await page.waitForTimeout(500);
      return "The new chart is on the page.";
    },
    tests: "The hard one: six steps, a list named Measure for averaging, a wrong field filled in by default, and a second confirm. Does the product (about 0.36) undersell people who recover?",
  },
];
