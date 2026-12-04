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
