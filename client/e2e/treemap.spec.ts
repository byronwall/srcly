// The treemap's click model and inspector: a click selects (the map stays, the inspector shows it,
// the URL keeps it), a double-click acts (zoom, or open the code view), Escape steps back, and the
// breadcrumb's Up button leaves a zoom with no keyboard.
import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(here, "../../engine/examples/symbol-graph");
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

const param = (page: Page, name: string) => new URL(page.url()).searchParams.get(name);
/** A file-tree row by its path under the repo. */
const row = (page: Page, rel: string) => page.locator(`[data-explorer-path="${REPO}/${rel}"]`);

test("a click selects into the inspector; a double-click zooms; Escape steps back", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo: REPO, view: "treemap", at: "src" })}`);
  const inspector = page.locator("[data-treemap-inspector]");
  // Nothing selected: the inspector shows the zoomed folder.
  await expect(inspector.locator("[data-inspector]")).toHaveAttribute("data-inspector", "src");

  // A click on a folder row selects it: the map stays at `src`, the inspector and URL name it.
  await row(page, "src/components").click();
  await expect.poll(() => param(page, "sel")).toBe("src/components");
  expect(param(page, "at")).toBe("src");
  await expect(inspector.locator("[data-inspector]")).toHaveAttribute("data-inspector", "src/components");
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // A file inside: the inspector lists its scopes; a row there selects one.
  await row(page, "src/components/NoteView.tsx").click();
  await expect(inspector.locator("[data-inspector]")).toHaveAttribute("data-inspector-kind", "file");
  await page.screenshot({ path: path.join(SHOTS, "treemap-inspector-file.png") });
  await inspector.locator("[data-inspector-row]").first().click();
  await expect.poll(() => param(page, "sel")).toMatch(/^src\/components\/NoteView\.tsx#/);
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // Escape clears the selection, then zooms out.
  await page.keyboard.press("Escape");
  await expect.poll(() => param(page, "sel")).toBeNull();
  expect(param(page, "at")).toBe("src");
  await page.keyboard.press("Escape");
  await expect.poll(() => param(page, "at")).toBeNull();

  // A double-click zooms into a folder.
  await row(page, "src").dblclick();
  await expect.poll(() => param(page, "at")).toBe("src");
  // The breadcrumb's Up button leaves the zoom without a key.
  await page.locator("[data-crumb-up]").click();
  await expect.poll(() => param(page, "at")).toBeNull();
  await expect(page.locator("[data-crumb-up]")).toBeDisabled();
});

test("the code view opens only from an explicit action", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo: REPO, view: "treemap", at: "src/components", sel: "src/components/NoteView.tsx" })}`);
  const inspector = page.locator("[data-treemap-inspector]");
  await expect(inspector.locator("[data-inspector]")).toHaveAttribute("data-inspector", "src/components/NoteView.tsx");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await inspector.locator("[data-inspector-open]").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  // Escape closes the code view and keeps the selection.
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(param(page, "sel")).toBe("src/components/NoteView.tsx");
  // × on the inspector clears the selection without the keyboard, like the Capabilities rail.
  await inspector.locator("[data-rail-clear]").click();
  await expect.poll(() => param(page, "sel")).toBeNull();
  await expect(inspector.locator("[data-inspector]")).toHaveAttribute("data-inspector", "src/components");
});

test("the code view is a place in the URL: a reload reopens it, Back and Escape close it", async ({ page }) => {
  await page.goto(`/?${new URLSearchParams({ repo: REPO, view: "treemap", at: "src/components", sel: "src/components/NoteView.tsx" })}`);
  const inspector = page.locator("[data-treemap-inspector]");
  // Select a scope of the file, then open its code from the inspector.
  await inspector.locator("[data-inspector-row]").first().click();
  await expect.poll(() => param(page, "sel")).toMatch(/^src\/components\/NoteView\.tsx#/);
  await inspector.locator("[data-inspector-open]").click();
  const code = page.locator("[data-code-file]");
  await expect(code).toBeVisible();
  await expect.poll(() => param(page, "code")).toBe(param(page, "sel"));
  const file = await code.getAttribute("data-code-file");
  const start = await code.getAttribute("data-code-start");
  expect(file).toBe(`${REPO}/src/components/NoteView.tsx`);
  expect(Number(start)).toBeGreaterThan(0);

  // A reload reopens the same file on the same lines.
  await page.reload();
  await expect(code).toHaveAttribute("data-code-file", file!);
  await expect(code).toHaveAttribute("data-code-start", start!);
  await page.screenshot({ path: path.join(SHOTS, "code-view-reloaded.png") });

  // Back closes it; Forward opens it again.
  await page.goBack();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(param(page, "code")).toBeNull();
  await page.goForward();
  await expect(code).toHaveAttribute("data-code-start", start!);

  // Escape closes it and clears the parameter; the selection stays.
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect.poll(() => param(page, "code")).toBeNull();
  expect(param(page, "sel")).toMatch(/^src\/components\/NoteView\.tsx#/);
});

test("same-named callbacks are separate: selecting the second one opens its own lines", async ({ page }) => {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-same-name-"));
  fs.writeFileSync(
    path.join(repo, "App.tsx"),
    `export function App({ a, b, c }: any) {
  useEffect(() => {
    if (a) return;
    b();
  }, [a]);
  useEffect(() => {
    if (a && b) c();
    else if (b || c) a();
    for (const x of c) if (x) b(x);
  }, [b]);
  return a;
}
`,
  );
  await page.goto(`/?${new URLSearchParams({ repo, view: "treemap", at: "App.tsx" })}`);
  const inspector = page.locator("[data-treemap-inspector]");
  // The file's complexity names the second effect (line 6): select it, then open its code.
  await inspector.locator("[data-inspector-witness]").click();
  await expect.poll(() => param(page, "sel")).toBe("App.tsx#App::useEffect(ƒ)@6");
  await inspector.locator("[data-inspector-open]").click();
  const code = page.locator("[data-code-file]");
  await expect(code).toHaveAttribute("data-code-start", "6");
  await page.reload();
  await expect(code).toHaveAttribute("data-code-start", "6");

  // A notice lives 4 s (App.tsx). The checks below are about its words and its place, not how long it lasts,
  // and on a loaded machine the code viewer can take that long to open: keep it up.
  await page.addInitScript(() => {
    const later = window.setTimeout.bind(window);
    window.setTimeout = ((run: TimerHandler, ms?: number) => later(run, ms === 4000 ? 600_000 : ms)) as typeof window.setTimeout;
  });

  // A link whose line no callback starts on now could mean either, or a deleted one: nothing is picked.
  const stale = "App.tsx#App::useEffect(ƒ)@9";
  await page.goto(`/?${new URLSearchParams({ repo, view: "treemap", at: "App.tsx", sel: stale })}`);
  await expect.poll(() => param(page, "sel")).toBeNull();
  await expect(page.getByText("nothing is selected")).toBeVisible();
  // A stale zoom shows the function around them, and the code open over it shows the whole file.
  await page.goto(`/?${new URLSearchParams({ repo, view: "treemap", at: stale, code: stale })}`);
  await expect.poll(() => param(page, "at")).toBe("App.tsx#App");
  await expect(code).toBeVisible();
  await expect(code).not.toHaveAttribute("data-code-start", /./);
  // The notice names both, and the link stops naming the callback.
  await expect(page.getByText("showing App.tsx#App, the code is the whole file")).toBeVisible();
  expect(param(page, "code")).toBe("App.tsx");
  // The same when only the code names it: the zoom still resolves.
  await page.goto(`/?${new URLSearchParams({ repo, view: "treemap", at: "App.tsx", code: stale })}`);
  await expect.poll(() => param(page, "code")).toBe("App.tsx");
  await expect(page.getByText(`${stale} isn't in this scan; the code is the whole file`)).toBeVisible();
  // Readable over the code view, not under its backdrop: a trial click checks that nothing covers it.
  await page.getByRole("alert").getByRole("button", { name: "Dismiss" }).click({ trial: true });
  await expect(code).not.toHaveAttribute("data-code-start", /./);
});

test("a link to a repeated CSS rule that moved says the rule is gone, and drops the selection", async ({ page }) => {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-css-"));
  const rule = ".pill::before {\n  color: red;\n}\n";
  const css = path.join(repo, "style.css");
  fs.writeFileSync(css, `${rule}\n\n\n\n${rule}`);
  const saved = "style.css#.pill::before@8";
  const link = `/?${new URLSearchParams({ repo, view: "treemap", at: "style.css", sel: saved, code: saved })}`;
  await page.goto(link);
  const code = page.locator("[data-code-file]");
  await expect(code).toHaveAttribute("data-code-start", "8");
  expect(param(page, "sel")).toBe(saved);

  fs.writeFileSync(css, `${rule}\n${rule}`);
  await page.goto(link);
  await expect.poll(() => param(page, "sel")).toBeNull();
  await expect(page.getByText(`${saved} isn't in this scan; nothing is selected, the code is the whole file`)).toBeVisible();
  expect(param(page, "code")).toBe("style.css");
  await expect(code).not.toHaveAttribute("data-code-start", /./);
});
