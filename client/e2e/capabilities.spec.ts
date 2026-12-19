// Browser smoke for the Capabilities view: a repo with docs/capabilities/*.yaml opens on its
// capability treemap, a capability with no linked test is marked, a click shows its promise and
// files, and a repo with no map keeps normal Srcly (no Capabilities switch).
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));

/** Opens the lens picker when it is closed, and returns one lens's row in it. */
async function lensRow(page: Page, id: string) {
  const menu = page.locator("[data-cap-lens-menu]");
  if (!(await menu.isVisible())) await page.locator("[data-cap-lens-picker]").click();
  return menu.locator(`[data-cap-lens-option="${id}"]`);
}
/** Picks a lens; the picker closes. */
async function pickLens(page: Page, id: string) {
  await (await lensRow(page, id)).click();
  await expect(page.locator("[data-cap-lens-menu]")).toHaveCount(0);
}
/** The active lens's count, on the picker. */
const activeCount = (page: Page) => page.locator("[data-cap-lens-active-count]");
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

const AREA = `notes:
  title: Notes
  promise: Write and read notes.

note-editor:
  parent: notes
  title: Edit a note
  promise: Typing in a note saves it.
  implementation: [src/editor.ts]
  tests: [src/editor.test.ts]

note-export:
  parent: notes
  title: Export a note
  promise: Download a note as Markdown.
  how: The note's blocks are written out in order, one Markdown line per block.
  implementation: [src/export.ts]
`;

const TASKS = `tasks:
  title: Tasks
  promise: Track what to do.
  uses:
    notes: Ticking a task reads the editor's state.

task-tick:
  parent: tasks
  title: Tick a task
  promise: A tick marks a task done.
  implementation: [src/tasks.ts]
  tests: [src/tasks.test.ts]
`;

function makeRepo(withMap: boolean): string {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-caps-")), "repo");
  const files: Record<string, string> = {
    "src/editor.ts": Array.from({ length: 40 }, (_, i) => `export const e${i} = ${i};`).join("\n") + "\n",
    "src/editor.test.ts": `import { e1 } from "./editor";\ntest("saves", () => expect(e1).toBe(1));\n`,
    // Export and tasks import the editor: two edges into Edit a note.
    "src/export.ts": `import { e1 } from "./editor";\n` + Array.from({ length: 200 }, (_, i) => `export const x${i} = ${i};`).join("\n") + "\n",
    "src/legacy.ts": "export const old = 1;\n",
    "src/tasks.ts": `import { e2 } from "./editor";\n` + Array.from({ length: 30 }, (_, i) => `export const t${i} = ${i};`).join("\n") + "\n",
    "src/tasks.test.ts": `import { t1 } from "./tasks";\ndescribe("ticking", () => {\n  test("marks done", () => expect(t1).toBe(1));\n});\n`,
  };
  if (withMap) {
    // The export states what it does; the editor does not (#531).
    files["src/export.ts"] = "/** Writes a note out as Markdown, one line per block. */\n" + files["src/export.ts"];
    files["docs/capabilities/notes.yaml"] = AREA;
    files["docs/capabilities/tasks.yaml"] = TASKS;
  }
  for (const [rel, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.writeFileSync(path.join(dir, rel), text);
  }
  const git = (...args: string[]) => execFileSync("git", ["-C", dir, ...args], { stdio: "ignore" });
  git("init", "-q", "-b", "main");
  git("-c", "user.email=e2e@example.com", "-c", "user.name=e2e", "add", ".");
  git("-c", "user.email=e2e@example.com", "-c", "user.name=e2e", "commit", "-q", "-m", "init");
  return dir;
}

test("a repo with a map opens on its capabilities; one without keeps the treemap and offers a start", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const mapped = makeRepo(true);

  await page.goto(`/?${new URLSearchParams({ repo: mapped })}`);
  const view = page.locator('[data-view="capabilities"]');
  await expect(view).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });
  await expect(page).toHaveURL(/view=capabilities/);

  // The editor links a test; the export claims code and links none.
  await expect(page.locator('[data-capability="note-editor"]')).toHaveAttribute("data-test-level", /solid|some|thin/);
  await expect(page.locator('[data-capability="note-export"]')).toHaveAttribute("data-test-level", "none");
  await expect(page.locator('[data-cap-area="__unclaimed"]')).toBeVisible();
  await expect(page.locator("[data-cap-errors]")).toContainText("note-export");
  // No [layers] rules in srcly.toml: Layer counts nothing and says how to turn it on.
  const layer = await lensRow(page, "layer");
  await expect(layer).toContainText("has no [layers] rules");
  await expect(layer.locator("[data-cap-lens-count]")).toHaveText("n/a");
  await page.locator("[data-cap-lens-picker]").click();

  await page.locator('[data-capability="note-export"]').click();
  const detail = page.locator('[data-cap-detail="note-export"]');
  await expect(detail).toContainText("Download a note as Markdown.");
  await expect(detail.locator("[data-cap-how]")).toHaveText("The note's blocks are written out in order, one Markdown line per block.");
  await expect(detail.locator('[data-file="src/export.ts"]')).toBeVisible();
  await expect(detail.locator('[data-file-desc="src/export.ts"]')).toHaveText("Writes a note out as Markdown, one line per block.");
  await expect(detail.locator("[data-cap-desc-share]")).toHaveText("Descriptions: 1 of 1 files");
  await expect(page).toHaveURL(/cap=note-export/);
  await page.screenshot({ path: path.join(SHOTS, "capabilities.png") });

  // The rail at rest ranks the weak capability first; the weak filter and search keep it lit.
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-cap-weakest]")).toContainText("Export a note");
  // Map health: the export claims code but has no entry to start reading from.
  await expect(page.locator("[data-cap-health]")).toContainText("Export a note");
  await page.locator('[data-cap-level="none"]').click();
  await expect(page.locator('[data-capability="note-editor"]')).toHaveClass(/cap-dim/);
  await expect(page.locator('[data-capability="note-export"]')).not.toHaveClass(/cap-dim/);
  await page.locator('[data-cap-level="none"]').click();
  await page.keyboard.press("/");
  await page.keyboard.type("editor.ts");
  await expect(page.locator('[data-capability="note-export"]')).toHaveClass(/cap-dim/);
  await page.keyboard.press("Enter");
  await expect(page.locator('[data-cap-detail="note-editor"]')).toBeVisible();

  // An area with no code of its own is a search result too.
  await page.locator("[data-cap-search] input").fill("Write and read notes");
  await expect(page.locator("[data-cap-matches]")).toHaveText("1");
  await page.keyboard.press("Enter");
  await expect(page.locator('[data-cap-detail="notes"]')).toBeVisible();
  await page.locator("[data-cap-search] input").fill("");

  // An unclaimed folder tile opens that folder's files.
  await page.locator('[data-cap-folder="src"]').click();
  await expect(page.locator('[data-cap-detail="unclaimed:src"]')).toContainText("legacy.ts");

  // Back follows the URL: the previous selection comes back in the rail.
  await page.locator('[data-capability="note-export"]').click();
  await page.locator('[data-view-option="treemap"]').click();
  await page.goBack();
  await expect(page.locator('[data-cap-detail="note-export"]')).toBeVisible();

  // Picking Treemap on a mapped repo is kept in the URL, so a reload (or a shared link) stays there.
  await page.locator('[data-view-option="treemap"]').click();
  await expect(page).toHaveURL(/view=treemap/);
  await page.reload();
  await expect(page.locator('[data-view-option="treemap"]')).toHaveAttribute("aria-checked", "true", { timeout: 60_000 });
  await page.locator('[data-view-option="capabilities"]').click();
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked");

  const plain = makeRepo(false);
  await page.goto(`/?${new URLSearchParams({ repo: plain })}`);
  await expect(page.locator('[data-view-option="treemap"]')).toHaveAttribute("aria-checked", "true", { timeout: 60_000 });
  // No map: the switch still offers Capabilities, which sizes the job (the fixture's 4 code files, 271 LOC) and links the docs.
  await page.locator('[data-view-option="capabilities"]').click();
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "no-map");
  await expect(page.locator("[data-cap-nomap-loc]")).toContainText("273 LOC in 4 files");
  await expect(page.locator("[data-cap-nomap] a")).toHaveCount(2);
  await page.screenshot({ path: path.join(SHOTS, "capabilities-no-map.png") });
  // #873: the drafting prompt names this repository; a clipboard that refuses shows the prompt to copy by hand.
  await page.evaluate(() => {
    (window as unknown as { copied: string[] }).copied = [];
    navigator.clipboard.writeText = async (t: string) => void (window as unknown as { copied: string[] }).copied.push(t);
  });
  await page.locator("[data-cap-nomap-copy]").click();
  await expect(page.locator("[data-cap-nomap-copy]")).toHaveAttribute("data-cap-nomap-copy", "copied");
  const copied = await page.evaluate(() => (window as unknown as { copied: string[] }).copied);
  expect(copied).toHaveLength(1);
  // The server names the root by its real path (macOS: /private/var for /var), so match the unique temp folder.
  const own = `${path.basename(path.dirname(plain))}/repo. Work in that folder.`;
  expect(copied[0]).toContain(own);
  await page.evaluate(() => {
    navigator.clipboard.writeText = async () => {
      throw new Error("denied");
    };
  });
  await page.locator("[data-cap-nomap-copy]").click();
  await expect(page.locator("[data-cap-nomap-copy]")).toHaveAttribute("data-cap-nomap-copy", "failed");
  await page.screenshot({ path: path.join(SHOTS, "capabilities-no-map-copy-failed.png") });
  expect(await page.locator("[data-cap-nomap-prompt]").inputValue()).toContain(own);
  await expect(page.locator('[data-view-option="capabilities"]')).toHaveAttribute("aria-checked", "true");
  await expect(page.locator("[data-cap-search], [data-cap-rail]")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("one breadcrumb follows the selection, and Escape over the code preview keeps it", async ({ page }) => {
  const mapped = makeRepo(true);
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities" })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });
  const crumbs = page.locator('nav[aria-label="Location"] [data-crumb]');

  // One click on a header selects it and leaves the map alone; the magnifier zooms.
  await page.locator('[data-cap-area="notes"] .cap-area-title').click();
  await expect(page.locator('[data-cap-detail="notes"]')).toBeVisible();
  await expect(page.locator('[data-cap-area="__unclaimed"]')).toBeVisible();
  await page.locator('[data-cap-area="notes"] .cap-area-title').click({ modifiers: ["ControlOrMeta"] });
  await expect(crumbs).toHaveText(["All areas", "Notes"]);
  // A level down shows each capability's files, not its title again.
  await expect(page.locator('[data-cap-file-tile="src/editor.ts"]')).toBeVisible();
  await expect(page.locator('[data-cap-area="note-editor"]')).toBeVisible();
  // One click on a file tile selects its capability and marks the file; only a double-click opens it.
  await page.locator('[data-cap-file-tile="src/editor.ts"]').click();
  await expect(page.locator('[aria-modal="true"]')).toHaveCount(0);
  await expect(page.locator('[data-cap-detail="note-editor"] .rail-file-current [data-file="src/editor.ts"]')).toBeVisible();
  await page.locator('[data-cap-file-tile="src/editor.ts"]').dblclick();
  await expect(page.locator('[aria-modal="true"]')).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator('[data-cap-detail="note-editor"]')).toBeVisible();
  // A file tile's card says what the file says it does.
  await page.locator('[data-cap-file-tile="src/export.ts"]').hover();
  await expect(page.locator('[data-cap-file-card="src/export.ts"]')).toContainText("Writes a note out as Markdown, one line per block.");
  await page.mouse.move(0, 0);
  // Zoomed into Notes, a pick from another area moves the map there, so the selected tile is on screen.
  await page.locator("[data-cap-search] input").fill("Tick a task");
  await page.keyboard.press("Enter");
  await expect(page.locator('[data-cap-ring="task-tick"]')).toBeVisible();
  await expect(crumbs).toHaveText(["All areas", "Tasks", "Tick a task"]);
  // Its test file says what it tests: the suite, its count, then the cases on a click.
  const outline = page.locator('[data-cap-detail="task-tick"] [data-outline]');
  await expect(outline).toContainText("ticking");
  await outline.getByRole("button", { name: "1 test" }).click();
  await expect(outline).toContainText("marks done");
  await page.locator("[data-cap-search] input").fill("");

  // "All areas" is always the first crumb: one click back to the whole map, nothing zoomed or selected.
  await page.locator('nav[aria-label="Location"] [data-crumb="__all"]').click();
  await expect(crumbs).toHaveText(["All areas"]);
  await expect(page.locator("[data-cap-overview]")).toBeVisible();
  await expect(page.locator('[data-cap-area="notes"]')).toBeVisible();

  // Escape closes the code preview only; the rail keeps the capability it showed.
  await page.locator('[data-capability="note-export"]').click();
  await page.locator('[data-cap-detail="note-export"] .rail-file-path').first().click();
  await expect(page.locator('[aria-modal="true"]')).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator('[aria-modal="true"]')).toHaveCount(0);
  await expect(page.locator('[data-cap-detail="note-export"]')).toBeVisible();
  // × on the rail clears the selection without the keyboard.
  await page.locator("[data-rail-clear]").click();
  await expect(page.locator("[data-cap-overview]")).toBeVisible();
});

test("Color by Changes marks what changed since the main branch, and says so when nothing did", async ({ page }) => {
  const mapped = makeRepo(true);
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities" })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });

  // The switch counts each lens before it is picked. Nothing changed yet: the lens says so by name.
  await expect((await lensRow(page, "changed")).locator("[data-cap-lens-count]")).toHaveText("0 changed");
  await pickLens(page, "changed");
  await expect(page).toHaveURL(/color=changed/);
  await expect(page.locator("[data-cap-changed-summary]")).toContainText("No mapped code changed");
  await expect(page.locator("[data-change]")).toHaveCount(0);

  // An uncommitted edit to the export: only its capability lights, and the rail ranks it.
  fs.appendFileSync(path.join(mapped, "src/export.ts"), Array.from({ length: 40 }, (_, i) => `export const y${i} = ${i};`).join("\n") + "\n");
  await page.reload();
  await expect(page.locator('[data-capability="note-export"]')).toHaveAttribute("data-change", "rewritten", { timeout: 60_000 });
  await expect(activeCount(page)).toHaveText("1 changed");
  await expect(page.locator('[data-capability="note-editor"]')).not.toHaveAttribute("data-change", /.+/);
  await expect(page.locator("[data-cap-changed]")).toContainText("Export a note");
  await page.locator('[data-capability="note-export"]').click();
  await expect(page.locator('[data-cap-detail="note-export"] [data-cap-change-line]')).toContainText("of its code changed");
  await expect(page.locator('[data-cap-detail="note-export"] [data-file-badge]')).toHaveText("+40 −0");

  // Weak tests is one click back, and the default lens leaves no trace in the URL.
  await pickLens(page, "weak");
  await expect(page).not.toHaveURL(/color=/);
  await expect(page.locator("[data-change]")).toHaveCount(0);
});

test("narrow views open the overview on demand, and a failed map request says so", async ({ page }) => {
  const mapped = makeRepo(true);
  await page.setViewportSize({ width: 960, height: 800 });
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities" })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });
  // The file tree folds to its rail on Capabilities, so a 960 px window leaves the view under 980 px: the rail waits for a click.
  await expect(page.locator("[data-cap-overview]")).toHaveCount(0);
  await page.locator("[data-cap-rail-toggle]").click();
  await expect(page.locator("[data-cap-weakest]")).toContainText("Export a note");
  await expect(page.locator("[data-cap-errors]")).toContainText("note-export");

  // A slow map request: the placeholders say what is loading, never blank boxes.
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/capabilities?**", async (route) => {
    await held;
    await route.continue();
  });
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities" })}`);
  await expect(page.locator("[data-cap-loading]")).toContainText("Reading the capabilities map", { timeout: 60_000 });
  await page.screenshot({ path: path.join(SHOTS, "capabilities-loading.png") });
  release();
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });
  await expect(page.locator("[data-cap-loading]")).toHaveCount(0);
  await page.unrouteAll({ behavior: "wait" });

  // A request that fails: an explicit Capabilities URL stays and names the failure; a plain URL shows the treemap.
  await page.route("**/api/capabilities**", (route) => route.abort());
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities" })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "unavailable", { timeout: 60_000 });
  await expect(page.locator('[data-view="capabilities"]')).toContainText("could not be read");
  await page.goto(`/?${new URLSearchParams({ repo: mapped })}`);
  await expect(page.locator('[data-view-option="treemap"]')).toHaveAttribute("aria-checked", "true", { timeout: 60_000 });
  await expect(page.locator('[data-view-option="capabilities"]')).toHaveCount(0);
});

test("the inspector lists what a capability uses and what uses it, from the imports", async ({ page }) => {
  const mapped = makeRepo(true);
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities", cap: "note-editor" })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });
  const usedBy = page.locator('[data-cap-detail="note-editor"] [data-cap-links="usedBy"]');
  await expect(usedBy).toBeVisible({ timeout: 60_000 });
  await expect(usedBy.locator("[data-cap-link]")).toHaveCount(2);
  await expect(usedBy.locator('[data-cap-link="task-tick"]')).toContainText("1 import");
  // On the map, the users get a ring and the selection says how many; Show links opens the neighborhood.
  await expect(page.locator('[data-capability="task-tick"]')).toHaveClass(/cap-link-in/);
  await expect(page.locator("[data-cap-link-chip]")).toContainText("2 use it");
  await page.locator("[data-cap-show-links]").click();
  await expect(page).toHaveURL(/links=1/);
  await expect(page.locator('[data-nb-side="in"] [data-nb-tile]')).toHaveCount(2);
  await expect(page.locator("[data-nb-none]")).toContainText("Its code imports no other capability.");
  // Escape goes back to the map and keeps the selection.
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-neighborhood]")).toHaveCount(0);
  await expect(page).not.toHaveURL(/links=1/);
  // Zoomed into Notes, the leaves are boxes of file tiles: the partner's box keeps its ring.
  await page.locator('[data-cap-zoom="notes"]').click();
  await expect(page.locator('[data-cap-area="note-export"]')).toHaveClass(/cap-link-in/);
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities", cap: "note-editor" })}`);
  // An area's label is backed by its capabilities' imports (task-tick imports the editor): it shows on the area.
  await page.locator('[data-cap-area="tasks"] .cap-area-title').click();
  await expect(page.locator('[data-cap-detail="tasks"] [data-cap-labeled]')).toContainText("Ticking a task reads the editor's state.");
  await expect(page.locator('[data-cap-detail="tasks"] [data-cap-label-state]')).toHaveAttribute("data-cap-label-state", "backed");
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities", cap: "note-editor" })}`);
  // A row selects the other end, whose Uses lists the editor.
  await usedBy.locator('[data-cap-link="note-export"]').click();
  await expect(page.locator('[data-cap-detail="note-export"] [data-cap-links="uses"] [data-cap-link="note-editor"]')).toBeVisible();

  // Blast radius counts importers; two is under the mark, and the inspector says how many and from where.
  await expect((await lensRow(page, "blast")).locator("[data-cap-lens-count]")).toHaveText("0 wide");
  await pickLens(page, "blast");
  await expect(page).toHaveURL(/color=blast/);
  await expect(page.locator("[data-lens-level]")).toHaveCount(0);
  await page.locator('[data-capability="note-editor"]').click();
  await expect(page.locator('[data-cap-detail="note-editor"] [data-cap-lead]')).toContainText("2 other capabilities import its code (marked from 10)");

  // Risk reads the scan: small, simple fixtures are low risk, and the lead says why.
  await pickLens(page, "risk");
  await expect(activeCount(page)).toHaveText("0 risky");
  await expect(page.locator('[data-cap-detail="note-editor"] [data-cap-lead]')).toContainText("Low risk");

  // Blast on a selected file counts that file's importers only: Export a note and Tick a task import the editor.
  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities", color: "blast", cap: "note-editor" })}`);
  const detail = page.locator('[data-cap-detail="note-editor"]');
  await expect(detail.locator("[data-cap-lead]")).toContainText("2 other capabilities import its code", { timeout: 60_000 });
  await detail.locator('[data-file="src/editor.ts"]').click();
  await expect(detail.locator("[data-cap-lead]")).toContainText("editor.ts: 2 capabilities import it");
  await expect(page.locator("[data-cap-reach-file]")).toContainText("editor.ts");
  await expect(page.locator('[data-capability="note-export"]')).toHaveClass(/cap-link-in/);
  await page.keyboard.press("Escape");
  await expect(detail.locator("[data-cap-lead]")).toContainText("2 other capabilities import its code");
  // The links picture is of the whole capability: picking a file in it returns to the map and counts the file.
  await page.locator("[data-cap-show-links]").click();
  await expect(page).toHaveURL(/links=1/);
  await detail.locator('[data-file="src/editor.ts"]').click();
  await expect(page).not.toHaveURL(/links=1/);
  await expect(detail.locator("[data-cap-lead]")).toContainText("editor.ts: 2 capabilities import it");
});

test("Changes with follows the selection and ranks what changed in the same commits", async ({ page }) => {
  const mapped = makeRepo(true);
  const git = (...args: string[]) => execFileSync("git", ["-C", mapped, "-c", "user.email=e2e@example.com", "-c", "user.name=e2e", ...args], { stdio: "ignore" });
  // Five commits change the editor and the export together; one changes tasks alone.
  for (let i = 0; i < 5; i++) {
    fs.appendFileSync(path.join(mapped, "src/editor.ts"), `export const k${i} = ${i};\n`);
    fs.appendFileSync(path.join(mapped, "src/export.ts"), `export const k${i} = ${i};\n`);
    // legacy.ts is claimed by no capability: it changes with the editor too.
    fs.appendFileSync(path.join(mapped, "src/legacy.ts"), `export const k${i} = ${i};\n`);
    git("commit", "-qam", `editor and export ${i}`);
  }
  fs.appendFileSync(path.join(mapped, "src/tasks.ts"), "export const lone = 1;\n");
  git("commit", "-qam", "tasks alone");
  // Two unclaimed folders with the same lines and churn: their rings fall on one spot.
  for (const dir of ["spare-a", "spare-b"]) {
    fs.mkdirSync(path.join(mapped, dir));
    fs.writeFileSync(path.join(mapped, dir, "same.ts"), "export const same = 1;\n");
  }
  git("add", "spare-a", "spare-b");
  git("commit", "-qm", "two spare files");

  await page.goto(`/?${new URLSearchParams({ repo: mapped, view: "capabilities", color: "together" })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });
  // Nothing selected: the lens asks for a pick by name, and the switch counts nothing.
  await expect(page.locator("[data-cap-lens-note]")).toContainText("Select a capability");
  await expect(activeCount(page)).toHaveText("–");

  // Tick a task has 2 commits: too little history, said the same way on the switch, the note and the rail.
  await page.locator('[data-capability="task-tick"]').click();
  await expect(page.locator("[data-cap-lens-note]")).toContainText("too little history (2 commits)", { timeout: 30_000 });
  await expect(activeCount(page)).toHaveText("–");
  await expect(page.locator("[data-cap-ranked]")).toHaveCount(0);
  await page.locator('[data-capability="note-editor"]').click();
  await expect(page.locator('[data-capability="note-export"]')).toHaveAttribute("data-lens-level", "often", { timeout: 30_000 });
  await expect(page.locator('[data-capability="task-tick"]')).not.toHaveAttribute("data-lens-level", /.+/);
  await expect(activeCount(page)).toHaveText("1 partner · 1 unclaimed");
  await expect(page.locator('[data-cap-detail="note-editor"] [data-cap-ranked]')).toContainText("Export a note");
  await expect(page.locator('[data-cap-ranked-file="src/legacy.ts"]')).toContainText("unclaimed: legacy.ts");

  // Tests: unclaimed code is counted beside the weak levels and ranked as having no linked tests.
  await pickLens(page, "weak");
  await expect(page.locator('[data-cap-level="unclaimed"]')).toContainText("unclaimed ·");
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-cap-weakest-unclaimed]")).toContainText("no linked tests");
  await page.locator('[data-cap-level="unclaimed"]').click();
  await expect(page.locator('[data-cap-folder="src"]')).toHaveClass(/cap-lit/);
  await expect(page.locator('[data-capability="note-editor"]')).toHaveClass(/cap-dim/);
  // Search under the unclaimed filter counts the folder it lights, and Enter selects it.
  await page.locator('[data-cap-search] input').fill("legacy");
  await expect(page.locator("[data-cap-matches]")).toHaveText("1");
  await page.locator('[data-cap-search] input').press("Enter");
  await expect(page.locator('[data-cap-detail="unclaimed:src"]')).toBeVisible();
  await page.locator('[data-cap-search] input').fill("");
  await page.locator('[data-cap-search] input').blur();
  // The folder, then the Unclaimed group above it.
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(page.locator('[data-cap-detail^="unclaimed"]')).toHaveCount(0);

  // Test gaps: each unclaimed folder is a point at 0 test lines.
  await page.locator("[data-cap-gaps-toggle]").click();
  await expect(page.locator('[data-cap-gaps] [data-point="__unclaimed:src"]')).toHaveCount(1);
  await expect(page.locator("[data-cap-gaps-loose]")).toContainText("3 files, one per folder (3)");
  // Points on one spot: a click lists them, so each folder can be picked.
  const ring = page.locator('[data-cap-gaps] [data-point="__unclaimed:spare-b"]');
  const list = page.locator("[data-point-stack-list]");
  for (const folder of ["spare-a", "spare-b"]) {
    await ring.click({ force: true });
    await list.locator(`[data-point-pick="__unclaimed:${folder}"]`).click();
    await expect(list).toHaveCount(0);
    await expect(page.locator("[data-point-selected]")).toHaveAttribute("data-point-selected", `__unclaimed:${folder}`);
    await page.waitForTimeout(600); // past the double-click window
  }
  // Enter on a row picks that row, not the point selected before.
  await ring.click({ force: true });
  await list.locator('[data-point-pick="__unclaimed:spare-a"]').press("Enter");
  await expect(page.locator("[data-point-selected]")).toHaveAttribute("data-point-selected", "__unclaimed:spare-a");
  await ring.click({ force: true });
  await list.locator('[data-point-pick="__unclaimed:spare-b"]').click();
  await page.waitForTimeout(600);
  // A double-click on the spot opens the selected folder, not another one on it.
  await ring.dblclick({ force: true });
  await expect(page.locator("[data-cap-gaps]")).toHaveCount(0);
  await expect(page.locator('[data-cap-detail="unclaimed:spare-b"]')).toBeVisible();

  // On a narrow view the inspector lies over the plot: a pick leaves it closed, so the spot can list its folders again.
  await page.setViewportSize({ width: 960, height: 800 });
  await page.locator("[data-cap-gaps-toggle]").click();
  // The points settle once the plot has its size; a list opened before that closes with them.
  await expect(async () => {
    await ring.click({ force: true });
    await expect(list).toBeVisible({ timeout: 1000 });
  }).toPass();
  await list.locator('[data-point-pick="__unclaimed:spare-a"]').click();
  await expect(page.locator("[data-point-selected]")).toHaveAttribute("data-point-selected", "__unclaimed:spare-a");
  await expect(page.locator("[data-cap-detail]")).toHaveCount(0);
  await page.waitForTimeout(600);
  await ring.click({ force: true });
  await expect(list).toBeVisible();
  await page.keyboard.press("Escape");
  await page.locator("[data-cap-rail-toggle]").click();
  await expect(page.locator('[data-cap-detail="unclaimed:spare-a"]')).toBeVisible();
});

test("an agent's summary shows as generated, and as may be stale once the file changes", async ({ page }) => {
  const repo = makeRepo(true);
  const editor = path.join(repo, "src/editor.ts");
  const hash = createHash("sha256").update(fs.readFileSync(editor)).digest("hex");
  const answers = path.join(repo, "..", "answers.json");
  fs.writeFileSync(answers, JSON.stringify([{ path: "src/editor.ts", hash, summary: "Holds the editor's numbered values." }]));
  // The same CLI an agent runs, into the cache the e2e server reads.
  execFileSync("uv", ["run", "--directory", path.resolve(here, "../../server"), "srcly", "describe", repo, "--apply", answers], {
    env: { ...process.env, SRCLY_CACHE_DIR: process.env.SRCLY_E2E_CACHE_DIR },
    stdio: "ignore",
  });

  await page.goto(`/?${new URLSearchParams({ repo, cap: "note-editor" })}`);
  const detail = page.locator('[data-cap-detail="note-editor"]');
  await expect(detail.locator('[data-file-desc="src/editor.ts"]')).toContainText("Holds the editor's numbered values.", { timeout: 60_000 });
  await expect(detail.locator('[data-file-desc="src/editor.ts"] [data-file-gen]')).toHaveAttribute("data-file-gen", "current");
  await expect(detail.locator("[data-cap-desc-share]")).toHaveText("Descriptions: 0 of 1 files · 1 generated");

  fs.appendFileSync(editor, "export const added = 1;\n");
  await page.reload();
  await expect(detail.locator('[data-file-desc="src/editor.ts"] [data-file-gen]')).toHaveAttribute("data-file-gen", "stale", { timeout: 60_000 });
  await expect(detail.locator('[data-file-desc="src/editor.ts"]')).toContainText("generated · may be stale");
  await expect(detail.locator("[data-cap-desc-share]")).toHaveText("Descriptions: 0 of 1 files · 1 generated (1 may be stale)");
  await detail.screenshot({ path: path.join(SHOTS, "capabilities-summary-stale.png") });
});

test("a guide from the picker walks its sections in order and dims the rest of the map", async ({ page }) => {
  const repo = makeRepo(true);
  const guide = `title: How a tick reaches the editor
intro: Read the steps in order.
sections:
  - title: Ticking
    text: A tick marks a task done.
    capabilities: [task-tick]
  - title: Reading the editor
    text: The tick reads the editor's values.
    code:
      - path: src/editor.ts
        only: [e2]
`;
  fs.mkdirSync(path.join(repo, "docs/capabilities/guides"), { recursive: true });
  fs.writeFileSync(path.join(repo, "docs/capabilities/guides/ticks.yaml"), guide);

  await page.goto(`/?${new URLSearchParams({ repo })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });
  await page.locator("[data-guide-picker]").click();
  await page.locator('[data-guide-option="ticks"]').click();
  await expect(page).toHaveURL(/guide=ticks/);

  const panel = page.locator('[data-guide-panel="ticks"]');
  await expect(panel.locator(".cap-guide-section-title")).toHaveText(["Ticking", "Reading the editor"]);
  // The guide's capabilities stay lit; the rest of the map dims.
  await expect(page.locator('[data-capability="task-tick"]')).not.toHaveClass(/cap-dim/);
  await expect(page.locator('[data-capability="note-editor"]')).not.toHaveClass(/cap-dim/);
  await expect(page.locator('[data-capability="note-export"]')).toHaveClass(/cap-dim/);
  // Pointing at one section lights only what it walks through.
  await panel.locator('[data-guide-section="0"]').hover();
  await expect(page.locator('[data-capability="note-editor"]')).toHaveClass(/cap-dim/);
  await expect(page.locator('[data-capability="task-tick"]')).not.toHaveClass(/cap-dim/);
  await page.screenshot({ path: path.join(SHOTS, "capabilities-guide.png") });

  // A capability picked from the guide opens in the rail; closing it returns to the guide.
  await panel.locator('[data-guide-cap="task-tick"]').click();
  await expect(page.locator('[data-cap-detail="task-tick"]')).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toBeVisible();
  await panel.locator("[data-guide-close]").click();
  await expect(page.locator('[data-capability="note-export"]')).not.toHaveClass(/cap-dim/);
  await expect(page).not.toHaveURL(/guide=/);
});

const APP = `app:
  title: App
  promise: Run the app end to end.
  tests:
    - path: e2e/app.spec.ts
      scope: subtree

app-ui:
  parent: app
  title: Show the UI
  promise: The pages render the notes.
  implementation: [client/ui.ts]

app-api:
  parent: app
  title: Serve the API
  promise: Answers each request. It reads the store first. It writes a log line last.
  implementation: [server/api.ts]
  tests: [server/api.test.ts]

tools:
  title: Tools
  promise: Scripts for developers.

seed-script:
  parent: tools
  title: Seed the database
  promise: Fills a local database with sample notes.
  state: untested
  reason: A dev script run by hand.
  implementation: [scripts/seed.ts]
`;

/** A repo for the second lens round: an untested node, a subtree test, a long promise, and commits by two authors. */
function makeLensRepo(): string {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-lens2-")), "repo");
  const lines = (n: number, p: string, v = 0) => Array.from({ length: n }, (_, i) => `export const ${p}${i} = ${i + v};`).join("\n") + "\n";
  const write = (rel: string, text: string) => {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.writeFileSync(path.join(dir, rel), text);
  };
  const files: Record<string, string> = {
    "client/ui.ts": lines(120, "u"),
    "server/api.ts": lines(140, "h"),
    "server/api.test.ts": `import { h1 } from "./api";\ntest("answers", () => expect(h1).toBe(1));\n`,
    "scripts/seed.ts": lines(40, "s"),
    "helpers/misc.ts": lines(1, "misc"),
    "e2e/app.spec.ts": `test("app loads", async () => {});\n`,
    "docs/capabilities/app.yaml": APP,
    // Two layers, and a [classes] name that is not a class: a config error the view shows.
    ".github/CODEOWNERS": "server/ @ben\n",
    "srcly.toml": `[layers]\nclient = ["client/**"]\nserver = ["server/**"]\n\n[classes]\nthirdparty = ["scripts/old/**"]\n`,
  };
  for (const [rel, text] of Object.entries(files)) write(rel, text);
  const git = (...args: string[]) => execFileSync("git", ["-C", dir, ...args], { stdio: "ignore" });
  const commit = (who: string, msg: string) => git("-c", `user.email=${who.toLowerCase()}@example.com`, "-c", `user.name=${who}`, "commit", "-qam", msg);
  git("init", "-q", "-b", "main");
  git("add", ".");
  commit("Ana", "init");
  write("client/ui.ts", lines(130, "u", 1));
  commit("Ana", "ui");
  write("server/api.ts", lines(140, "h", 1));
  commit("Ben", "api");
  return dir;
}

test("lens round 2: untested and inherited tests, Map quality, Layer, Ownership, a Changes window and Test gaps", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const repo = makeLensRepo();
  await page.goto(`/?${new URLSearchParams({ repo, view: "capabilities" })}`);
  await expect(page.locator('[data-view="capabilities"]')).toHaveAttribute("data-cap-status", "checked", { timeout: 60_000 });

  // #590: untested on purpose and covered by a parent's subtree test are not "No test".
  await expect(page.locator('[data-capability="seed-script"]')).toHaveAttribute("data-test-level", "untested");
  await expect(page.locator('[data-capability="app-ui"]')).toHaveAttribute("data-test-level", "inherited");
  await page.locator('[data-capability="seed-script"]').click();
  await expect(page.locator('[data-cap-detail="seed-script"] [data-cap-tests-line]')).toHaveText("Untested on purpose: A dev script run by hand.");
  await page.locator('[data-capability="app-ui"]').click();
  const ui = page.locator('[data-cap-detail="app-ui"]');
  await expect(ui.locator("[data-cap-tests-line]")).toHaveText("No test of its own; covered end to end by App");
  await expect(ui.locator("[data-cap-test-split]")).toContainText("inherited: 1 end-to-end lines");
  await expect(ui.locator('[data-cap-inherited-test="e2e/app.spec.ts"]')).toContainText("from App");

  // Map quality: the long promise is the one warning, and the rail lists it as the next fix.
  await page.keyboard.press("Escape");
  await pickLens(page, "quality");
  await expect(activeCount(page)).toHaveText("1 to fix");
  await expect(page.locator('[data-capability="app-api"]')).toHaveAttribute("data-lens-level", "some");
  await expect(page.locator("[data-cap-ranked]")).toContainText("long-promise");
  await page.locator('[data-capability="app-api"]').click();
  await expect(page.locator('[data-cap-detail="app-api"] [data-cap-lead]')).toContainText("long-promise");

  // Layer (#538): each capability takes its largest layer's color, and App spans both layers.
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-cap-config-errors]")).toContainText("thirdparty is not a class");
  await pickLens(page, "layer");
  await expect(activeCount(page)).toHaveText("1 mixed");
  await expect(page.locator('[data-capability="app-ui"]')).toHaveAttribute("data-lens-level", "client");
  await expect(page.locator('[data-capability="app-api"]')).toHaveAttribute("data-lens-level", "server");
  await expect(page.locator('[data-capability="seed-script"]')).not.toHaveAttribute("data-lens-level", /./);
  await expect(page.locator("[data-cap-ranked]")).toContainText("App");

  // Ownership (#539): Ana wrote all of the UI; Ben made 280 of the API's 420 changed lines, and CODEOWNERS names him.
  await pickLens(page, "owner");
  await expect(page.locator('[data-capability="app-ui"]')).toHaveAttribute("data-lens-level", "one");
  await expect(page.locator('[data-capability="app-api"]')).toHaveAttribute("data-lens-level", "most");
  await page.locator('[data-capability="app-api"]').hover();
  const card = page.locator('[data-cap-card="app-api"] [data-cap-lead]');
  await expect(card).toContainText("Ben made 67%");
  await expect(card).toContainText("Ana");
  await expect(card).toContainText("CODEOWNERS: @ben");
  await page.locator("[data-cap-window]").selectOption("30");
  await expect(page).toHaveURL(/capwin=30/);
  await expect(page.locator('[data-capability="app-ui"]')).toHaveAttribute("data-lens-level", "one");

  // Changes over a window (#537): every commit in the last 90 days, not a diff against one base.
  await pickLens(page, "changed");
  await page.locator("[data-cap-since]").selectOption("d90");
  await expect(activeCount(page)).toHaveText("3 changed");
  await expect(page.locator("[data-cap-changed-summary]")).toContainText("in the last 90 days");

  // Test gaps (#537): both coded capabilities churn and link few test lines; the untested script stays off the plot.
  await page.locator("[data-cap-gaps-toggle]").click();
  await expect(page).toHaveURL(/plot=gaps/);
  await expect(page.locator('[data-cap-gaps] [data-point="app-ui"]')).toHaveCount(1);
  await expect(page.locator('[data-cap-gaps] [data-point="seed-script"]')).toHaveCount(0);
  // Only unclaimed source belongs on the plot. CODEOWNERS supplies ownership above.
  await expect(page.locator('[data-cap-gaps] [data-point="__unclaimed:.github"]')).toHaveCount(0);
  await expect(page.locator('[data-cap-gaps] [data-point="__unclaimed:helpers"]')).toHaveCount(1);
  await page.screenshot({ path: path.join(SHOTS, "capabilities-source-gaps.png") });
  await expect(page.locator('[data-cap-quadrant="high_x"]')).toContainText("3");
  await page.locator('[data-cap-gaps-row="app-api"]').click();
  await expect(page.locator('[data-cap-detail="app-api"]')).toBeVisible();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-cap-gaps]")).toHaveCount(0);
  expect(errors).toEqual([]);
});
