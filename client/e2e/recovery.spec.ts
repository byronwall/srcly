// Browser smoke for losing and finding the server (services/connection.ts, components/feedback/Connection.tsx).
// A failed request is a suspicion, not an outage: one dropped stream shows nothing. A server that stays away gets a
// header chip and a card with the restart command the server reported about itself, the page keeps what it showed,
// and the map's stream waits. When it answers again, what failed loads by itself, a change made meanwhile shows,
// and the URL keeps the place. A request that is only slow is named with its elapsed time and a live status check,
// never called an outage.
// The outage is simulated with request routing: the page sees exactly what a stopped server on its origin gives it.
// Routing cannot cut a stream that is already open: `stream-relay.ts` does that part.
import { expect, test, type Page, type Route } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { relayStream } from "./stream-relay";

const here = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.resolve(here, "../../tmp/e2e");
fs.mkdirSync(SHOTS, { recursive: true });

const MAP = `map: demo
title: Demo app
surfaces:
  home: {title: Home, files: [src/home.ts]}
  list: {title: List, files: [src/list.ts]}
transitions:
  - {from: home, to: list, label: Open list}
scenarios:
  - id: s1
    title: Find a row
    paths:
      - name: Today
        kind: click
        steps:
          - {at: home, verbs: [Click], do: Open list, p: 0.8}
          - {at: list, verbs: [Scan], p: 0.9}
`;

function makeRepo(): string {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "srcly-e2e-recovery-")), "repo");
  const files: Record<string, string> = {
    "src/home.ts": "export function home(n: number) {\n  if (n > 1) return n;\n  return 0;\n}\n",
    "src/list.ts": "export const list = [1, 2, 3];\n",
    "docs/journeys/demo.yaml": MAP,
  };
  for (const [rel, body] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.writeFileSync(path.join(dir, rel), body);
  }
  const git = (...args: string[]) => execFileSync("git", ["-C", dir, ...args], { stdio: "ignore" });
  git("init", "-q", "-b", "main");
  git("-c", "user.email=e2e@example.com", "-c", "user.name=e2e", "add", ".");
  git("-c", "user.email=e2e@example.com", "-c", "user.name=e2e", "commit", "-q", "-m", "init");
  return dir;
}

const repo = makeRepo();

const cuts = new WeakMap<Page, () => void>();

/** An edit to the map on disk, as an editor makes it; the scenario's title in the view follows. */
function retitle(root: string, title: string) {
  fs.writeFileSync(path.join(root, "docs/journeys/demo.yaml"), MAP.replace("title: Find a row", `title: ${title}`));
}

async function openJourneys(page: Page, root = repo) {
  cuts.set(page, await relayStream(page, test.info().project.use.baseURL!));
  await page.goto(`/?${new URLSearchParams({ repo: root, view: "journeys" })}`);
  await expect(page.locator('[data-view="journeys"][data-journey-map]')).toBeVisible({ timeout: 60_000 });
}

/** Everything a stopped server stops answering: the API, the status check and the lazy chunks it serves. */
async function stopServer(page: Page, chunks: RegExp = /\/assets\/(?!index-).*\.js$/) {
  const refuse = (route: Route) => route.abort("connectionrefused");
  await page.route(/\/api(-status|\/)/, refuse);
  await page.route(chunks, refuse);
  cuts.get(page)?.(); // the open stream ends too
  // Chunks first: a real server serves them again no later than it answers its status check.
  return async () => {
    await page.unroute(chunks);
    await page.unroute(/\/api(-status|\/)/);
  };
}

// Detection takes several polls and probes, so how long it takes depends on the machine: these waits use the
// suite's own timeout, not a budget of their own.
const chip = (page: Page) => page.locator("[data-connection-chip]");
const card = (page: Page) => page.locator("[data-connection-card]");

test("one dropped stream stays quiet and the map keeps refreshing, with no polling", async ({ page }) => {
  const own = makeRepo();
  const calls: string[] = [];
  page.on("request", (r) => calls.push(new URL(r.url()).pathname));
  await openJourneys(page, own);
  await expect.poll(() => calls.filter((p) => p === "/api/journeys/events").length).toBe(1);
  cuts.get(page)!();
  // The browser opens it again by itself, and an edit made now reaches the view.
  await expect.poll(() => calls.filter((p) => p === "/api/journeys/events").length).toBe(2);
  retitle(own, "Edited once");
  await expect(page.locator('[data-view="journeys"]')).toContainText("Edited once");
  await expect(page.locator("[data-connection]")).toHaveAttribute("data-connection", "ok");
  await expect(chip(page)).toHaveCount(0);
  expect(calls.filter((p) => p === "/api/journeys/version")).toHaveLength(0);
});

test("a server that stays away: the header says so, the map stays, the stream waits, restart is the server's own", async ({ page }) => {
  await openJourneys(page);
  const restart = (await (await page.request.get("/api/server-info")).json()).restart.command as string;
  const header = await page.locator("header").boundingBox();

  const calls: string[] = [];
  page.on("request", (r) => calls.push(new URL(r.url()).pathname));
  await stopServer(page);

  await expect(chip(page)).toContainText("Server unreachable");
  await expect(card(page)).toBeVisible();
  await expect(card(page).locator("[data-restart-command]")).toHaveText(restart);
  expect(restart).toContain("--port");
  // The page keeps what it showed: the map is still there, nothing moved in the header.
  await expect(page.locator('[data-view="journeys"][data-journey-map]')).toBeVisible();
  expect(await page.locator("header").boundingBox()).toEqual(header);
  await page.screenshot({ path: path.join(SHOTS, "recovery-lost.png") });

  // The stream is closed while the server is lost; the monitor alone checks, with backoff.
  calls.length = 0;
  await page.waitForTimeout(10_000);
  expect(calls.filter((p) => p.startsWith("/api/journeys"))).toHaveLength(0);
  expect(calls.filter((p) => p === "/api-status").length).toBeLessThanOrEqual(5);
});

test("back after an outage: what failed loads by itself and the place is kept", async ({ page }) => {
  const own = makeRepo();
  await openJourneys(page, own);
  // The code viewer's own chunk: some browsers keep a failed shared dependency until a reload (the next test).
  const start = await stopServer(page, /\/assets\/CodeModal-[^/]*\.js$/);
  await expect(chip(page)).toContainText("Server unreachable");

  // Open a file while the server is away: the code viewer's chunk can't load, and the page says why.
  await page.evaluate(() => {
    const u = new URL(location.href);
    u.searchParams.set("code", "src/home.ts");
    history.pushState(history.state, "", u);
    dispatchEvent(new PopStateEvent("popstate", { state: history.state }));
  });
  const notice = page.locator('[data-recover^="the code viewer"]');
  await expect(notice).toContainText("isn't answering");
  await expect(card(page).locator("[data-waiting]")).toContainText("code viewer for home.ts");
  const url = page.url();

  retitle(own, "Edited while away");
  await start();
  await expect(chip(page)).toContainText("Reconnected", { timeout: 20_000 });
  await expect(notice).toHaveCount(0);
  await expect(page.locator('[data-code-file$="src/home.ts"]')).toBeVisible();
  expect(page.url()).toBe(url);
  await expect(page.locator('[data-view="journeys"]')).toContainText("Edited while away");
  await page.screenshot({ path: path.join(SHOTS, "recovery-reconnected.png") });
  await expect(chip(page)).toHaveCount(0, { timeout: 15_000 });
});

test("a slow load names what it waits for and that the server is still answering", async ({ page }) => {
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route(/\/api\/journeys\?/, async (route) => {
    await held;
    await route.fallback();
  });
  await page.goto(`/?${new URLSearchParams({ repo, view: "journeys" })}`);
  const pending = page.locator('[data-pending-view="Journeys"]');
  await expect(pending.locator('[data-pending-request="/api/journeys"]')).toContainText("list of journey maps", { timeout: 60_000 });
  await expect(pending.locator('[data-liveness="answering"]')).toBeVisible({ timeout: 15_000 });
  await expect(chip(page)).toContainText("Waiting on server");
  await page.screenshot({ path: path.join(SHOTS, "recovery-slow.png") });
  // Slow is not lost.
  await expect(page.locator("[data-connection]")).toHaveAttribute("data-connection", "slow");

  release();
  await expect(page.locator('[data-view="journeys"][data-journey-map]')).toBeVisible();
  await expect(chip(page)).toHaveCount(0);
});

test("a server rebuilt under an open tab: an old chunk asks for a reload instead of retrying forever", async ({ page }) => {
  await page.route(/\/api\/server-info/, async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    await route.fulfill({ response: res, json: { ...body, client_build: "assets/index-newer.js" } });
  });
  await openJourneys(page);
  await page.route(/\/assets\/DependencyView-.*\.js$/, (route) => route.fulfill({ status: 404, body: "" }));
  await page.getByRole("radio", { name: "Graph" }).first().click();
  const notice = page.locator('[data-recover="Graph"]');
  await expect(notice).toContainText("updated since this tab opened", { timeout: 20_000 });
  await expect(notice.locator("[data-reload]")).toBeVisible();
  await expect(chip(page)).toHaveCount(0);
});

test("a real server error is shown as it is, never as an outage, and is not retried", async ({ page }) => {
  let starts = 0;
  await page.route(/\/api\/scans$/, (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    starts++;
    return route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "scan exploded" }) });
  });
  await page.goto(`/?${new URLSearchParams({ repo })}`);
  await expect(page.getByText("scan exploded").first()).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(6000);
  await expect(page.getByText(/isn't answering/)).toHaveCount(0);
  await expect(page.locator('[data-connection="lost"]')).toHaveCount(0);
  expect(starts).toBe(1);
});

test("a short outage that answers 500 (a stopped API behind the dev proxy) still starts by itself", async ({ page }) => {
  // Every API request and the status check answer 500, as Vite's proxy does for a stopped API.
  const api = /\/api(-status|\/)/;
  await page.route(api, (route) => route.fulfill({ status: 500, body: "Internal Server Error" }));
  await page.goto(`/?${new URLSearchParams({ repo })}`);
  await expect(page.locator('[data-boot-error="outage"]')).toBeVisible({ timeout: 30_000 });
  // Back well inside the 3 s it takes to call the server lost.
  await page.unroute(api);
  await expect(page.locator('[data-scan-state="ready"]')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/isn't answering/)).toHaveCount(0);
});

test("back after an outage that broke shared chunks: the file opens, or the notice offers a reload", async ({ page }) => {
  await openJourneys(page);
  const start = await stopServer(page);
  await expect(chip(page)).toContainText("Server unreachable");
  await page.evaluate(() => {
    const u = new URL(location.href);
    u.searchParams.set("code", "src/home.ts");
    history.pushState(history.state, "", u);
    dispatchEvent(new PopStateEvent("popstate", { state: history.state }));
  });
  const notice = page.locator('[data-recover^="the code viewer"]');
  await expect(notice).toContainText("isn't answering");
  await start();
  await expect(chip(page)).toContainText("Reconnected", { timeout: 20_000 });
  // Current Chrome loads it again; a browser that keeps failed downloads (CI's Chromium) can only reload.
  const opened = page.locator('[data-code-file$="src/home.ts"]');
  await expect(opened.or(notice.locator("[data-reload]"))).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/isn't answering/)).toHaveCount(0);
});
