// Run the missing data-flow checks from the code viewer (#877): the data-flow check runs by itself after
// the scan; the render-path check (after its disclosure) fills the remaining rows, on a small TypeScript project.
import { expect, test } from "@playwright/test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const repo = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-checks-"));
fs.writeFileSync(path.join(repo, "tsconfig.json"), '{ "compilerOptions": { "strict": true, "target": "es2022" }, "include": ["src"] }\n');
fs.mkdirSync(path.join(repo, "src"));
fs.writeFileSync(path.join(repo, "src/example.ts"), "export const increment = (n: number) => n + 1;\n");

test("the data-flow check runs by itself, then the viewer runs the render-path check", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto(`/?${new URLSearchParams({ repo, view: "treemap", code: "src/example.ts" })}`);
  const checks = page.locator("[data-dataflow-checks]");
  await expect(checks).toBeVisible({ timeout: 90_000 });
  await page.screenshot({ path: "../tmp/e2e/checks-before.png" });
  // The app runs the data-flow check by itself after the scan; only the render-path rows still wait for a click.
  await expect(checks.getByRole("button", { name: /Run (implicit-state|data-flow) check/ })).toHaveCount(0, { timeout: 120_000 });
  await expect(page.locator('[data-na-reason^="Not checked yet"]')).toHaveCount(1);
  // The render-path check says what it covers and asks first.
  await checks.getByRole("button", { name: /Run render-path check/ }).click();
  await expect(checks).toContainText("every TypeScript file");
  await checks.getByRole("button", { name: /^Run on / }).click();
  await expect(checks).toHaveCount(0, { timeout: 180_000 });
  await expect(page.locator('[data-na-reason^="Not checked yet"]')).toHaveCount(0);
  await page.screenshot({ path: "../tmp/e2e/checks-after.png" });
});
