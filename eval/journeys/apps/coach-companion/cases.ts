import { randomUUID } from "node:crypto";
import { join } from "node:path";
import type { App, Case, RunCtx } from "../../harness/types.ts";
import { NEXT, PLAN, SESSION, playerId, read, seed, type Assignment, type Name, type Stage } from "./fixture.ts";

export const app: App = {
  name: "coach-companion",
  source: "soccer-schedule",
  commit: "17cc9905f0b2696c8d0d390d13823e12fcb9ed48",
  setup: ["cd app && pnpm install --frozen-lockfile --prefer-offline && pnpm build"],
  about: "Coach Companion is a web app that a volunteer coach uses to plan who plays where in a youth soccer team's games.",
  told: [
    "It keeps, for each game, whether each player can come.",
    "It can work out a fair rotation for a whole game by itself.",
    "A plan can be made final, and a final plan can still be changed later.",
    "It has a version of the plan made for paper.",
    "It adds up how long each player has spent in each kind of role over the season.",
    "During a game it keeps a record of who came on for whom.",
  ],
  prepare: (ctx) => seed(ctx.dir, "unplanned"),
  // The production build has no sign-in bypass. session.mjs sends the fixture's session with each request.
  serve: (ctx) => ({
    cmd: process.execPath, args: ["--import", join(import.meta.dirname, "session.mjs"), ".output/server/index.mjs"], cwd: join(ctx.repo, "app"),
    env: { NODE_ENV: "production", HOST: "127.0.0.1", PORT: String(ctx.port), APP_DATA_DIR: ctx.dir, EVAL_SESSION: SESSION, AUTH_CREDENTIAL_VERSION: "1", MASTER_PASSWORD: randomUUID() },
  }),
  health: "/",
};

/** Each job starts on the home page. The stage of the season is set just before the page opens. */
const home = (stage: Stage) => (ctx: RunCtx) => { seed(ctx.dir, stage); return "/"; };

/** An expression over the app's own data, for a step's hit. `g` is the next game's id. */
const data = (expr: string) => `fetch('/api/soccer').then((r) => r.json()).then((d) => { const g = '${NEXT}'; const plan = (s) => d.schedules.find((x) => x.gameId === g && x.status === s); const said = (id) => d.availability.find((a) => a.gameId === g && a.playerId === id)?.status; return ${expr}; })`;
const inCell = (plan: string, seg: string, pos: string, n: Name) => `${plan}?.assignments.some((a) => a.segmentKey === '${seg}' && a.positionKey === '${pos}' && a.playerId === '${playerId(n)}')`;
const SCHEDULE = new RegExp(`/games/${NEXT}/schedule$`);

const published = (dir: string) => read(dir).schedules.find((s: any) => s.gameId === NEXT && s.status === "published")?.assignments as Assignment[] | undefined;
const answers = (dir: string): any[] => read(dir).availability.filter((a: any) => a.gameId === NEXT);
const cells = (a: Assignment[]) => a.map((x) => `${x.segmentKey} ${x.positionKey} ${x.playerId}`).sort().join("\n");

// The swap job: Wren is right defense and Maren left forward in the first half of the third quarter.
const TRADE: Record<string, string> = { [playerId("Wren")]: playerId("Maren"), [playerId("Maren")]: playerId("Wren") };
const SWAPPED = cells(PLAN.map((a) => (a.segmentKey === "q3a" ? { ...a, playerId: TRADE[a.playerId] ?? a.playerId } : a)));
const swapIn = (status: string) => data(`${inCell(`plan('${status}')`, "q3a", "leftForward", "Wren")} && ${inCell(`plan('${status}')`, "q3a", "rightDefense", "Maren")}`);

const row = (page: any, n: Name) => page.locator("div").filter({ has: page.getByText(n, { exact: true }) }).filter({ has: page.getByRole("button", { name: "Out", exact: true }) }).last();

export const cases: Case[] = [
  {
    id: "plan-next-game",
    start: home("unplanned"),
    goal: "Get your next game ready. Everyone on the team can play except Wren. You want a full plan of who plays where, made final, and you want to end up looking at the version you would print for the sideline.",
    scenario: "plan_next_game", path: 0,
    hits: [
      { url: new RegExp(`/games/${NEXT}$`) },
      { js: data(`said('${playerId("Wren")}') === 'unavailable' && d.availability.filter((a) => a.gameId === g && a.status === 'available').length === 11`) },
      { js: data("d.schedules.some((s) => s.gameId === g && s.assignments.length === 56)") },
      { js: data("!!plan('published')") },
      { url: new RegExp(`/games/${NEXT}/print`), js: data("!!plan('published')") },
    ],
    oracle: ({ page, ctx }) => {
      const plan = published(ctx.dir), said = answers(ctx.dir);
      return plan?.length === 56 && !plan.some((a) => a.playerId === playerId("Wren"))
        && said.every((a) => a.status === (a.playerId === playerId("Wren") ? "unavailable" : "available"))
        && page.url().includes(`/games/${NEXT}/print`);
    },
    golden: async (page) => {
      await page.getByRole("button", { name: "Review game plan" }).click();
      await page.getByRole("button", { name: "All in" }).click();
      await page.getByText("All active players are in.").waitFor();
      await row(page, "Wren").getByRole("button", { name: "Out", exact: true }).click();
      await page.waitForTimeout(500);
      await page.getByRole("button", { name: "Build schedule" }).click();
      await page.getByRole("button", { name: "Fill all" }).click();
      await page.getByText("Complete and ready to publish.").waitFor();
      await page.getByRole("button", { name: "Publish schedule" }).click();
      await page.getByRole("button", { name: "Print" }).click();
      await page.getByRole("button", { name: "Print schedule" }).waitFor();
      return "The plan is final and on screen for print.";
    },
    tests: "The older map's own odds on its main job, 53%, whose steps name two controls that the screen labels differently.",
  },
  {
    id: "mark-player-out",
    start: home("unplanned"),
    goal: "Isla's parent just texted: she can't make your next game. Put that in the app. You have not heard from anyone else yet.",
    scenario: "mark_player_out", path: 0,
    hits: [
      { url: new RegExp(`/games/${NEXT}$`) },
      { js: data(`said('${playerId("Isla")}') === 'unavailable'`) },
    ],
    oracle: ({ ctx }) => answers(ctx.dir).every((a) => a.status === (a.playerId === playerId("Isla") ? "unavailable" : "unknown")),
    golden: async (page) => {
      await page.getByRole("button", { name: "Review game plan" }).click();
      await row(page, "Isla").getByRole("button", { name: "Out", exact: true }).click();
      await page.waitForTimeout(600);
      return "Isla is out.";
    },
    tests: "The easy job, 81%: two labelled buttons, with the odds the older map gave the same two controls.",
  },
  {
    id: "swap-two-players",
    start: home("planned"),
    goal: "Your next game already has a final plan. In the first seven minutes of the third quarter, Wren and Maren should trade places. Nothing else changes, and the changed plan should be the final one.",
    scenario: "swap_two_players", path: 0,
    hits: [
      { url: SCHEDULE },
      { js: data("!!plan('draft')") },
      { act: "drag", js: `Promise.all([${swapIn("draft")}, ${swapIn("published")}]).then((x) => x.some(Boolean))` },
      { js: swapIn("published") },
    ],
    oracle: ({ ctx }) => cells(published(ctx.dir) ?? []) === SWAPPED,
    golden: async (page) => {
      await page.getByRole("button", { name: "Open schedule" }).click();
      await page.getByRole("button", { name: "Edit again" }).click();
      const cell = (pos: string) => page.locator(`[data-segment=q3a][data-slot=${pos}]:not([disabled])`);
      await cell("rightDefense").waitFor();
      await cell("rightDefense").scrollIntoViewIfNeeded();
      const a = (await cell("rightDefense").boundingBox())!, b = (await cell("leftForward").boundingBox())!;
      await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
      await page.mouse.down();
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 10 });
      await page.mouse.up();
      await page.locator(`[data-segment=q3a][data-slot=leftForward][data-player-id="${playerId("Wren")}"]`).waitFor();
      await page.waitForTimeout(400);
      await page.getByRole("button", { name: "Publish schedule" }).click();
      await page.getByRole("button", { name: "Edit again" }).waitFor();
      return "Wren and Maren traded places and the plan is final.";
    },
    tests: "A drag that only a line of small text mentions, 0.7. A run that swaps through the cell's dialog counts as another route on that step. Also whether people publish again after an edit.",
  },
  {
    id: "least-goalkeeper",
    start: home("unplanned"),
    goal: "Your team has finished four games. You want to give goalkeeper to whoever has done it least so far. Who has spent the fewest minutes in goal over those games, and how many minutes is it?",
    scenario: "least_goalkeeper", path: 0,
    hits: [
      { url: SCHEDULE },
      { js: `[...document.querySelectorAll('tbody tr')].some((r) => r.innerText.includes('Juno') && r.getBoundingClientRect().bottom < innerHeight && r.getBoundingClientRect().top > 64)` },
      { answer: /\bjuno\b/i },
    ],
    oracle: ({ answer }) => /\bjuno\b/i.test(answer) && /\b(7|seven)\b/i.test(answer),
    golden: async (page) => {
      await page.getByRole("button", { name: "Open schedule" }).click();
      const rows = page.locator("tbody tr");
      await rows.first().waitFor();
      await page.getByText("Season impact").scrollIntoViewIfNeeded();
      await page.mouse.move(640, 500);
      await page.mouse.wheel(0, 2000);
      await page.waitForTimeout(500);
      // The second number in a cell is the season before this game. A dash means none.
      const seen = await rows.evaluateAll((rs) => rs.map((r) => {
        const [name, gk] = [...r.querySelectorAll("td")].map((c) => (c as HTMLElement).innerText.trim());
        return { name, min: Number(gk.split(/\s+/)[1].replace("—", "0")) };
      }));
      const least = seen.sort((a, b) => a.min - b.min)[0];
      return `${least.name}, ${least.min} minutes`;
    },
    tests: "The hard job, 33%, and it ends in a judgment: season totals sit under one game's plan, and the figure asked for is the small grey one.",
  },
  {
    id: "game-day-sub",
    start: home("today"),
    goal: "You are at the field and today's game is kicking off right now. In the first minutes Pia takes a knock and has to come off, and Isla goes on in her place. Keep the app's record of the game right.",
    scenario: "game_day_sub", path: 0,
    hits: [
      { url: SCHEDULE },
      { url: new RegExp(`/games/${NEXT}/live$`) },
      { js: data("d.liveGames.some((l) => l.gameId === g && l.events.some((e) => e.type === 'game_started'))") },
      { js: "[...document.querySelectorAll('[role=dialog]')].some((e) => e.innerText.includes('Choose who replaces Pia'))" },
      { js: data(`d.liveGames.some((l) => l.gameId === g && l.events.some((e) => e.type === 'bench_replaced_field_player' && e.payload.outgoingPlayerId === '${playerId("Pia")}' && e.payload.incomingPlayerId === '${playerId("Isla")}'))`) },
    ],
    oracle: ({ ctx }) => {
      const live = read(ctx.dir).liveGames.find((l: any) => l.gameId === NEXT);
      const voided = new Set(live?.events.filter((e: any) => e.type === "event_voided").map((e: any) => e.payload.targetEventId));
      const moves = (live?.events ?? []).filter((e: any) => ["bench_replaced_field_player", "field_players_swapped"].includes(e.type) && !voided.has(e.id));
      return moves.length === 1 && moves[0].payload.outgoingPlayerId === playerId("Pia") && moves[0].payload.incomingPlayerId === playerId("Isla") && live.status !== "completed";
    },
    golden: async (page) => {
      await page.getByRole("button", { name: "Open schedule" }).click();
      await page.getByRole("button", { name: "Game day" }).click();
      await page.getByRole("button", { name: "Start", exact: true }).click();
      await page.getByRole("button", { name: /Pia/ }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Isla" }).click();
      await page.getByText("Substitution recorded.").waitFor();
      return "Isla is on for Pia.";
    },
    tests: "A chain of plain buttons, 53%, with one trap: the lineup is disabled until the clock runs and nothing says so.",
  },
];
