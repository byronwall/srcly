// The 2x2 view uses the treemap's click model: a click on a point, a member row or a file-tree row
// selects it into the shared inspector (ringed, kept in the URL); a double-click, ⌘/Ctrl-click or
// Enter acts; Escape clears the selection.
import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(here, "../../engine/examples/symbol-graph");
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

const param = (page: Page, name: string) => new URL(page.url()).searchParams.get(name);
const rel = (abs: string) => abs.slice(REPO.length + 1).replace("::", "#");

/** The 2x2 of functions (comments × complexity, which needs no Git history), on the low/low quadrant. */
const url = (extra: Record<string, string> = {}) =>
  `/?${new URLSearchParams({ repo: REPO, view: "scatter", preset: "comment_noise", cohort: "function", quadrant: "low_both", ...extra })}`;

/** A plotted point nothing else is drawn over, so the pointer lands on it and nothing else. */
async function clearPoint(page: Page): Promise<string> {
  await page.locator("[data-point]").first().waitFor();
  const found = await page.locator("[data-point]").evaluateAll((circles) => {
    const centers = circles.map((c) => {
      const r = c.getBoundingClientRect();
      return { c, x: r.x + r.width / 2, y: r.y + r.height / 2 };
    });
    const clear = centers.find((p) => document.elementFromPoint(p.x, p.y) === p.c && centers.every((q) => q === p || Math.hypot(q.x - p.x, q.y - p.y) > 12));
    return clear?.c.getAttribute("data-point") ?? null;
  });
  expect(found).not.toBeNull();
  return found!;
}

test("a click on a point or a row selects it; Escape clears", async ({ page }) => {
  await page.goto(url());
  const inspector = page.locator("[data-treemap-inspector] [data-inspector]");
  const ringed = page.locator("[data-point-selected]");
  // Nothing selected: the inspector shows the zoomed node.
  await expect(inspector).toHaveAttribute("data-inspector", "");
  await expect(ringed).toHaveCount(0);

  const point = await clearPoint(page);
  await page.locator(`[data-point="${point}"]`).click();
  await expect.poll(() => param(page, "sel")).toBe(rel(point));
  await expect(inspector).toHaveAttribute("data-inspector", rel(point));
  await expect(ringed).toHaveAttribute("data-point-selected", point);
  expect(param(page, "at")).toBeNull();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.screenshot({ path: path.join(SHOTS, "scatter-inspector.png") });

  await page.keyboard.press("Escape");
  await expect.poll(() => param(page, "sel")).toBeNull();
  await expect(ringed).toHaveCount(0);

  // A member row selects too, and is marked.
  const member = page.locator("[data-hotspot-path]").nth(1);
  const memberPath = (await member.getAttribute("data-hotspot-path"))!;
  await member.click();
  await expect.poll(() => param(page, "sel")).toBe(rel(memberPath));
  await expect(member).toHaveAttribute("aria-selected", "true");
  await expect(ringed).toHaveAttribute("data-point-selected", memberPath);
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // So does a file-tree row: the 2x2 stays, nothing opens. The quadrant and preset stay too.
  await page.locator(`[data-explorer-path="${REPO}/src"]`).click();
  await expect.poll(() => param(page, "sel")).toBe("src");
  expect(param(page, "view")).toBe("scatter");
  expect(param(page, "at")).toBeNull();
  expect(param(page, "preset")).toBe("comment_noise");
  expect(param(page, "quadrant")).toBe("low_both");
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // The URL keeps the selection across a reload.
  await page.reload();
  await expect(inspector).toHaveAttribute("data-inspector", "src");
});

test("a double-click, ⌘/Ctrl-click or Enter acts on a point or a row", async ({ page }) => {
  await page.goto(url());
  const dialog = page.getByRole("dialog");
  /** Acting on a leaf function opens its code; on one with scopes inside, zooms into it. */
  const expectActed = async (target: string) => {
    await expect.poll(async () => (await dialog.count()) > 0 || param(page, "at") === rel(target)).toBe(true);
    if (await dialog.count()) await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await page.goto(url());
  };

  const point = await clearPoint(page);
  await page.locator(`[data-point="${point}"]`).dblclick();
  await expectActed(point);

  await clearPoint(page);
  await page.locator(`[data-point="${point}"]`).click({ modifiers: ["ControlOrMeta"] });
  await expectActed(point);

  await clearPoint(page);
  await page.locator(`[data-point="${point}"]`).click();
  await expect(dialog).toHaveCount(0);
  await page.keyboard.press("Enter");
  await expectActed(point);

  const row = page.locator("[data-hotspot-path]").first();
  const rowPath = (await row.getAttribute("data-hotspot-path"))!;
  await row.dblclick();
  await expectActed(rowPath);
  await row.press("Enter");
  await expectActed(rowPath);

  // A folder row in the tree zooms the 2x2, as it zooms the treemap.
  await page.locator(`[data-explorer-path="${REPO}/src"]`).dblclick();
  await expect.poll(() => param(page, "at")).toBe("src");
  expect(param(page, "view")).toBe("scatter");
});
