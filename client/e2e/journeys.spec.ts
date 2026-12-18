// Browser smoke for an open Journeys scenario (layout A, viz/journeys/JourneyStrip.tsx): the lanes take the full
// width, the selected step's detail sits under its card, a screen inspected from it opens beside it and is cleared by
// the next step, a pointer resting on another card previews it without selecting it, Esc steps out one level at a
// time, a cite opens the code and closing it returns to the same step, the scenario count lists every scenario, and
// a server that goes away keeps the lanes and the selection.
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

const MAP = `map: demo
title: Demo app
surfaces:
  home: {title: Home, files: [src/home.ts], controls: [Search box]}
  list: {title: List, files: [src/list.ts]}
  detail: {title: Detail, files: [src/detail.ts]}
transitions:
  - {from: home, to: list, label: Open list}
  - {from: list, to: detail, label: Open row}
  - {from: home, to: detail, label: Search}
scenarios:
  - id: find
    title: Find a row
    who: A reader with one row in mind
    question: Where is my row?
    expect: [{value: The row, where: Detail}]
    wrong_turns:
      - {at: list, turn: Scrolls past the row, cost: Gives up}
    paths:
      - id: today
        name: Today
        kind: click
        steps:
          - {at: home, verbs: [Click], do: Open the list, see: Every row, p: 0.8}
          - {at: list, verbs: [Scan], do: Find the row, see: Many rows, p: 0.5}
          - {at: detail, verbs: [Read], do: Read the row, see: Nothing useful, outcome: blocked, cite: "src/detail.ts::detail"}
      - id: search
        name: Search
        kind: keys
        steps:
          - {at: home, verbs: [Type], do: Search for the row, see: One match, p: 0.9}
          - {at: detail, verbs: [Read], do: Read the row, see: The row, p: 0.95}
  - id: add
    title: Add a row
    paths:
      - name: Today
        kind: click
        steps:
          - {at: home, verbs: [Click], do: Add a row, see: A new row, p: 0.9}
`;

function makeRepo(): string {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-journeys-")), "repo");
  const files: Record<string, string> = {
    "src/home.ts": "export function home(n: number) {\n  return n;\n}\n",
    "src/list.ts": "export const list = [1, 2, 3];\n",
    "src/detail.ts": "// The detail screen.\n\nexport function detail(id: number) {\n  return { id };\n}\n",
    "docs/journeys/demo.yaml": MAP,
  };
  for (const [rel, body] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.writeFileSync(path.join(dir, rel), body);
  }
  const git = (...args: string[]) => execFileSync("git", ["-C", dir, ...args], { stdio: "ignore" });
  git("init", "-q", "-b", "main");
  git("-c", "user.email=e2e@example.com", "-c", "user.name=e2e", "add", ".");
  git("-c", "user.email=e2e@example.com", "-c", "user.name=e2e", "commit", "-q", "-m", "init");
  return dir;
}

const repo = makeRepo();

async function openScenario(page: Page, params: Record<string, string> = {}) {
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys", jscen: "find", ...params })}`);
  await expect(page.locator('[data-journey-strip="find"]')).toBeVisible({ timeout: 60_000 });
}
const param = (page: Page, k: string) => new URL(page.url()).searchParams.get(k);
const card = (page: Page, id: string) => page.locator(`[data-journey-card="${id}"]`);
const detail = (page: Page) => page.locator("[data-journey-detail]");
const box = async (page: Page, sel: string) => (await page.locator(sel).boundingBox())!;

test("the step's detail sits under its card and follows the selection", async ({ page }) => {
  await openScenario(page, { jstep: "2" });
  // The lanes take the full width: no rail beside an open scenario.
  await expect(page.locator(".jr-body > .rail")).toHaveCount(0);
  await expect(detail(page)).toHaveAttribute("data-journey-detail", "today:2");
  const centre = async (id: string) => {
    const c = await box(page, `[data-journey-card="${id}"]`);
    const d = await box(page, "[data-journey-detail]");
    return { card: c.x + c.width / 2, left: d.x, right: d.x + d.width };
  };
  let at = await centre("today:2");
  expect(at.card).toBeGreaterThan(at.left);
  expect(at.card).toBeLessThan(at.right);
  await page.keyboard.press("ArrowRight");
  await expect(detail(page)).toHaveAttribute("data-journey-detail", "today:3");
  at = await centre("today:3");
  expect(at.card).toBeGreaterThan(at.left);
  expect(at.card).toBeLessThan(at.right);
  // The break reads as one: a badge on the card and the outcome in the detail.
  await expect(card(page, "today:3").locator('[data-journey-step-outcome="blocked"]')).toBeVisible();
  await expect(page.locator('[data-journey-step-break="blocked"]')).toBeVisible();
  // ↓ moves to the next path, keeping the step where it can.
  await page.keyboard.press("ArrowDown");
  expect(param(page, "jpath")).toBe("search");
  expect(param(page, "jstep")).toBe("3");
  await page.screenshot({ path: path.join(SHOTS, "journeys-layout-a.png") });
});

test("ticks and the drop line select their step", async ({ page }) => {
  await openScenario(page);
  await page.locator('[data-journey-tick="search:2"]').click();
  expect([param(page, "jpath"), param(page, "jstep")]).toEqual(["search", "2"]);
  await page.locator('[data-journey-drop="today:3"]').click();
  expect([param(page, "jpath"), param(page, "jstep")]).toEqual(["today", "3"]);
});

test("a preview shows another step without selecting it", async ({ page }) => {
  await openScenario(page, { jstep: "1" });
  const url = page.url();
  await card(page, "today:3").hover();
  await expect(page.locator('[data-journey-preview="today:3"]')).toBeVisible();
  expect(page.url()).toBe(url);
  await expect(card(page, "today:1")).toHaveAttribute("aria-current", "step");
  // A card with nothing more than it shows opens no preview.
  await card(page, "search:1").hover();
  await expect(page.locator("[data-journey-preview]")).toHaveCount(0);
  // Space previews where the path ends; Esc closes the preview before anything else.
  await page.keyboard.press("Space");
  await expect(page.locator('[data-journey-preview="today:3"]')).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-journey-preview]")).toHaveCount(0);
  expect(param(page, "jscen")).toBe("find");
  // Clicking the card commits it.
  await card(page, "today:3").click();
  expect(param(page, "jstep")).toBe("3");
});

test("a screen opens beside the step, and the next step or Esc clears it", async ({ page }) => {
  await openScenario(page, { jstep: "2" });
  await page.keyboard.press("s");
  expect(param(page, "jsurf")).toBe("list");
  const panel = page.locator('[data-journey-inspect="list"]');
  await expect(panel).toBeVisible();
  await expect(panel).not.toHaveAttribute("data-journey-inspect-foreign", "");
  // Side by side: the panel never covers the step's detail.
  const d = await box(page, "[data-journey-detail]");
  const p = await box(page, '[data-journey-inspect="list"]');
  expect(p.x + p.width <= d.x || p.x >= d.x + d.width).toBe(true);
  // Another step's screen is labelled as not this step's.
  await page.locator('[data-journey-step-detail] [data-journey-at="list"]').click();
  await expect(panel).toHaveCount(0);
  await page.locator("[data-journey-inspect-own]").click();
  await expect(panel).toBeVisible();
  // The next step clears it.
  await page.keyboard.press("ArrowRight");
  expect(param(page, "jsurf")).toBeNull();
  await expect(page.locator("[data-journey-inspect]")).toHaveCount(0);
  // Esc: the screen first, then the scenario.
  await page.keyboard.press("s");
  await expect(page.locator('[data-journey-inspect="detail"]')).toBeVisible();
  await page.keyboard.press("Escape");
  expect(param(page, "jsurf")).toBeNull();
  expect(param(page, "jscen")).toBe("find");
  await page.keyboard.press("Escape");
  expect(param(page, "jscen")).toBeNull();
  // The scorecard keeps its rail.
  await expect(page.locator(".jr-body > .rail")).toBeVisible();
});

test("a cite opens the code, and closing it returns to the same step", async ({ page }) => {
  await openScenario(page, { jstep: "3" });
  await expect(page.locator('[data-journey-cite="src/detail.ts::detail"]')).toContainText(":3");
  await page.keyboard.press("o");
  await expect.poll(() => param(page, "code")).toContain("detail.ts");
  // The viewer opens at the cited line.
  await expect(page.locator('[data-code-file$="detail.ts"]')).toBeVisible();
  await page.keyboard.press("Escape");
  await expect.poll(() => param(page, "code")).toBeNull();
  expect([param(page, "jscen"), param(page, "jstep")]).toEqual(["find", "3"]);
  await expect(card(page, "today:3")).toHaveAttribute("aria-current", "step");
});

test("the scenario count lists every scenario", async ({ page }) => {
  await openScenario(page);
  await page.locator("[data-journey-scenario-count]").click();
  const list = page.locator("[data-journey-scenario-list]");
  await expect(list.locator("[data-journey-scenario-option]")).toHaveCount(2);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(list).toHaveCount(0);
  expect(param(page, "jscen")).toBe("add");
  await expect(page.locator('[data-journey-strip="add"]')).toBeVisible();
});

test("a server that goes away keeps the lanes and the selection", async ({ page }) => {
  await openScenario(page, { jstep: "2", jsurf: "list" });
  const refuse = (route: { abort: (e: string) => Promise<void> }) => route.abort("connectionrefused");
  await page.route(/\/api(-status|\/)/, refuse);
  await expect(page.locator("[data-connection-chip]")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('[data-journey-strip="find"]')).toBeVisible();
  await expect(card(page, "today:2")).toHaveAttribute("aria-current", "step");
  await expect(page.locator('[data-journey-inspect="list"]')).toBeVisible();
  // Walking still works from the map on screen.
  await page.keyboard.press("ArrowRight");
  await expect(detail(page)).toHaveAttribute("data-journey-detail", "today:3");
  await page.unroute(/\/api(-status|\/)/);
  await expect(page.locator("[data-connection-chip]")).toHaveCount(0, { timeout: 30_000 });
  await expect(card(page, "today:3")).toHaveAttribute("aria-current", "step");
  expect(param(page, "jstep")).toBe("3");
});
