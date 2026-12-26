// A background check that ends reads the tree again (state/scanStore.ts). That must not take back
// what the reader typed or picked meanwhile.
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(here, "../../engine/examples/solid-route");
const url = (params: Record<string, string>) => `/?${new URLSearchParams({ repo: REPO, ...params })}`;

/** Every folder counts 4444 lines: the one on screen then says so, wherever the reader is. */
const mark = (node: any) => {
  if (node.type === "folder") node.metrics.loc = 4444;
  node.children?.forEach(mark);
};

/**
 * The first tree says the data-flow check runs, and the check "ends" when the test says so.
 * The tree read after it has other line counts, so the test can tell that the page shows it.
 */
async function heldCheck(page: Page) {
  let release!: () => void;
  const held = new Promise<void>((resolve) => { release = resolve; });
  let reads = 0;
  await page.route(/\/api\/scans\/[^/]+\/result/, async (route) => {
    const response = await route.fetch();
    const tree = await response.json();
    if (reads++ === 0) tree.dataflow_check = { kind: "facts", status: "running", message: "" };
    else mark(tree);
    await route.fulfill({ response, json: tree });
  });
  await page.route(/\/api\/scans\/[^/]+\/checks/, async (route) => {
    await held;
    await route.fulfill({ json: { kind: "facts", status: "done", message: "", findings: null } });
  });
  return async () => {
    release();
    await expect(page.getByText(/4,?444 LOC|4\.4k LOC/).first()).toBeAttached();
  };
}

test("the folder menu keeps the typed path when the tree is read again", async ({ page }) => {
  const release = await heldCheck(page);
  await page.goto(url({ view: "treemap" }));
  await page.getByRole("button", { name: "Switch folder, rescan, or open a recent one" }).click();
  const box = page.getByRole("textbox", { name: "Folder to analyze" });
  await box.fill("/somewhere/else");
  await release();
  await expect(box).toHaveValue("/somewhere/else");
});

test("the code viewer keeps the picked function when the tree is read again", async ({ page }) => {
  const release = await heldCheck(page);
  let asked = 0;
  page.on("request", (request) => { if (request.url().endsWith("/api/dataflow/function-effects")) asked++; });
  await page.goto(url({ view: "treemap", at: "src/components" }));
  await page.getByRole("treeitem", { name: /ViewerCard\.tsx/ }).click();
  await page.locator("[data-inspector-open]").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Outline", exact: true }).click();
  await page.getByPlaceholder("Go to symbol…").fill("ViewerCard");
  await page.getByRole("listbox").locator('[data-row="0"]').click();
  const effects = dialog.getByLabel("Function effects");
  await expect(effects).toContainText(/Closed|known effect/);
  await release();
  await expect(effects).toContainText("ViewerCard");
  expect(asked).toBe(1);
});

test("the data-flow values still arrive while the lint checks run", async ({ page }) => {
  let done = false;
  let asked = 0;
  let reads = 0;
  await page.route(/\/api\/scans\/[^/]+\/result/, async (route) => {
    const response = await route.fetch();
    const tree = await response.json();
    if (reads++ === 0) {
      tree.dataflow_check = { kind: "facts", status: "running", message: "" };
      tree.findings = { ...tree.findings, status: "running" };
    } else mark(tree);
    await route.fulfill({ response, json: tree });
  });
  await page.route(/\/api\/scans\/[^/]+\/findings$/, (route) => {
    asked++;
    return route.fulfill({ json: { status: "running" } });
  });
  await page.route(/\/api\/scans\/[^/]+\/checks/, (route) =>
    route.fulfill({ json: { kind: "facts", status: done ? "done" : "running", message: "", findings: null } }),
  );
  await page.goto(url({ view: "treemap" }));
  // Two ticks of the lint poll, each of which used to cancel the data-flow poll.
  await expect.poll(() => asked).toBeGreaterThanOrEqual(2);
  done = true;
  await expect(page.getByText(/4,?444 LOC|4\.4k LOC/).first()).toBeAttached({ timeout: 10_000 });
});
