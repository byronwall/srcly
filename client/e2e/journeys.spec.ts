// Browser smoke for an open Journeys scenario (layout A, viz/journeys/JourneyStrip.tsx): the lanes take the full
// width, the selected step's detail sits under its card, a screen inspected from it opens beside it and is cleared by
// the next step, a pointer resting on another card previews it without selecting it, Esc steps out one level at a
// time, a cite opens the code and closing it returns to the same step, the scenario count lists every scenario, and
// a server that goes away keeps the lanes and the selection. The States view of a dense app: findings light their
// states and arrows, a state opens its facts, Esc steps out, and a map without a viewport block has no States.
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { relayStream } from "./stream-relay";

const here = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

const MAP = `map: demo
title: Demo app
modalities: [click, agent]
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
        kind: agent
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
  - id: long
    title: Long route
    paths:
      - name: Today
        kind: click
        steps:
          - {at: home, verbs: [Click], do: One, see: A, p: 0.95}
          - {at: list, verbs: [Click], do: Two, see: B, p: 0.95}
          - {at: list, verbs: [Click], do: Three, see: C, p: 0.95}
          - {at: list, verbs: [Click], do: Four, see: D, p: 0.5}
          - {at: list, verbs: [Click], do: Five, see: E, p: 0.95}
          - {at: list, verbs: [Read], do: Six, see: F, check: true}
          - {at: list, verbs: [Click], do: Seven, see: G, p: 0.95}
          - {at: list, verbs: [Click], do: Eight, see: H, p: 0.95}
          - {at: detail, verbs: [Read], do: Nine, see: I, p: 0.95}
  - id: flat
    title: No drop
    paths:
      - name: Today
        kind: click
        steps:
          - {at: home, verbs: [Click], do: One, see: A, p: 1}
          - {at: list, verbs: [Click], do: Two, see: B, p: 1}
      - name: Keys
        kind: agent
        steps:
          - {at: home, verbs: [Type], do: One, see: A, p: 0.9}
          - {at: list, verbs: [Type], do: Two, see: B}
          - {at: detail, verbs: [Read], do: Three, see: C, p: 0.9}
`;

// A dense app, for the States view: a pick that the list loses, and a right-click that works in one pane only.
const DENSE = `map: dense
title: Dense app
surfaces:
  tree: {title: Tree}
  grid: {title: Grid}
  chart: {title: Chart}
  menu: {title: Row menu}
  tabs: {title: Tabs, global: true}
viewport:
  panes: {side: {at: left}, main: {at: main}, over: {at: over}}
  states:
    grid: {title: Grid, shows: {side: tree, main: grid}, pick: null}
    picked: {title: Row picked, from: grid, pick: a row, about: {side: a row, main: null}}
    chart: {title: Chart, from: grid, shows: {main: chart}}
    menu: {title: Menu, from: grid, shows: {over: menu}}
  actions:
    - {in: tree, when: [grid, picked], object: a row, do: click, does: Picks it, to: picked, back: Esc}
    - {in: tree, object: a row, do: right-click, does: nothing}
    - {in: grid, object: the header, do: click, does: Opens its menu, to: menu, back: Esc}
    - {in: grid, object: a row, do: right-click, does: Opens its menu, to: menu, back: Esc, hint: false}
    - {id: tab, in: tabs, when: [grid, picked], do: click Chart, does: Shows the chart, to: chart, back: Back}
`;

// A window of charts: more panes than a column each has room for, and a second click that means two things.
// Its file sorts after demo.yaml, the map the view opens on.
const CHARTS = `map: wide
title: Charts
surfaces:
${["bars", "line", "box", "heat", "flow"].map((id) => `  ${id}: {title: The ${id} chart with a long name}`).join("\n")}
  menu: {title: Menu}
viewport:
  panes: {a: {at: main}, b: {at: main}, c: {at: main}, d: {at: main}, e: {at: main}, over: {at: over}}
  states:
    top: {title: Sales, shows: {a: bars, b: line, c: box, d: heat, e: flow}, pick: a value, about: {a: a value, b: null, c: a value, d: {pick: 10 to 20}, e: null}}
    next: {title: Stock, shows: {a: flow, b: heat, c: box, d: line}, pick: null}
  actions:
${["bars", "line", "box"].map((id) => `    - {in: ${id}, object: a value, do: click, does: Adds it}`).join("\n")}
    - {in: heat, object: a value, do: click, does: Replaces the pick with it}
    - {in: flow, object: a value, do: click, does: nothing}
${["bars", "line", "box", "heat", "flow"].map((id) => `    - {in: ${id}, object: a value, do: hover, does: Shows its number, hint: true}`).join("\n")}
`;

function makeRepo(): string {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-journeys-")), "repo");
  const files: Record<string, string> = {
    "src/home.ts": "export function home(n: number) {\n  return n;\n}\n",
    "src/list.ts": "export const list = [1, 2, 3];\n",
    "src/detail.ts": "// The detail screen.\n\nexport function detail(id: number) {\n  return { id };\n}\n",
    "docs/journeys/demo.yaml": MAP,
    "docs/journeys/dense.yaml": DENSE,
    "docs/journeys/wide.yaml": CHARTS,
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
  await expect(page.locator(".jr-rail-host > .rail")).toHaveCount(0);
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
  await expect(page.locator(".jr-rail-host > .rail")).toBeVisible();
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
  await expect(list.locator("[data-journey-scenario-option]")).toHaveCount(4);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(list).toHaveCount(0);
  expect(param(page, "jscen")).toBe("add");
  await expect(page.locator('[data-journey-strip="add"]')).toBeVisible();
});

test("a server that goes away keeps the lanes and the selection", async ({ page }) => {
  const cut = await relayStream(page, test.info().project.use.baseURL!);
  await openScenario(page, { jstep: "2", jsurf: "list" });
  const refuse = (route: { abort: (e: string) => Promise<void> }) => route.abort("connectionrefused");
  await page.route(/\/api(-status|\/)/, refuse);
  cut();
  await expect(page.locator("[data-connection-chip]")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('[data-journey-strip="find"]')).toBeVisible();
  await expect(card(page, "today:2")).toHaveAttribute("aria-current", "step");
  const surface = page.locator('[data-journey-inspect="list"]');
  await expect(surface).toBeVisible();
  const connection = page.locator("[data-connection-card]");
  await expect(connection).toBeVisible();
  // The first Escape closes the outage card. The next one clears the surface.
  await page.keyboard.press("Escape");
  await expect(connection).toHaveCount(0);
  await expect(surface).toBeVisible();
  expect(param(page, "jsurf")).toBe("list");
  await page.keyboard.press("Escape");
  await expect(surface).toHaveCount(0);
  expect(param(page, "jsurf")).toBeNull();
  // Walking still works from the map on screen.
  await page.keyboard.press("ArrowRight");
  await expect(detail(page)).toHaveAttribute("data-journey-detail", "today:3");
  await page.unroute(/\/api(-status|\/)/);
  await expect(page.locator("[data-connection-chip]")).toHaveCount(0, { timeout: 30_000 });
  await expect(card(page, "today:3")).toHaveAttribute("aria-current", "step");
  expect(param(page, "jstep")).toBe("3");
});

// The step strip under each path in the scorecard (viz/journeys/StepMarks.tsx).
const row = (page: Page, id: string) => page.locator(`[data-journey-score-row="${id}"]`);
const marks = (page: Page, id: string, col: number) => row(page, id).locator("td.jr-score-num").nth(col).locator("[data-journey-marks]");
const kindsOf = (page: Page, id: string, col: number) => marks(page, id, col).locator("[data-mark]").evaluateAll((els) => els.map((e) => e.getAttribute("data-mark")));

test("the scorecard draws one mark per step, placed by the path's facts", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys" })}`);
  await expect(row(page, "find")).toBeVisible({ timeout: 60_000 });
  // Columns: click, keys, proposed.
  // Terminal failure at step 3 hides the earlier drop at step 2.
  expect(await kindsOf(page, "find", 0)).toEqual(["step", "step", "fail"]);
  await expect(marks(page, "find", 0)).toHaveAttribute("aria-label", "3 steps. Not possible at step 3 of 3.");
  // Largest drop is step 1 (0.1), not the lowest probability.
  expect(await kindsOf(page, "find", 1)).toEqual(["loss", "step"]);
  await expect(marks(page, "find", 1)).toHaveAttribute("aria-label", "2 steps. Largest drop at step 1 of 2.");
  // A single step.
  expect(await kindsOf(page, "add", 0)).toEqual(["loss"]);
  // A long path, with a checkpoint that is not a loss.
  expect(await kindsOf(page, "long", 0)).toEqual(["step", "step", "step", "loss", "step", "check", "step", "step", "step"]);
  await expect(marks(page, "long", 0)).toHaveAttribute("aria-label", /Largest drop at step 4 of 9.*Checkpoint at 6/);
  // Zero loss: no highlight.
  expect(await kindsOf(page, "flat", 0)).toEqual(["step", "step"]);
  // An unscored step shows distinctly, not as a drop; the scored step 1 still carries its own 10% loss.
  expect(await kindsOf(page, "flat", 1)).toEqual(["loss", "unscored", "step"]);
  await expect(marks(page, "flat", 1)).toHaveAttribute("aria-label", /Step 2 not estimated/);
  // A missing path keeps its dash and has no strip.
  await expect(marks(page, "add", 1)).toHaveCount(0);
  await expect(marks(page, "find", 2)).toHaveCount(0);
  // Same mark size everywhere, strips start-aligned in their cells, and no tab stop per mark.
  const sizes = await page.locator("[data-mark]").evaluateAll((els) => [...new Set(els.map((e) => `${e.getBoundingClientRect().width}x${e.getBoundingClientRect().height}`))]);
  expect(sizes).toEqual(["12x8"]);
  const left = await page.locator("[data-journey-marks]").evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().left - e.closest("td")!.getBoundingClientRect().left)));
  expect(new Set(left).size).toBe(1);
  // The odds and the strip under them start at the same edge, so they read as one unit.
  const offsets = await page.locator("[data-journey-score-cell]").evaluateAll((tds) =>
    tds.flatMap((td) => {
      const o = td.querySelector(".jr-odds");
      const s = td.querySelector("[data-journey-marks]");
      return o && s ? [Math.round(s.getBoundingClientRect().left - o.getBoundingClientRect().left)] : [];
    }),
  );
  expect(offsets.length).toBeGreaterThan(3);
  expect(new Set(offsets)).toEqual(new Set([0]));
  expect(await page.locator("[data-journey-marks] [tabindex]").count()).toBe(0);
  await page.screenshot({ path: path.join(SHOTS, "scorecard-strips.png") });
});

test("a strip wraps after 8 marks, and resting on a result opens its path step by step without moving the table", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys" })}`);
  await expect(row(page, "find")).toBeVisible({ timeout: 60_000 });
  await expect(page.locator("[data-journey-score-key] [data-mark]")).toHaveCount(6);
  // Every path column fits a full row of 8 marks: the 9-step path puts 8 on its first line.
  const tops = await marks(page, "long", 0).locator("[data-mark]").evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
  expect(tops.filter((t) => t === tops[0])).toHaveLength(8);
  const box = async () => (await row(page, "long").boundingBox())!;
  const before = await box();
  await row(page, "find").locator('[data-journey-score-cell="click"]').hover();
  const peek = page.locator('[data-journey-pathcard="today"]');
  await expect(peek).toBeVisible();
  await expect(peek.locator("li")).toHaveCount(3);
  await expect(peek.locator("li.jr-pathcard-hit")).toHaveAttribute("data-step", "3");
  await expect(peek.locator("li.jr-pathcard-hit")).toContainText("Not possible");
  expect(await box()).toEqual(before);
  await page.mouse.move(5, 5);
  await expect(peek).toHaveCount(0);
});

test("strips follow their rows when sorted, and the row still opens its scenario", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys" })}`);
  await expect(row(page, "find")).toBeVisible({ timeout: 60_000 });
  const h = (await row(page, "long").boundingBox())!.height;
  await page.locator('[data-journey-sort="title"]').click();
  expect(await kindsOf(page, "long", 0)).toHaveLength(9);
  expect((await row(page, "long").boundingBox())!.height).toBe(h);
  await marks(page, "long", 0).click();
  await expect.poll(() => param(page, "jscen")).toBe("long");
  await page.goBack();
  await row(page, "flat").focus();
  await page.keyboard.press("Enter");
  await expect.poll(() => param(page, "jscen")).toBe("flat");
});

test("the States view lights a finding's windows, and opens a state", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys", jmap: "docs/journeys/dense.yaml", jmode: "states" })}`);
  await expect(page.locator("[data-journey-states=ready]")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("[data-journey-state]")).toHaveCount(4);
  // The main view does not mark the pick; the sidebar does.
  const picked = page.locator('[data-journey-state="picked"]');
  await expect(picked.locator('[data-journey-pane="main"]')).toHaveAttribute("data-mark", "nothing");
  await expect(picked.locator('[data-journey-pane="side"]')).toHaveAttribute("data-mark", "pick");
  expect(await page.locator("[data-journey-change]").evaluateAll((els) => els.map((e) => e.getAttribute("data-journey-change")))).toEqual([
    "pick-not-marked",
    "pick-lost",
    "one-pane-only",
    "unhinted",
  ]);

  await page.locator('[data-journey-finding^="pick-lost"]').click();
  await expect(page.locator("[data-journey-state] [data-journey-evidence-no]")).toHaveCount(2);
  await expect(page).toHaveURL(/jfind=/);
  // It opens on what to look at, in order: the pick, then the view that lost it.
  expect(await page.locator("[data-journey-evidence-state]").evaluateAll((els) => els.map((e) => e.getAttribute("data-journey-evidence-state")))).toEqual(["picked", "chart"]);
  await page.keyboard.press("j");
  await expect(page).toHaveURL(/jfind=one-pane-only/);

  // Controls shows the same selection in its grid, and reads one gesture across the panes.
  await page.locator('[data-journey-mode-option="controls"]').click();
  const right = page.locator('[data-journey-control="a row:right-click"]');
  await expect(right).toHaveClass(/vp-lit/);
  await expect(right.locator('[data-journey-cell="side"]')).toHaveText("×");
  await expect(page.locator('[data-journey-control="a row:click"] [data-journey-untried]')).toHaveCount(2);
  await page.keyboard.press("Escape");
  await expect(page).not.toHaveURL(/jfind=/);
  await page.locator('[data-journey-mode-option="states"]').click();

  await picked.click();
  await expect(page.locator('[data-journey-rail="state"]')).toBeVisible();
  await expect(page.locator('[data-journey-state-action="tab"]')).toBeVisible();
  await page.reload();
  await expect(page.locator('[data-journey-rail="state"]')).toBeVisible({ timeout: 30_000 });
  await page.keyboard.press("Escape");
  await expect(page.locator('[data-journey-rail="states"]')).toBeVisible();

  // A link to a state that is gone shows the whole map, not a dimmed one.
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys", jmap: "docs/journeys/dense.yaml", jmode: "states", jstate: "gone" })}`);
  await expect(page.locator("[data-journey-states=ready]")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("[data-journey-state]")).toHaveCount(4);
  await expect(page.locator("[data-journey-evidence-no]")).toHaveCount(0);

  // A map without the block has no States, even from a link.
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys", jmap: "docs/journeys/demo.yaml", jmode: "states" })}`);
  await expect(page.locator("[data-journey-mode=steps]")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("[data-journey-mode] [role=radio]")).toHaveCount(3);
});

test("for every finding and filter, the board counts the lit gestures it shows and names the ones it hides", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys", jmap: "docs/journeys/dense.yaml", jmode: "controls" })}`);
  await expect(page.locator("[data-journey-controls=ready]")).toBeVisible({ timeout: 30_000 });
  const ids = await page.locator("[data-journey-finding]").evaluateAll((els) => els.map((e) => e.getAttribute("data-journey-finding")!));
  expect(ids.length).toBeGreaterThan(1);
  const status = page.locator("[data-journey-board-status]");
  for (const id of ids) {
    await page.goto(`/?${new URLSearchParams({ repo, view: "journeys", jmap: "docs/journeys/dense.yaml", jmode: "controls", jfind: id })}`);
    await expect(status).toHaveAttribute("data-journey-board-lit", /\d/, { timeout: 30_000 });
    const all = await page.locator(".vb-gesture.vp-lit").count();
    for (const f of ["all", "two", "back", "untried"]) {
      await page.locator(`[data-journey-board-filter="${f}"]`).click();
      const shown = await page.locator(".vb-gesture.vp-lit").count();
      await expect(status, `${id}, ${f}`).toHaveAttribute("data-journey-board-lit", String(shown));
      await expect(status.locator("[data-journey-board-hidden]")).toHaveCount(shown < all ? 1 : 0);
      if (shown < all) await expect(status.locator("[data-journey-board-hidden]")).toHaveAttribute("data-journey-board-hidden", String(all - shown));
    }
    // Only the board counts lit gestures; the finding panel does not repeat it.
    await expect(page.locator('[data-journey-rail="finding"]')).not.toContainText("Lit on the board");
  }
});

test("a window of many charts keeps every pane readable, and lists a gesture by its results", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys", jmap: "docs/journeys/wide.yaml", jmode: "states" })}`);
  await expect(page.locator("[data-journey-states=ready]")).toBeVisible({ timeout: 30_000 });
  // Each pane holds its whole line and its whole mark.
  const cut = await page.locator('[data-journey-state="top"] [data-journey-pane]').evaluateAll((panes) =>
    panes.filter((p) => {
      const box = p.getBoundingClientRect();
      return [...p.children].some((c) => {
        const r = c.getBoundingClientRect();
        return r.top < box.top - 0.5 || r.bottom > box.bottom + 0.5 || r.right > box.right + 0.5;
      });
    }).length,
  );
  expect(cut).toBe(0);
  await expect(page.locator('[data-journey-state="top"] [data-journey-pane="d"]')).toHaveAttribute("data-mark", "pick");

  await page.locator('[data-journey-mode-option="controls"]').click();
  // Three results of one gesture: a letter each, and the words beside them.
  const click = page.locator('[data-journey-control="a value:click"]');
  for (const words of ["Adds it", "Replaces the pick with it", "nothing"]) await expect(click).toContainText(words);
  expect(new Set(await click.locator("[data-journey-cell]").allTextContents()).size).toBeGreaterThanOrEqual(3);
  await click.click();
  await expect(page).toHaveURL(/jfind=panes-differ/);
  await expect(click).toHaveClass(/vp-lit/);
});
