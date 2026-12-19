// Large-file viewer latency (#893): first open, isolating one function from the
// outline, and Whole file again, on a generated 6,250-line TypeScript file.
// Runs only when asked (SRCLY_MEASURE=1): it is a measurement, not a check.
// Each action logs its wall time and how many highlight jobs it posted.
import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

test.skip(!process.env.SRCLY_MEASURE, "set SRCLY_MEASURE=1 to measure");

const FNS = 480;
const repo = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-latency-"));
const body = Array.from({ length: FNS }, (_, i) =>
  [
    `export function step${i}(input: number, scale = ${i + 1}): number {`,
    `  const base = input * scale;`,
    `  if (base > ${i * 3}) {`,
    `    return base - ${i};`,
    `  }`,
    `  const values = [base, base + 1, base + 2].map((v) => v * 2);`,
    `  for (const v of values) {`,
    `    if (v % 7 === 0) return v;`,
    `  }`,
    `  return values.reduce((a, b) => a + b, 0);`,
    `}`,
    ``,
    ``,
  ].join("\n"),
).join("\n");
fs.writeFileSync(path.join(repo, "big.ts"), body + "\n");
// The file is the body plus a final newline: one more line than the body splits into.
const LINES = body.split("\n").length + 1;

const posts = (page: Page) => page.evaluate(() => performance.getEntriesByName("highlight:post").length);
const lineCount = (page: Page) => page.locator("span.line");

async function timed(page: Page, label: string, act: () => Promise<void>, done: () => Promise<void>, out: Record<string, number[]>) {
  const before = await posts(page);
  const t0 = Date.now();
  await act();
  await done();
  const ms = Date.now() - t0;
  // Let a stray second job land before counting.
  await page.waitForTimeout(800);
  const jobs = (await posts(page)) - before;
  (out[label] ??= []).push(ms);
  (out[`${label} jobs`] ??= []).push(jobs);
}

test("large-file open, isolation and Whole file", async ({ page }) => {
  test.setTimeout(600_000);
  const out: Record<string, number[]> = {};
  for (let run = 0; run < 5; run++) {
    await page.goto(`/?${new URLSearchParams({ repo, view: "treemap" })}`);
    await expect(page.locator('[data-scan-state="ready"]')).toBeVisible({ timeout: 90_000 });
    let t0 = 0;
    await timed(
      page,
      "first open",
      () => ((t0 = Date.now()), page.goto(`/?${new URLSearchParams({ repo, view: "treemap", code: "big.ts" })}`).then(() => undefined)),
      async () => {
        // The first code on screen, then all of it.
        await expect(lineCount(page).first()).toBeVisible({ timeout: 60_000 });
        (out["first paint"] ??= []).push(Date.now() - t0);
        await expect(lineCount(page)).toHaveCount(LINES, { timeout: 60_000 });
      },
      out,
    );
    const pick = `step${200 + run}`;
    await timed(
      page,
      "isolate",
      async () => {
        await page.getByRole("button", { name: "Outline" }).click();
        await page.getByPlaceholder("Go to symbol…").fill(pick);
        await page.keyboard.press("Enter");
      },
      () => expect(page.locator("span.line:not(.non-focus-line)")).toHaveCount(11, { timeout: 30_000 }).catch(() => expect(lineCount(page)).not.toHaveCount(LINES)),
      out,
    );
    await timed(
      page,
      "whole file",
      () => page.getByText("Whole file", { exact: true }).click(),
      () => expect(lineCount(page)).toHaveCount(LINES, { timeout: 30_000 }),
      out,
    );
  }
  await page.screenshot({ path: "../tmp/e2e/viewer-latency.png" });
  const med = (xs: number[]) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];
  for (const [k, xs] of Object.entries(out)) console.log(`${k}: median ${med(xs)} · ${xs.join(" ")}`);
});
