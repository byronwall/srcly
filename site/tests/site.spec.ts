import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { moved, pages } from "../src/pages";

const guides = pages.map((page) => page.slug);

test("every guide has readable static HTML and valid local links", async ({ browser, request }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  const links = new Set<string>();
  for (const slug of guides) {
    const response = await page.goto(`http://127.0.0.1:18588/srcly/docs/${slug}/`);
    expect(response?.status()).toBe(200);
    await expect(page.locator(".markdown h2").first()).toBeVisible();
    expect(await page.locator('link[rel="canonical"]').getAttribute("href")).toBe(`https://byronwall.github.io/srcly/docs/${slug === "overview" ? "" : `${slug}/`}`);
    for (const image of await page.locator(".markdown img").all()) {
      await image.scrollIntoViewIfNeeded();
      await expect.poll(() => image.evaluate((node) => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    }
    for (const link of await page.locator("a[href]").evaluateAll((nodes) => nodes.map((node) => (node as HTMLAnchorElement).href))) {
      if (link.startsWith("http://127.0.0.1:18588/")) links.add(link);
    }
    for (const id of await page.locator('.markdown a[href^="#"]').evaluateAll((nodes) => nodes.map((node) => node.getAttribute("href")!.slice(1)))) {
      expect(await page.locator(`[id="${id}"]`).count(), `${slug}#${id}`).toBe(1);
    }
    for (const id of await page.locator('.toc a[href^="#"]').evaluateAll((nodes) => nodes.map((node) => node.getAttribute("href")!.slice(1)))) {
      expect(await page.locator(`[id="${id}"]`).count()).toBe(1);
    }
  }
  const targets = new Map<string, string>();
  const broken: string[] = [];
  for (const link of links) {
    const [url, hash] = link.split("#");
    if (!targets.has(url)) {
      const response = await request.get(url);
      expect(response.status(), url).toBe(200);
      targets.set(url, response.headers()["content-type"]?.includes("text/html") ? await response.text() : "");
      expect(targets.get(url), url).not.toContain("This page is not here.");
    }
    if (hash && !targets.get(url)!.includes(`id="${decodeURIComponent(hash)}"`)) broken.push(link);
  }
  expect(broken).toEqual([]);
  await context.close();
});

test("the landing page draws the real treemap and every image and local link resolves", async ({ browser, request }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto("http://127.0.0.1:18588/srcly/");
  await expect(page.locator("h1")).toHaveText("See where the code gets hard.");
  expect(await page.locator(".hero .map-wide .tile").count()).toBeGreaterThan(200);
  for (const id of ["start", "read", "views", "workflows", "cli", "reference", "built"]) {
    await expect(page.locator(`#${id}-title`)).toBeVisible();
  }
  for (const image of await page.locator("img").all()) {
    await image.scrollIntoViewIfNeeded();
    await expect.poll(() => image.evaluate((node) => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  }
  const links = await page.locator("a[href]").evaluateAll((nodes) => nodes.map((node) => (node as HTMLAnchorElement).href));
  for (const link of new Set(links.filter((href) => href.startsWith("http://127.0.0.1:18588/")).map((href) => href.split("#")[0]))) {
    expect((await request.get(link)).status(), link).toBe(200);
  }
  for (const hash of links.filter((href) => href.startsWith("http://127.0.0.1:18588/srcly/#")).map((href) => href.split("#")[1])) {
    expect(await page.locator(`[id="${hash}"]`).count(), hash).toBe(1);
  }
  await context.close();
});

test("site search, the hero metric switch and the agent files work", async ({ page, request }) => {
  await page.goto("./");
  await page.keyboard.press("/");
  await expect(page.locator("[data-site-search]")).toBeFocused();
  await page.keyboard.type("churn");
  await expect(page.locator(".site-results [role=option]").first()).toContainText("Churn");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/docs\/metrics\/#.+$/);
  await expect(page.getByRole("cell", { name: "churn_lines", exact: true })).toBeVisible();

  await page.goto("./");

  await expect(page.locator(".legend")).toContainText("CCN");
  await page.getByRole("radio", { name: "Commits" }).click();
  const legend = (await page.locator(".hero-legend").boundingBox())!.height;
  await expect(page.locator(".legend")).toContainText("commits");
  await expect(page.locator(".legend")).not.toContainText("CCN");
  const map = (await page.locator(".map-wide").boundingBox())!;
  await page.mouse.move(map.x + map.width * 0.8, map.y + map.height * 0.6);
  await expect(page.locator(".readout-path")).toBeVisible();
  expect((await page.locator(".hero-legend").boundingBox())!.height).toBe(legend);

  for (const path of ["llms.txt", "llms-full.txt", "metrics.md", "docs/cli/index.md", "docs/index.md"]) {
    const response = await request.get(path);
    expect(response.status(), path).toBe(200);
    expect(await response.text(), path).toContain("srcly");
  }
  const index = await (await request.get("llms.txt")).text();
  for (const link of index.match(/https:\/\/byronwall\.github\.io\/srcly\/[^)\s]+/g) ?? []) {
    expect((await request.get(link.replace("https://byronwall.github.io/srcly/", ""))).status(), link).toBe(200);
  }
});

test("real screenshots open at full size, zoom, and close by keyboard", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("./");
  for (const route of ["./", "docs/explore/"]) {
    await page.goto(route);
    const imageLink = page.locator('a[href$="/screenshots/treemap.jpg"]').first();
    await imageLink.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Screenshot viewer" });
    await expect(dialog).toBeVisible();
    const before = await dialog.locator("img").evaluate((image) => image.getBoundingClientRect().width);
    await dialog.getByRole("button", { name: "Zoom in", exact: true }).click();
    await expect.poll(() => dialog.locator("img").evaluate((image) => image.getBoundingClientRect().width)).toBeGreaterThan(before);
    await page.keyboard.press("Escape");
    await expect(dialog).not.toBeVisible();
    await expect(imageLink).toBeFocused();
  }
  expect(errors).toEqual([]);
});

test("an old address opens the page that replaced it", async ({ page }) => {
  for (const [from, to] of Object.entries(moved)) {
    await page.goto(`docs/${from}/`);
    await expect(page).toHaveURL(new RegExp(`/docs/${to}/$`));
  }
});

test("search finds guide content and direct navigation survives reload", async ({ page }) => {
  await page.goto("docs/get-started/");
  await page.locator("[data-site-search]").fill("ratchet");
  const result = page.locator('[data-search-result="cli"]').first();
  await expect(result).toBeVisible();
  await expect(result.locator("mark").first()).toHaveText(/ratchet/i);
  await result.click();
  await expect(page).toHaveURL(/\/srcly\/docs\/cli\/#.+/);
  expect(await page.evaluate(() => !!document.getElementById(decodeURIComponent(location.hash.slice(1))))).toBe(true);
  await page.reload();
  await expect(page.locator(".markdown")).toContainText("--ratchet");
  await page.locator("[data-site-search]").fill("no-such-feature-9281");
  await expect(page.locator(".site-empty")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.locator("[data-site-search]").focus();
  await expect(page.locator("[data-site-search]")).toHaveValue("");
  await expect(page.locator(".site-results")).toHaveCount(0);
});

test("search finds text from the repository docs, which load only when needed", async ({ page }) => {
  const raw = readFileSync(new URL("../../docs/releases.md", import.meta.url), "utf8");
  const heading = raw.match(/^## (.+)$/m)![1];
  const chunks: string[] = [];
  page.on("request", (request) => { if (/CODE_MAP|releases/.test(request.url())) chunks.push(request.url()); });
  await page.goto("docs/get-started/");
  expect(chunks, "a guide does not load the repository docs").toHaveLength(0);
  await page.locator("[data-site-search]").fill(heading);
  await page.locator('[data-search-result="releases"]').first().click();
  await expect(page.locator(".markdown h2").first()).toContainText(heading);
});

test("mobile search and topics preserve the reading layout", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const route of ["./", "docs/", "docs/get-started/", "docs/cli/", "docs/rules/", "docs/metrics/", "docs/code-map/", "docs/mutation-reference/", "docs/dataflow-coverage/"]) {
    await page.goto(route);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), route).toBe(true);
  }
  const before = await page.locator("h1").boundingBox();
  await page.locator("[data-topics-toggle]").click();
  await expect(page.locator("[data-topics-toggle]")).toHaveAttribute("aria-expanded", "true");
  expect((await page.locator("h1").boundingBox())?.y).toBe(before?.y);
  await page.locator('[data-mobile-topics] a[href$="/metrics/"]').click();
  await expect(page).toHaveURL(/\/srcly\/docs\/metrics\/$/);
  await expect(page.locator(".markdown")).toContainText("N/A");
  await page.locator("[data-site-search]").fill("await-in-loop");
  await page.locator('[data-search-result="rules"]').first().click();
  await expect(page).toHaveURL(/\/docs\/rules\/#await-in-loop$/);
  expect(await page.evaluate(() => !!document.getElementById(decodeURIComponent(location.hash.slice(1))))).toBe(true);
});

test("copy feedback resets when copying successive code blocks", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("docs/get-started/");
  const buttons = page.locator("button[data-code-id]");
  await buttons.nth(0).click();
  await buttons.nth(1).click();
  await expect(buttons.nth(0)).toHaveText("Copy");
  await expect(buttons.nth(1)).toHaveText("Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("uvx srcly");
  await expect(buttons.nth(1)).toHaveText("Copy", { timeout: 3000 });
});

test("the changelog page lists the releases in CHANGELOG.md and the navigation links to it", async ({ page }) => {
  const raw = readFileSync(new URL("../../CHANGELOG.md", import.meta.url), "utf8");
  const versions = [...raw.matchAll(/^## \[?([\d.]+)\]?/gm)].map((match) => match[1]);
  expect(versions.length).toBeGreaterThan(1);
  const chunks: string[] = [];
  page.on("request", (request) => { if (/changelogDoc/.test(request.url())) chunks.push(request.url()); });
  await page.goto("./");
  await page.goto("docs/get-started/");
  expect(chunks, "only the changelog page loads CHANGELOG.md").toHaveLength(0);
  await page.goto("./");
  await page.locator(".site-header nav").getByRole("link", { name: "Changelog" }).click();
  await expect(page).toHaveURL(/docs\/changelog\/$/);
  expect(chunks).toHaveLength(1);
  await expect(page.locator(".markdown h2")).toHaveCount(versions.length);
  await expect(page.locator(".markdown h2").first()).toContainText(versions[0]);
  await expect(page.locator(".markdown h2").last()).toContainText(versions[versions.length - 1]);
});
