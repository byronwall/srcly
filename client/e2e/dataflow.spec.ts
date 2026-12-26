// Data flow smoke on engine/examples/solid-route with the real engine (T6):
// the route picker, origin select, reach (R), the inspector (I), an anchor
// from the code viewer, the import-graph and treemap menus, and dark mode.
// Each step leaves a screenshot in tmp/e2e so a PR can attach it.
import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(here, "../../engine/examples/solid-route");
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

const url = (params: Record<string, string>) => `/?${new URLSearchParams({ repo: REPO, ...params })}`;
const shot = (page: Page, name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
/**
 * The status line under the canvas: a route's counts, or an anchor's. A route's backbone already counts its
 * occurrences while no box is drawn; wait for "origins", which only the complete graph names, before reading boxes.
 */
const status = (page: Page) => page.getByText(/\d+ occurrences · \d+ boundaries|\d+ upstream · \d+ downstream/).first();
/** A drawn box by its label text. */
const box = (page: Page, label: string) => page.locator("[data-box]").filter({ hasText: label }).first();
/** A drawn box by the start of its full label: the drawn text truncates to the font's width, which differs by platform. */
const boxLabelled = (page: Page, label: string) => page.locator(`[data-box][data-label^="${label}"]`).first();

test("Inspect value flow opens the NoteView title ledger from the source menu", async ({ page }) => {
  const repo = path.resolve(here, "../../engine/examples/symbol-graph");
  await page.goto(url({ repo, view: "treemap", at: "src/components" }));
  await page.getByRole("treeitem", { name: /NoteView\.tsx/ }).click();
  // A click selects; the inspector's Open shows the code.
  await page.locator("[data-inspector-open]").click();
  const dialog = page.getByRole("dialog");
  const line = dialog.locator("span.line").filter({ hasText: "props.note.title" });
  await line.scrollIntoViewIfNeeded();
  // A caret inside `note` offers both the whole-object and title expressions.
  // A DOM range makes this independent of syntax token and font boundaries.
  const point = await line.evaluate((el) => {
    let offset = el.textContent!.indexOf("props.note.title") + "props.no".length;
    const text = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let node = text.nextNode(); node; node = text.nextNode()) {
      if (offset < node.textContent!.length) {
        const range = document.createRange();
        range.setStart(node, offset);
        range.setEnd(node, offset + 1);
        const { x, y, width, height } = range.getBoundingClientRect();
        return { x: x + width / 2, y: y + height / 2 };
      }
      offset -= node.textContent!.length;
    }
    throw new Error("NoteView title expression is not rendered");
  });
  await page.mouse.click(point.x, point.y, { button: "right" });
  await page.locator("[data-inspect-menu][role=menu]").getByRole("menuitem", { name: /Inspect value flow/ }).click();
  const response = page.waitForResponse((res) => res.url().endsWith("/api/dataflow/value-flow") && res.request().method() === "POST");
  await page.getByRole("listbox", { name: "Pick an expression" }).getByText("props.note.title", { exact: true }).click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect((await result.json()).ledger.selection.text).toBe("props.note.title");
  const ledger = dialog.getByRole("region", { name: "Value flow" });
  await expect(ledger).toContainText("props.note.title");
  await expect(ledger.getByRole("listitem").first()).toContainText("Input");

  // A witness in another file opens that file at its line, and the ledger stays.
  const elsewhere = ledger.locator('[data-ledger-row][data-row-file$="/src/server/notes.ts"]').first();
  await expect(elsewhere).toBeEnabled();
  const rowLine = Number(await elsewhere.getAttribute("data-row-line"));
  await elsewhere.click();
  await expect(dialog.locator("[data-code-file]")).toHaveAttribute("data-code-file", /\/src\/server\/notes\.ts$/);
  await expect(dialog.locator(`span.line.metric-hit-current[data-line="${rowLine}"]`)).toBeVisible();
  await expect(ledger).toContainText("props.note.title");
  await shot(page, "ledger-cross-file-witness");
});

test.describe("Flow across folders", () => {
  const otherRepo = path.resolve(here, "../../engine/examples/bad-ish-solid");
  const originalAnchor = "src/components/ViewerCard.tsx@ViewerCard:3";

  for (const mode of ["route", "anchor"] as const) {
    test(`folder switch drops the old ${mode}; Back restores it`, async ({ page }) => {
      const compare: Record<string, string> = mode === "route" ? { flow: "/records", lens: "components" } : { anchor: originalAnchor, dir: "backward" };
      const graphEndpoint = mode === "route" ? "route-graph" : "anchor-graph";
      const requests: { root: string | null; endpoint: string }[] = [];
      page.on("request", (request) => {
        const target = new URL(request.url());
        const endpoint = target.pathname.split("/").at(-1)!;
        if (!target.pathname.startsWith("/api/dataflow/") || !["routes", "route-surface", "route-graph", "anchor-graph"].includes(endpoint)) return;
        const root = request.method() === "POST" ? request.postDataJSON()?.path ?? null : target.searchParams.get("path");
        requests.push({ root, endpoint });
      });
      // Hold the old root's first graph reply until the new root has settled.
      let release!: () => void;
      const held = new Promise<void>((resolve) => { release = resolve; });
      const graphPattern = `**/api/dataflow/${graphEndpoint}*`;
      await page.route(graphPattern, async (route) => {
        await held;
        await route.fulfill({ status: 503, json: { detail: "late old-root test response" } });
      }, { times: 1 });
      const oldGraph = page.waitForRequest((r) => new URL(r.url()).pathname.endsWith(`/dataflow/${graphEndpoint}`));
      await page.goto(url({ view: "graph", ...compare }));
      await oldGraph;
      const folder = page.getByRole("button", { name: "Switch folder, rescan, or open a recent one" });
      await folder.click();
      await page.getByRole("textbox", { name: "Folder to analyze" }).fill(otherRepo);
      await page.getByRole("button", { name: "Analyze", exact: true }).click();
      await expect(page).toHaveURL((u) => u.searchParams.get("repo") === otherRepo && u.searchParams.get("flow") === "" && !u.searchParams.has("anchor") && !u.searchParams.has("lens"));
      const empty = page.locator("[data-start-list]");
      await expect(empty).toBeVisible();
      const oldReply = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith(`/dataflow/${graphEndpoint}`) && r.status() === 503);
      release();
      await (await oldReply).finished();
      await expect(empty).toHaveCount(1);
      await expect(page.getByText("late old-root test response", { exact: false })).toHaveCount(0);
      await expect(page.locator("[data-box]")).toHaveCount(0);
      await expect(page.getByLabel("Data flow inspector")).toHaveCount(0);
      expect(requests.filter((r) => r.root === otherRepo).map((r) => r.endpoint)).toEqual(["routes"]);

      await page.goBack();
      await expect(page).toHaveURL((u) => u.searchParams.get("repo") === REPO && Object.entries(compare).every(([k, v]) => u.searchParams.get(k) === v));
      await expect(status(page)).toContainText(mode === "route" ? "4 origins" : "upstream", { timeout: 90_000 });
      await page.goForward();
      await expect(empty).toBeVisible();
      await expect(page.locator("[data-box]")).toHaveCount(0);
    });
  }
});

test("typing in the start list filters it", async ({ page }) => {
  await page.goto(url({ view: "graph", flow: "" }));
  const search = page.locator("[data-start-list] [data-start-search]");
  const rows = page.locator("[data-start-list] [role=option]");
  await expect(rows.nth(1)).toBeVisible({ timeout: 90_000 });
  const all = await rows.count();
  await search.pressSequentially("ViewerCard");
  await expect(search).toHaveValue("ViewerCard");
  await expect.poll(() => rows.count()).toBeLessThan(all);
});

test("trace question keeps a notes field and its source on return", async ({ page }) => {
  const notesRepo = path.resolve(here, "../../engine/examples/symbol-graph");
  const field = "src/components/NoteView.tsx:7:50-7:66";
  await page.goto(url({ repo: notesRepo, view: "graph", anchor: field, dir: "backward" }));
  const question = page.getByRole("region", { name: "Trace question" });
  await expect(question).toContainText("Source expression");
  await expect(question).toContainText("props.note.title");
  await expect(question.locator("[data-trace-direct-read]")).toBeVisible({ timeout: 60_000 });
  await expect(question).toContainText("not the field’s earlier producer");
  await expect(question).not.toContainText("tags");
  await question.locator("[data-trace-witness]").first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("span.line").filter({ hasText: "props.note.title" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL((u) => u.searchParams.get("anchor") === field && u.searchParams.get("dir") === "backward");
  await expect(question.locator("[data-trace-direct-read]")).toBeVisible();

  // Tags is legitimate evidence if that is the selected expression, not a
  // blanket word filter to make the preceding title assertion pass.
  await page.goto(url({ repo: notesRepo, view: "graph", anchor: "src/components/NoteView.tsx:8:45-8:60", dir: "backward" }));
  await expect(question).toContainText("props.note.tags");
  await expect(question.locator("[data-trace-direct-read]")).toBeVisible({ timeout: 60_000 });
});

test.describe("Data flow on solid-route", () => {
  test("a failed new anchor request does not redisplay the previous graph", async ({ page }) => {
    const originalAnchor = "src/components/ViewerCard.tsx@ViewerCard:3";
    await page.goto(url({ view: "graph", anchor: originalAnchor, dir: "backward" }));
    await expect(status(page)).toContainText("upstream", { timeout: 90_000 });
    await page.locator('[data-box][data-label="viewer"]').first().click();
    const trace = page.getByLabel("Data flow inspector").locator("[data-trace-from]");
    await expect(trace).toBeVisible();
    await page.route("**/api/dataflow/anchor-graph", (route) => route.fulfill({
      status: 404, contentType: "application/json", body: JSON.stringify({ detail: "No program element test-missing-anchor" }),
    }));
    // Re-anchoring is navigation; the direction toggle only replaces the current entry.
    await trace.click();
    await expect(page).toHaveURL(/anchor=[^&]*%40el%3A/);
    await expect(page.getByText(/Anchor graph failed.*test-missing-anchor/)).toBeVisible();
    await expect(page.locator("[data-box]")).toHaveCount(0);
    await expect(page.getByLabel("Data flow inspector")).toHaveCount(0);
    await page.unroute("**/api/dataflow/anchor-graph");
    await page.goBack();
    await expect(page).toHaveURL((url) => url.searchParams.get("anchor") === originalAnchor && url.searchParams.get("dir") === "backward");
    await expect(page.locator("[data-box]").first()).toBeVisible({ timeout: 90_000 });
  });

  test("switches trace direction without stale canvas work", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(url({ view: "graph", anchor: "src/components/ViewerCard.tsx@ViewerCard:3", dir: "forward" }));
    await expect(page.locator("[data-box]").first()).toBeVisible({ timeout: 90_000 });
    const before = await page.locator("[data-generation]").textContent();
    for (const direction of ["backward", "both", "forward"]) {
      const response = page.waitForResponse((reply) => reply.url().includes("/api/dataflow/anchor-graph") && reply.request().method() === "POST");
      await page.locator(`[data-trace-direction="${direction}"]`).click();
      expect((await response).status()).toBe(200);
      await expect(page.locator(`[data-trace-direction="${direction}"]`)).toHaveAttribute("aria-checked", "true");
      await expect(page.locator("[data-box]").first()).toBeVisible();
    }
    await expect(page.locator("[data-generation]")).toHaveText(before!);
    await shot(page, "trace-direction-restored");
    expect(errors).toEqual([]);
  });

  test("route graph: picker, origin select, reach and the inspector", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records", lens: "components" }));
    // The backbone may draw first; the complete graph is the one with origins.
    await expect(status(page)).toContainText("4 origins", { timeout: 90_000 });
    await expect(status(page)).not.toContainText("backbone");
    await shot(page, "route-graph");

    // The start list opens on `/` and closes on Escape.
    await page.keyboard.press("/");
    await expect(page.getByRole("dialog", { name: "Start a data flow" })).toBeVisible();
    await expect(page.getByRole("dialog", { name: "Start a data flow" })).toContainText("/records");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "Start a data flow" })).toBeHidden();

    // Selecting an origin lights its proven destinations and lands in the URL.
    const origin = page.getByLabel("Origin whose proven destinations light up");
    const options = await origin.locator("option").allTextContents();
    const viewer = options.find((text) => text.includes("loadViewer"));
    expect(viewer, options.join(" | ")).toBeTruthy();
    await origin.selectOption({ label: viewer! });
    await expect(page).toHaveURL(/field=/);
    await shot(page, "route-origin-lit");

    // A click selects a box; R cycles the reach mode; I hides and shows the inspector.
    await box(page, "RecordTable").click();
    await expect(page.getByText("Selected box")).toBeVisible();
    await page.keyboard.press("r");
    await expect(page.getByRole("radiogroup", { name: "Reach direction" })).toBeVisible();
    await shot(page, "route-reach");
    const inspector = page.getByTitle("Show or hide the inspector (I)");
    await expect(inspector).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("i");
    await expect(inspector).toHaveAttribute("aria-pressed", "false");
    await page.keyboard.press("i");
    await expect(inspector).toHaveAttribute("aria-pressed", "true");
  });

  test("a page route opens on its component's data, and the lens switch shows its render tree", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records" }));
    await expect(page).toHaveURL(/anchor=.*RecordsRoute.*dir=forward/);
    await expect(status(page)).toContainText("downstream", { timeout: 90_000 });
    const lens = page.getByRole("radiogroup", { name: "Route lens" });
    await expect(lens.getByRole("radio", { name: "Data" })).toHaveAttribute("aria-checked", "true");
    await shot(page, "route-data");
    await lens.getByRole("radio", { name: "Components" }).click();
    await expect(page).toHaveURL(/lens=components/);
    await expect(status(page)).toContainText("4 origins", { timeout: 90_000 });
    await page.getByRole("radiogroup", { name: "Route lens" }).getByRole("radio", { name: "Data" }).click();
    await expect(page).toHaveURL(/anchor=.*RecordsRoute/);
  });

  test("a route's data trace draws its own component and folds each other component into one box that opens in place", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records" }));
    // Every step the engine walked: the symbol view's first screen fits without folding.
    await expect(page.getByRole("radio", { name: "Steps" })).toBeVisible({ timeout: 90_000 });
    await page.getByRole("radio", { name: "Steps" }).click();
    await expect(page).toHaveURL(/model=steps/);
    await expect(status(page)).toContainText("components folded", { timeout: 90_000 });
    // The route's own frame is drawn: its resource and what it renders.
    await expect(boxLabelled(page, "createResource(loadViewer)")).toBeVisible();
    const folded = page.locator("[data-box][data-expandable]");
    await expect.poll(() => folded.count()).toBeGreaterThan(1);
    await shot(page, "route-data-folded");
    const drawn = await page.locator("[data-box]").count();
    const first = folded.first();
    const id = (await first.getAttribute("data-box"))!;
    // One Shift-click opens the component in place.
    await first.click({ modifiers: ["Shift"] });
    await expect.poll(() => new URL(page.url()).searchParams.get("open")?.split(",") ?? []).toContain(id);
    await expect(page.locator(`[data-box="${id}"]`)).toHaveCount(0);
    await expect.poll(() => page.locator("[data-box]").count()).toBeGreaterThan(drawn);
    await shot(page, "route-data-opened");
  });

  test("anchor from the code viewer: trace where a prop read goes", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records", lens: "components" }));
    await expect(status(page)).toContainText("4 origins", { timeout: 90_000 });
    // Double-click opens the box's code in the viewer: the render slot sits in ViewerCard.tsx.
    await boxLabelled(page, "props.viewer?.name").dblclick();
    const line = page.locator("span.line").filter({ hasText: "props.viewer?.name" }).first();
    await expect(line).toBeVisible();
    await line.getByText("props.viewer?.name").click({ button: "right" });
    const menu = page.locator("[data-inspect-menu][role=menu]");
    await expect(menu).toBeVisible();
    await menu.getByRole("menuitem", { name: /Trace where it goes/ }).click();
    // One candidate traces at once; several open the picker, where the first one will do.
    await page.waitForURL(/anchor=/, { timeout: 15_000 }).catch(async () => {
      await page.getByRole("listbox", { name: "Pick an expression" }).getByRole("option").first().click();
    });
    await expect(page).toHaveURL(/anchor=/);
    await expect(status(page)).toContainText("downstream");
    await shot(page, "anchor-from-code");
  });

  test("whole-file code waits for a function selection before requesting effects", async ({ page }) => {
    const requests: number[] = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/api/dataflow/function-effects")) requests.push(request.postDataJSON().line);
    });
    await page.goto(url({ view: "treemap", at: "src/components" }));
    await page.getByRole("treeitem", { name: /ViewerCard\.tsx/ }).click();
    // A click selects; the inspector's Open shows the code.
    await page.locator("[data-inspector-open]").click();
    const dialog = page.getByRole("dialog");
    const effects = dialog.getByLabel("Function effects");
    await expect(effects).toHaveAttribute("data-effects-state", "unselected");
    await expect(effects).toContainText("Choose a function from the outline");
    expect(requests).toEqual([]);

    await dialog.getByRole("button", { name: "Outline", exact: true }).click();
    await page.getByPlaceholder("Go to symbol…").fill("ViewerCard");
    // Each function row shows its source span and its CCN (#878).
    const first = page.getByRole("listbox").locator('[data-row="0"]');
    await expect(first.locator("[data-outline-lines]")).toHaveAttribute("data-outline-lines", /^\d+$/);
    await expect(first.locator("[data-outline-ccn]")).toHaveAttribute("data-outline-ccn", /^\d+$/);
    // #879: the Exported chip is always in the header; it enables once the symbol index answers.
    await expect(page.locator("[data-outline-exported-filter]")).toBeVisible();
    await page.getByRole("listbox").locator('[data-row="0"]').click();
    await expect(effects).toContainText(/Closed|known effect/);
    await expect(effects).toContainText("ViewerCard");
    expect(requests).toEqual([3]);

    await dialog.getByRole("button", { name: "Outline", exact: true }).click();
    // Reopening clears the search, so row 0 is the whole-file entry again.
    await expect(page.getByPlaceholder("Go to symbol…")).toHaveValue("");
    await page.getByRole("listbox").locator('[data-row="0"]').click();
    await expect(effects).toHaveAttribute("data-effects-state", "unselected");
    expect(requests).toEqual([3]);
  });

  test("a selected box in anchor mode shows what its function touches", async ({ page }) => {
    await page.goto(url({ view: "graph", anchor: "src/components/ViewerCard.tsx@ViewerCard:3" }));
    await expect(status(page)).toContainText("upstream", { timeout: 90_000 });
    await box(page, "ViewerCard").click();
    const effects = page.getByLabel("Function effects");
    await expect(effects).toContainText("ViewerCard", { timeout: 60_000 });
    // A component that only renders props is closed under the assumptions, and says so.
    await expect(effects).toContainText(/Closed|known effect/);
    await effects.getByRole("button", { name: /assumptions/ }).click();
    await expect(effects).toContainText("intrinsics");
    await shot(page, "effects-inspector");
  });

  test("a lit edge, clicked, lists its steps in order in the inspector", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records", lens: "components" }));
    await expect(status(page)).toContainText("occurrences", { timeout: 90_000 });
    await page.getByLabel("Origin whose proven destinations light up").selectOption({ label: "createResource(loadViewer)" });
    await expect(page.getByText(/reaches \d+ proven/)).toBeVisible({ timeout: 90_000 });
    // A lit edge that opens its steps. The click goes to the edge itself: where it is drawn
    // depends on the platform's fonts, and a box may sit over any given point of it.
    await page.locator("path[data-edge][data-active][data-selectable]").first().dispatchEvent("click");
    const inspector = page.getByLabel("Data flow inspector");
    await expect(inspector).toContainText("Selected edge");
    await expect(inspector.getByRole("region", { name: "Trace question" })).toContainText("Selected route origin");
    await expect(inspector).toContainText(/\d+ steps/, { timeout: 60_000 });
    await expect(inspector).toContainText("origin");
    const rows = inspector.locator("ol li");
    expect(await rows.count()).toBeGreaterThan(1);
    // The last step is where the edge ends; opening a step is a click on its row.
    await expect(rows.last()).toContainText(/terminal|boundary/);
    await shot(page, "edge-steps");
    await page.keyboard.press("Escape");
    await expect(inspector).not.toContainText("Selected edge");
  });

  test("an unanswered route edge does not inherit the previous explanation", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records", lens: "components" }));
    await expect(status(page)).toContainText("occurrences", { timeout: 90_000 });
    await page.getByLabel("Origin whose proven destinations light up").selectOption({ label: "createResource(loadViewer)" });
    await expect(page.getByText(/reaches \d+ proven/)).toBeVisible({ timeout: 90_000 });
    const edges = page.locator("path[data-edge][data-active][data-selectable]");
    const inspector = page.getByLabel("Data flow inspector");
    const rows = inspector.locator("ol li");
    await edges.first().dispatchEvent("click");
    await expect(rows.first()).toBeVisible({ timeout: 60_000 });

    let resume!: () => void;
    const held = new Promise<void>((resolve) => { resume = resolve; });
    await page.route("**/api/dataflow/route-path?*", async (route) => {
      await held;
      await route.fulfill({ status: 503, json: { detail: "route edge test unavailable" } });
    }, { times: 1 });
    try {
      const request = page.waitForRequest((r) => new URL(r.url()).pathname.endsWith("/dataflow/route-path"));
      await edges.nth(1).dispatchEvent("click");
      await request;
      await expect(inspector).toContainText("Explaining the edge");
      await expect(rows).toHaveCount(0);
      const response = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith("/dataflow/route-path") && r.status() === 503);
      resume();
      await response;
      await expect(inspector).not.toContainText("Explaining the edge");
      await expect(rows).toHaveCount(0);
    } finally {
      resume();
    }
  });

  test("Return restores the place as it was left: camera, selection, metric", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records", lens: "components" }));
    await expect(status(page)).toContainText("4 origins", { timeout: 90_000 });
    const svg = page.getByLabel("Dependency graph");
    const camera = svg.locator("> g[transform]").first();
    // Leave the route graph as a particular place: zoomed in, a box selected, another metric.
    // The render slot in ViewerCard.tsx: O opens that file, where the trace starts.
    // Zoom at that box, so it stays under the pointer and clear of the status bar.
    const slot = boxLabelled(page, "props.viewer?.name");
    const at = (await slot.boundingBox())!;
    await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2);
    await page.mouse.wheel(0, -400);
    await page.waitForTimeout(400);
    await slot.click();
    await expect(svg.locator("[data-selected-ring]")).toHaveCount(1);
    const metricButton = page.getByRole("button", { name: /^Color/ });
    await metricButton.click();
    const option = page.getByRole("listbox", { name: "Color" }).locator("[role=option][aria-selected=false]").first();
    const metricLabel = (await option.locator("span").nth(1).textContent())!.trim();
    await option.click();
    await expect(metricButton).toContainText(metricLabel);
    const left = (await camera.getAttribute("transform"))!;
    expect(left).not.toBe("");
    // Trace into anchor mode from the code viewer: an in-app move, so a Back step. O opens the selected box's code and keeps it selected.
    await page.keyboard.press("o");
    const line = page.locator("span.line").filter({ hasText: "props.viewer?.name" }).first();
    await expect(line).toBeVisible();
    await line.getByText("props.viewer?.name").click({ button: "right" });
    await page.locator("[data-inspect-menu][role=menu]").getByRole("menuitem", { name: /Trace where it goes/ }).click();
    await page.waitForURL(/anchor=/, { timeout: 15_000 }).catch(async () => {
      await page.getByRole("listbox", { name: "Pick an expression" }).getByRole("option").first().click();
    });
    await expect(status(page)).toContainText("downstream", { timeout: 90_000 });
    await page.keyboard.press("Escape");
    await expect(svg.locator("[data-selected-ring]")).toHaveCount(0);
    // Return: the route graph, zoomed and selected as it was left, with the metric it was left with.
    await page.getByRole("button", { name: "Return" }).click();
    await expect(page).toHaveURL(/flow=%2Frecords/);
    await expect(page).not.toHaveURL(/anchor=/);
    // The trace started in the code view, which is a place in the URL: Return reopens it over the graph.
    await expect(page).toHaveURL(/code=/);
    await expect(page.locator("[data-code-file]")).toBeVisible();
    await expect(status(page)).toContainText("4 origins", { timeout: 90_000 });
    await expect(camera).toHaveAttribute("transform", left);
    await expect(svg.locator("[data-selected-ring]")).toHaveCount(1);
    await expect(metricButton).toContainText(metricLabel);
    await shot(page, "returned");
    // Forward lands on the anchor again, plain. (Focus is in the code view, which keeps its arrow keys.)
    await page.goForward();
    await expect(page).toHaveURL(/anchor=/);
    await expect(status(page)).toContainText("downstream", { timeout: 90_000 });
  });

  test("the Recent menu lists the anchors and routes traced in this tab, and walks back to one", async ({ page }) => {
    await page.goto(url({ view: "graph", anchor: "src/components/ViewerCard.tsx@ViewerCard:3", dir: "forward" }));
    await expect(status(page)).toContainText("downstream", { timeout: 90_000 });
    // The start list is an in-app move: a second place in this tab.
    await page.getByRole("button", { name: /^Start/ }).first().click();
    // A page route opens on its component's data; its render tree is one click away.
    await page.getByRole("dialog", { name: "Start a data flow" }).getByRole("option", { name: /\/records/ }).click();
    await expect(page).toHaveURL(/anchor=.*RecordsRoute/);
    await page.getByRole("radiogroup", { name: "Route lens" }).getByRole("radio", { name: "Components" }).click();
    await expect(status(page)).toContainText("4 origins", { timeout: 90_000 });
    await page.getByRole("button", { name: "Recent anchors and routes" }).click();
    const menu = page.getByRole("menu", { name: "Recent anchors and routes" });
    await expect(menu).toBeVisible();
    const items = menu.getByRole("menuitem");
    await expect(items).toHaveCount(3);
    await expect(items.nth(0)).toContainText("/records");
    await expect(items.nth(1)).toContainText("RecordsRoute");
    await expect(items.nth(2)).toContainText("ViewerCard");
    await expect(items.nth(2)).toContainText("to");
    await expect(items.nth(2)).toContainText("src/components/ViewerCard.tsx");
    await shot(page, "recent-menu");
    await items.nth(2).click();
    await expect(page).toHaveURL(/anchor=.*ViewerCard/);
    await expect(status(page)).toContainText("downstream", { timeout: 90_000 });
    // Forward and Return walk the same history.
    await page.getByRole("button", { name: "Return" }).click();
    await expect(page).toHaveURL(/flow=route/);
    await expect(page).not.toHaveURL(/anchor=/);
    await page.getByRole("button", { name: "Forward" }).click();
    await expect(page).toHaveURL(/anchor=.*ViewerCard/);
  });

  test("a folder anchor fans out to its exports; an export opens in place into its own trace", async ({ page }) => {
    await page.goto(url({ view: "graph", anchor: "src/components@*", dir: "forward" }));
    const footer = page.getByText(/\d+ exports in \d+ files · \d+ traceable/).first();
    await expect(footer).toBeVisible({ timeout: 90_000 });
    await expect(footer).toContainText("0 opened");
    await expect(box(page, "ViewerCard")).toBeVisible();
    await expect(box(page, "MetricCard")).toBeVisible();
    await shot(page, "folder-anchor");
    // Shift-click opens the export in place: its forward trace, in a frame of its own.
    await box(page, "ViewerCard").click({ modifiers: ["Shift"] });
    await expect(page).toHaveURL(/open=.*ViewerCard/);
    await expect(footer).toContainText("1 opened", { timeout: 90_000 });
    // The export's own forward trace joins the six boxes already drawn (the folder and its five exports).
    await expect.poll(() => page.locator("[data-box]").count(), { timeout: 90_000 }).toBeGreaterThan(6);
    await expect(page.locator("[data-box]").filter({ hasText: /handed to a component|return/ }).first()).toBeVisible();
    await shot(page, "folder-anchor-opened");
    // The other exports stay as they were: one box each, still openable.
    await expect(box(page, "MetricCard")).toBeVisible();
  });

  test("a second anchor joins the canvas from the inspector; boxes both traces reach are marked", async ({ page }) => {
    await page.goto(url({ view: "graph", anchor: "src/components/ViewerCard.tsx@ViewerCard:3", dir: "backward" }));
    await expect(status(page)).toContainText("upstream", { timeout: 90_000 });
    const before = await page.locator("[data-box]").count();
    // Select a box the trace reached (`viewer`, one box for the binding and its `viewer()` reads) and add it as an anchor of its own.
    await page.locator('[data-box][data-label="viewer"]').first().click();
    const inspector = page.getByLabel("Data flow inspector");
    await expect(inspector).toContainText("Selected box");
    await inspector.getByRole("button", { name: "Add to the trace" }).click();
    await expect(page).toHaveURL(/anchor=[^&]*%7C/);
    // The viewer() call's own backward walk reaches the resource the first trace already drew: shared, by element id.
    const stats = page.getByText(/2 anchors · [1-9]\d* shared box/).first();
    await expect(stats).toBeVisible({ timeout: 90_000 });
    // The second anchor is a chip that can be removed; the toolbar says Anchors.
    await expect(page.getByText("Anchors", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: /Remove anchor/ })).toHaveCount(1);
    expect(await page.locator("[data-box]").count()).toBeGreaterThanOrEqual(before);
    await shot(page, "two-anchors");
    await page.getByRole("button", { name: /Remove anchor/ }).click();
    await expect(page).not.toHaveURL(/%7C/);
    await expect(status(page)).toContainText("upstream", { timeout: 90_000 });
  });

  test("import graph menu: trace a symbol where it comes from", async ({ page }) => {
    await page.goto(url({ view: "graph", at: "src/components/ViewerCard.tsx" }));
    const symbol = page.locator('[data-box="center|src/components/ViewerCard.tsx#ViewerCard"]');
    await expect(symbol).toBeVisible({ timeout: 90_000 });
    await symbol.click({ button: "right" });
    const menu = page.getByRole("menu");
    await expect(menu).toBeVisible();
    await menu.getByRole("menuitem", { name: /Trace where it comes from/ }).click();
    await expect(page).toHaveURL(/anchor=.*ViewerCard/);
    await expect(page).toHaveURL(/dir=backward/);
    await expect(status(page)).toContainText("upstream", { timeout: 90_000 });
    await shot(page, "anchor-from-import-graph");
  });

  test("treemap menu: trace a function tile", async ({ page }) => {
    await page.goto(url({ view: "treemap", at: "src/components/ViewerCard.tsx" }));
    const canvas = page.locator("[data-treemap-canvas] canvas[role=group]");
    await expect(canvas).toBeVisible({ timeout: 90_000 });
    // The file holds one function, so its tile fills the canvas: right-click its middle.
    const rect = (await canvas.boundingBox())!;
    await page.mouse.click(rect.x + rect.width / 2, rect.y + rect.height / 2, { button: "right" });
    const menu = page.getByRole("menu");
    await expect(menu).toBeVisible();
    await menu.getByRole("menuitem", { name: /Trace where it goes/ }).click();
    await expect(page).toHaveURL(/anchor=.*ViewerCard/);
    await expect(status(page)).toContainText("downstream", { timeout: 90_000 });
    await shot(page, "anchor-from-treemap");
  });
});

test.describe("Field labels on compact-field-proof", () => {
  const COMPACT = path.resolve(here, "../../engine/examples/compact-field-proof");

  test("no field label covers a box (T22)", async ({ page }) => {
    await page.goto(`/?${new URLSearchParams({ repo: COMPACT, view: "graph", flow: "/projects", lens: "components" })}`);
    await expect(status(page)).toContainText("occurrences", { timeout: 180_000 });
    await expect(status(page)).toContainText("origins", { timeout: 180_000 });
    const origin = page.getByLabel("Origin whose proven destinations light up");
    await expect(origin.locator("option").filter({ hasText: /^readFile\(/ })).toHaveCount(1, { timeout: 60_000 });
    await origin.selectOption({ label: (await origin.locator("option").allTextContents()).find((t) => t.startsWith("readFile("))! });
    await expect(page.getByText(/reaches \d+ proven/)).toBeVisible({ timeout: 180_000 });
    await expect(page.locator("[data-edge-label]").first()).toBeVisible({ timeout: 120_000 });
    await page.waitForTimeout(800);
    await shot(page, "field-labels");
    const overlaps = await page.evaluate(() => {
      const rect = (el: Element) => el.getBoundingClientRect();
      const boxes = [...document.querySelectorAll("[data-box] > rect")].map(rect);
      const labels = [...document.querySelectorAll<SVGTextElement>("[data-edge-label]")];
      return labels
        .map((label) => ({ id: label.getAttribute("data-edge-label"), text: label.textContent, hits: boxes.filter((b) => { const l = rect(label); return l.left < b.right && l.right > b.left && l.top < b.bottom && l.bottom > b.top; }).length }))
        .filter((l) => l.hits > 0);
    });
    expect(overlaps).toEqual([]);
    expect(await page.locator("[data-edge-label]").count()).toBeGreaterThan(0);
  });
});

test.describe("Stale sources", () => {
  test("an edit under an open graph shows Source changed; Refresh rebuilds the next generation", async ({ page }) => {
    const file = path.join(REPO, "src/components/MetricCard.tsx");
    const original = fs.readFileSync(file, "utf8");
    try {
      await page.goto(url({ view: "graph", flow: "/records", lens: "components" }));
      // The server outlives a retry, so the engine may have refreshed before: count on from what it has now.
      await expect(status(page)).toHaveAttribute("data-generation", /^\d+$/, { timeout: 90_000 });
      const built = Number(await status(page).getAttribute("data-generation"));
      await expect(page.getByRole("status").filter({ hasText: "Source changed" })).toBeHidden();
      // Touch a source file the route's program includes.
      fs.writeFileSync(file, `${original}\n// edited by the smoke test\n`);
      const banner = page.getByRole("status").filter({ hasText: "Source changed. Refresh." });
      await expect(banner).toBeVisible({ timeout: 20_000 });
      // The old graph stays drawn, as its own generation, until the refresh lands.
      await expect(status(page)).toHaveAttribute("data-generation", String(built));
      await shot(page, "stale-banner");
      await banner.getByRole("button", { name: "Refresh" }).click();
      await expect(status(page)).toHaveAttribute("data-generation", String(built + 1), { timeout: 90_000 });
      await expect(page.getByRole("status").filter({ hasText: "Source changed" })).toBeHidden();
      await expect(status(page)).toContainText("4 origins");
      await shot(page, "stale-refreshed");
    } finally {
      fs.writeFileSync(file, original);
    }
  });
});

test.describe("Data flow in dark mode", () => {
  test.use({ colorScheme: "dark" });

  test("the route graph and its legend render under prefers-color-scheme: dark", async ({ page }) => {
    await page.goto(url({ view: "graph", flow: "/records", lens: "components" }));
    await expect(status(page)).toContainText("4 origins", { timeout: 90_000 });
    await page.getByRole("button", { name: "Show legend" }).click().catch(() => undefined);
    await shot(page, "route-graph-dark");
    // Every box stroke keeps contrast against the canvas: no stroke equals the background.
    const bad = await page.evaluate(() => {
      const bg = getComputedStyle(document.body).backgroundColor;
      return [...document.querySelectorAll("[data-box] > rect")].map((r) => getComputedStyle(r).stroke).filter((s) => s === bg).length;
    });
    expect(bad).toBe(0);
    // Every box label reads on its tinted fill (T21): WCAG contrast of at least 4.5 against the fill the mark's token mixed in.
    // The graph empties while it is read again, so wait for a read that finds the boxes.
    const contrasts = () => page.evaluate(() => {
      const channel = (v: number) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
      const luminance = (css: string) => {
        const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(css);
        if (!m) return null;
        const [r, g, b] = [m[1], m[2], m[3]].map((x) => channel(Number(x) / 255));
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const out: { box: string; ratio: number }[] = [];
      for (const box of document.querySelectorAll<SVGGElement>("[data-box]")) {
        const rect = box.querySelector(":scope > rect");
        const text = box.querySelector("text");
        if (!rect || !text) continue;
        const fill = luminance(getComputedStyle(rect).fill);
        const ink = luminance(getComputedStyle(text).fill);
        if (fill === null || ink === null) continue;
        const ratio = (Math.max(fill, ink) + 0.05) / (Math.min(fill, ink) + 0.05);
        out.push({ box: box.getAttribute("data-box") ?? "", ratio: Math.round(ratio * 100) / 100 });
      }
      return out;
    });
    let contrast: Awaited<ReturnType<typeof contrasts>> = [];
    await expect.poll(async () => (contrast = await contrasts()).length).toBeGreaterThan(5);
    expect(contrast.filter((c) => c.ratio < 4.5)).toEqual([]);
    // The marks are drawn in palette tokens, never a literal color.
    const literal = await page.evaluate(() => [...document.querySelectorAll('[aria-label="Dependency graph"] g[style]')].map((g) => g.getAttribute("style") ?? "").filter((s) => /color:\s*#|color:\s*rgb/.test(s)).length);
    expect(literal).toBe(0);
  });
});

test.describe("Symbol view on symbol-graph", () => {
  const EXAMPLE = path.resolve(here, "../../engine/examples/symbol-graph");
  const at = (params: Record<string, string>) => `/?${new URLSearchParams({ repo: EXAMPLE, view: "graph", ...params })}`;

  test("opens a route component on its main path and grows it a hop at a time", async ({ page }) => {
    await page.goto(at({ anchor: "src/routes/notes/[id].tsx@NotePage:6", dir: "forward" }));
    const depth = page.locator("[data-depth]");
    await expect(depth).toBeVisible({ timeout: 90_000 });
    // One box per symbol: the resource is one box, drawn as state.
    await expect(page.locator('[data-box][data-label="note"]')).toHaveCount(1);
    // Server code and the database read are on the first screen.
    await expect(page.locator('[data-frame-tone="server"]').first()).toBeVisible();
    await expect(page.locator('[data-box][data-label^="database read"]').first()).toBeVisible();
    const first = Number(await depth.getAttribute("data-depth"));
    await page.locator("[data-box]").first().hover();
    await page.keyboard.press("+");
    await expect(page).toHaveURL(new RegExp(`depth=${first + 1}`));
    await expect(depth).toHaveAttribute("data-depth", String(first + 1));
    await shot(page, "symbol-view-depth");
  });
});

test.describe("the trace question names a field's producer", () => {
  const basics = path.resolve(here, "../../engine/examples/value-flow-basics");
  const notesRepo = path.resolve(here, "../../engine/examples/symbol-graph");
  const question = (page: Page) => page.getByRole("region", { name: "Trace question" });

  test("a returned literal: read, producer, handoff and scope, each opening its source", async ({ page }) => {
    await page.goto(url({ repo: basics, view: "graph", anchor: "src/field-producers.tsx:16:15-16:25", dir: "backward" }));
    const card = question(page);
    await expect(card.locator("[data-trace-producer]")).toContainText('"LOADED_TITLE"', { timeout: 60_000 });
    await expect(card.locator('[data-trace-handoff="return"]')).toContainText("field-producers.tsx:12");
    await expect(card.locator("[data-trace-scope]")).toContainText("No runtime value history");
    await shot(page, "trace-question-returned-producer");
    await expect(card.locator('[data-trace-producers="only"]')).toBeVisible();
    await card.locator("[data-trace-producer] [data-trace-witness]").first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.locator("span.line").filter({ hasText: "LOADED_TITLE" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(card.locator("[data-trace-producer]")).toBeVisible();
  });

  test("the Notes draft title: its initializer, kept apart from the onInput write", async ({ page }) => {
    await page.goto(url({ repo: notesRepo, view: "graph", anchor: "src/components/NoteView.tsx:14:21-14:32", dir: "backward" }));
    const card = question(page);
    await expect(card.locator("[data-trace-producer]")).toContainText("props.note.title", { timeout: 60_000 });
    await expect(card.locator('[data-trace-handoff="initialization"]')).toContainText("NoteView.tsx:7");
    await expect(card.locator("[data-trace-later-write]")).toContainText("event.currentTarget.value");
    await expect(card.locator('[data-trace-producers="only"]')).toContainText("initial value");
    await expect(card.locator("[data-trace-producer]")).not.toContainText("tags");
    await shot(page, "trace-question-store-initialization");
  });

  test("a changed object's first value is a candidate with its caveat, never the only producer", async ({ page }) => {
    await page.goto(url({ repo: basics, view: "graph", anchor: "src/field-producers-limits.tsx:204:14-204:28", dir: "backward" }));
    const card = question(page);
    await expect(card.locator('[data-trace-producers="1"]')).toContainText("Producer candidate", { timeout: 60_000 });
    await expect(card.locator("[data-trace-producer]")).toContainText('"OLD"');
    await expect(card.locator('[data-trace-caveat="mutable"]').first()).toBeVisible();
    await shot(page, "trace-question-caveat");
  });

  test("S12: the rendered accent's first screen names its fallback producer", async ({ page }) => {
    const shell = path.resolve(here, "../../engine/examples/bad-ish-solid");
    await page.goto(url({ repo: shell, view: "graph", anchor: "src/DashboardShell.tsx:132:31-132:44", dir: "backward" }));
    const card = question(page);
    await expect(card.locator("[data-trace-producer]")).toContainText('props.preferences.accentColor ?? "#3f7f6f"', { timeout: 60_000 });
    await expect(card.locator('[data-trace-handoff="field"]')).toBeVisible();
    await shot(page, "trace-question-s12-accent");
  });
});
