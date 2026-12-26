// The Findings view: every finding of the scan's checks in one place, with a rule list whose counts match the
// rows, and a row that opens the code at its line and stays marked after the code closes.
import { expect, test } from "@playwright/test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const DOC = "{ id: string; title: string; createdAt: string }";
const repo = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-findings-"));
fs.mkdirSync(path.join(repo, "src/a"), { recursive: true });
fs.mkdirSync(path.join(repo, "src/b"), { recursive: true });
fs.writeFileSync(path.join(repo, "src/a/api.ts"), `export type Doc = ${DOC};\n`);
fs.writeFileSync(path.join(repo, "src/b/view.ts"), `type Doc = ${DOC};\nexport const title = (d: Doc) => d.title;\n`);
fs.writeFileSync(
  path.join(repo, "src/loop.ts"),
  "export async function load(ids: string[]) {\n  const out = [];\n  for (const id of ids) {\n    out.push(await fetch(id));\n  }\n  return out;\n}\n",
);

test("the Findings view lists every finding, filters by rule and opens the code at the line", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto(`/?${new URLSearchParams({ repo, view: "findings" })}`);
  const summary = page.locator("[data-findings-summary]");
  await expect(summary).toBeVisible({ timeout: 90_000 });

  // The tab carries the same total as the view.
  const total = Number((await page.locator("[data-findings-tab-count]").innerText()).replace(/,/g, ""));
  expect(total).toBeGreaterThan(0);
  await expect(page.locator("[data-findings-shown]")).toHaveText(`${total} ${total === 1 ? "finding" : "findings"}`);

  // The app starts the data-flow check after each scan. Until it saves findings, data flow is named with that
  // check (running, or offered to run or retry) and never reads 0. Once it has, its total sits beside the checks'.
  const flow = page.locator("[data-findings-dataflow]");
  await expect(async () => {
    const state = await flow.getAttribute("data-findings-dataflow");
    if (state === "ok") {
      await expect(page.locator("[data-findings-dataflow-total]")).toBeVisible({ timeout: 1000 });
      await expect(flow.locator("[data-flow-kind]")).toHaveCount(5, { timeout: 1000 });
    } else {
      expect(state).toBe("na");
      await expect(flow).toContainText("not checked", { timeout: 1000 });
      await expect(flow.locator("[data-dataflow-checks]")).toContainText(/data-flow check/, { timeout: 1000 });
    }
  }).toPass({ timeout: 60_000 });

  // A rule's count is the rows it leaves.
  const rule = page.locator('[data-rule="duplicate-type"]');
  await expect(rule).toBeVisible();
  const count = Number(await rule.locator("[data-rule-count]").innerText());
  await rule.click();
  await expect(page).toHaveURL(/frule=duplicate-type/);
  await expect(page.locator("[data-finding]")).toHaveCount(count);

  // A row opens the code view at its line; closing it leaves the row marked.
  const row = page.locator("[data-finding]").first();
  const id = await row.getAttribute("data-finding");
  await row.locator("button").first().click();
  await expect(page).toHaveURL(new RegExp(`code=[^&]*%40\\d+.*frow=${id}`));
  await expect(page.getByRole("dialog")).toBeVisible();
  // The code view's own findings list sits above the metrics and links back here.
  await expect(page.getByRole("dialog").locator("[data-file-findings-view]")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).not.toHaveURL(/code=/);
  await expect(page.locator(`[data-finding="${id}"]`)).toHaveAttribute("aria-current", "true");
  await page.screenshot({ path: "../tmp/e2e/findings.png" });

  // The path over the rows: Escape steps up one folder, a segment jumps to it, × clears it. The rule stays picked.
  const at = () => new URL(page.url()).searchParams.get("at") ?? "";
  const open = async (to: string) => {
    await page.goto(`/?${new URLSearchParams({ repo, view: "findings", at: to, frule: "duplicate-type" })}`);
    await expect(page.locator("[data-findings-path]")).toContainText("view.ts");
  };
  await open("src/b/view.ts");
  // One Escape closes the code view only.
  await page.locator("[data-finding] button").first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(at()).toBe("src/b/view.ts");
  for (const up of ["src/b", "src", "", ""]) {
    await page.keyboard.press("Escape");
    await expect.poll(at).toBe(up);
  }
  await expect(page.locator("[data-findings-clear-path]")).toHaveCount(0);
  await open("src/b/view.ts");
  await page.locator('[data-findings-crumb="src"]').click();
  await expect.poll(at).toBe("src");
  await page.locator("[data-findings-clear-path]").click();
  await expect.poll(at).toBe("");
  await expect(page).toHaveURL(/frule=duplicate-type/);
  await page.locator("[data-findings-clear]").click();
  await expect(page).not.toHaveURL(/frule=/);
});

test("two tabs on an older and a newer scan each show their own scan's checks in the code view (#1233)", async ({ page, context }) => {
  test.setTimeout(120_000);
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-two-scans-"));
  const loop = (name: string) => `export async function ${name}(ids: string[]) {\n  for (const id of ids) await fetch(id);\n}\n`;
  const file = path.join(folder, "loop.ts");
  fs.writeFileSync(file, loop("one"));
  const open = async (tab: typeof page) => {
    await tab.goto(`/?${new URLSearchParams({ repo: folder, view: "findings" })}`);
    await expect(tab.locator("[data-finding]").first()).toBeVisible({ timeout: 90_000 });
  };
  const listed = async (tab: typeof page) => {
    await tab.locator("[data-finding] button").first().click();
    return tab.getByRole("dialog").getByRole("region", { name: "Findings" }).getByRole("listitem");
  };
  await open(page);
  fs.writeFileSync(file, loop("one") + loop("two"));
  const newer = await context.newPage();
  await open(newer);
  await expect(await listed(newer)).toHaveCount(2);
  const older = await listed(page);
  await expect(older).toHaveCount(1);
  // The edit may have moved the older scan's lines, and the view says so.
  await expect(page.getByRole("dialog")).toContainText("The file changed after this scan");
});

const small = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-findings-cells-"));
const loop = "export async function load(ids: string[]) {\n  for (const id of ids) await fetch(id);\n}\n";
for (const dir of ["app", "lib", "tests"]) fs.mkdirSync(path.join(small, dir));
fs.writeFileSync(path.join(small, "app/load.ts"), loop);
fs.writeFileSync(path.join(small, "lib/load.ts"), loop);
fs.writeFileSync(path.join(small, "tests/page.css"), ".card { color: red; }\n");

test("a level that no checker covers reads N/A, and a folder chip opens its own rows' folder", async ({ page }) => {
  test.setTimeout(120_000);
  const url = (params: Record<string, string>) => `/?${new URLSearchParams({ repo: small, view: "findings", ...params })}`;
  await page.goto(url({ at: "tests", fstakes: "bug" }));
  await expect(page.locator("[data-findings-empty]")).toHaveAttribute("data-findings-empty", "na", { timeout: 90_000 });
  await expect(page.locator("[data-findings-shown]")).toHaveText("Not checked");

  await page.goto(url({ frule: "await-in-loop" }));
  const chip = (name: string) => page.locator(`[data-findings-folder="${name}"]`);
  await expect(chip("lib")).toBeVisible({ timeout: 90_000 });
  // The next folder's rows are slow: the chips on screen are still the root's.
  await page.route(/\/findings\/rows\?at=app/, () => {});
  await chip("app").click();
  await chip("lib").click();
  await expect.poll(() => new URL(page.url()).searchParams.get("at")).toBe("lib");
});
