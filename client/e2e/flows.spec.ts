// Browser smoke for the Flows view on engine/examples/python-fastapi: the grid of entry flows
// against files, a row click that moves the rail and the URL, and a reload that keeps it.
import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(here, "../../engine/examples/python-fastapi");
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

test("Flows: rows, a selection in the rail and the URL, kept on reload", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`/?${new URLSearchParams({ repo: REPO, view: "flows" })}`);
  await expect(page.locator("[data-flows-grid]")).toBeVisible({ timeout: 90_000 });
  await expect(page.locator('[data-view-option="flows"]')).toHaveAttribute("aria-checked", "true");
  const rows = page.locator("[data-flow-row]");
  expect(await rows.count()).toBeGreaterThan(1);
  await expect(page.locator("[data-flow-col]").first()).toBeVisible();

  // The rail starts on the largest flow; a click moves it and writes the selection to the URL.
  const second = rows.nth(1);
  const id = (await second.getAttribute("data-flow-row"))!;
  const name = id.slice(id.indexOf("#") + 1).split(".").pop()!;
  await second.click();
  await expect(second).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("[data-flows-rail-title]")).toHaveText(name);
  await expect(page).toHaveURL(new RegExp(`fsel=${encodeURIComponent(id).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`));
  // The rail lists the files the flow reads, including ones the grid leaves out.
  await expect(page.locator("[data-flows-rail-list] [data-file]").first()).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "flows-selected.png") });

  await page.reload();
  await expect(page.locator("[data-flows-rail-title]")).toHaveText(name, { timeout: 90_000 });

  // A column head picks its file: the rail lists the flows that read it, and one of them picks that flow.
  const col = page.locator("[data-flow-col]").first();
  const file = (await col.getAttribute("data-flow-col"))!;
  await col.click();
  await expect(page.locator("[data-flows-rail-kind=file]")).toBeVisible();
  await expect(page).toHaveURL(/ffile=/);
  const readers = page.locator("[data-flows-rail-flow]");
  expect(await readers.count()).toBeGreaterThan(0);
  expect(file.length).toBeGreaterThan(0);
  await readers.first().click();
  await expect(page.locator("[data-flows-rail-kind=flow]")).toBeVisible();
  await expect(page).not.toHaveURL(/ffile=/);

  // Keys: Esc clears the flow, / finds.
  await page.locator("body").press("Escape");
  await expect(page).not.toHaveURL(/fsel=/);
  await page.keyboard.press("/");
  await page.keyboard.type(name);
  await expect(page.locator(`[data-flow-row="${id}"]`)).toBeVisible();
  await expect(page.locator("[data-flows-count]")).toContainText(" of ");
  expect(errors).toEqual([]);
});

test("Flows: read one flow in call order, pick a function, reload, back to the grid", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`/?${new URLSearchParams({ repo: REPO, view: "flows" })}`);
  await expect(page.locator("[data-flows-grid]")).toBeVisible({ timeout: 90_000 });
  // The largest flow: the rail's primary action opens it in read mode.
  await page.locator("[data-flow-row]").first().click();
  await page.locator("[data-flow-read]").click();
  await expect(page.locator("[data-flow-reader]")).toBeVisible();
  await expect(page).toHaveURL(/fread=1/);
  // This small app's flows mostly read shared code: show it, so the staircase has every row.
  await page.locator("[data-flow-hide-shared]").click();
  await expect(page.locator("[data-flow-hide-shared]")).toHaveAttribute("aria-pressed", "false");
  const stairs = page.locator("[data-stair-row][data-stair-state=open]");
  await expect(stairs.nth(1)).toBeVisible({ timeout: 30_000 });
  expect(await page.locator("[data-code-block]").count()).toBeGreaterThan(1);

  // A stair row scrolls the code to its function and marks the block.
  const row = stairs.nth(1);
  const at = (await row.getAttribute("data-stair-index"))!;
  await row.click();
  await expect(row).toHaveAttribute("data-picked", "true");
  const block = page.locator(`[data-code-index="${at}"]`);
  await expect(block).toHaveAttribute("data-marked", "true");
  await expect(block).toBeInViewport();
  await expect(block.locator("[data-code-line]").first()).toBeVisible();

  // Get to par: a merge previewed joins its files into one staircase column and counts the files left.
  // On a wide view (the file tree folds on Flows) the par rail sits beside the reader; on a narrow one it opens over it.
  const parButton = page.locator("button[data-flow-par-count]");
  const parPopover = (await parButton.count()) > 0;
  if (parPopover) await parButton.click();
  const merges = page.locator("[data-flow-merge-toggle]");
  if ((await merges.count()) > 0) {
    await merges.first().click();
    await expect(merges.first()).toHaveAttribute("aria-checked", "true");
    await expect(page.locator("[data-flow-files-preview]")).toBeVisible();
    await expect(page.locator("[data-stair-merged]").first()).toBeAttached();
    await expect(page.locator("[data-flow-copy-prompt]")).toContainText("1 merge");
    await merges.first().click();
  }
  if (parPopover) {
    await page.locator("body").press("Escape");
    await expect(page.locator("[data-flow-par-pop]")).toHaveCount(0);
  }

  // A column head picks its file: other files' blocks step back; Esc clears the pick before leaving read mode.
  const col = page.locator("[data-stair-col]").first();
  await col.click();
  await expect(col).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("[data-code-block][data-dim=true]").first()).toBeAttached();
  await page.locator("body").press("Escape");
  await expect(col).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("[data-flow-reader]")).toBeVisible();

  // Read from here: the reader starts at another function, as a step in history, with a way back.
  const from = new URL(page.url()).searchParams.get("fsel")!;
  const head = page.locator("[data-code-block]").nth(1);
  const there = (await head.getAttribute("data-code-block"))!;
  await head.hover();
  await head.locator("[data-code-read]").click();
  await expect.poll(() => new URL(page.url()).searchParams.get("fsel")).toBe(there);
  await expect(page.locator("[data-code-block]").first()).toHaveAttribute("data-code-block", there, { timeout: 30_000 });
  await page.locator("[data-flow-back]").click();
  await expect.poll(() => new URL(page.url()).searchParams.get("fsel")).toBe(from);
  await expect(page.locator("[data-code-block]").first()).toHaveAttribute("data-code-block", from, { timeout: 30_000 });

  await page.reload();
  await expect(page.locator("[data-flow-reader]")).toBeVisible({ timeout: 90_000 });
  await expect(page.locator("[data-stair-row]").first()).toBeVisible({ timeout: 30_000 });

  // Esc goes back to the grid with the flow still picked; Back reads it again.
  await page.locator("body").press("Escape");
  await expect(page.locator("[data-flows-grid]")).toBeVisible();
  await expect(page).not.toHaveURL(/fread=/);
  await expect(page).toHaveURL(/fsel=/);
  await page.goBack();
  await expect(page.locator("[data-flow-reader]")).toBeVisible();
  await page.locator("[data-flow-grid]").click();
  await expect(page.locator("[data-flows-grid]")).toBeVisible();
  expect(errors).toEqual([]);
});
