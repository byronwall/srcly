import { chmodSync, cpSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import type { App, Case, RunCtx } from "../../harness/types.ts";

// The example's config finds its fake issue tracker at ../../fixtures, so the copy keeps the repo's layout.
const workspace = (ctx: RunCtx) => join(ctx.dir, "examples/workspace");
const read = (ctx: RunCtx, path: string) => readFileSync(join(workspace(ctx), path), "utf8");
const step = (id: string) => `document.querySelector('tr[data-select-step="${id}"]')`;

export const app: App = {
  name: "plan-viewer",
  source: "plan-viewer",
  commit: "ac090d632f78b8abecd266b7f508b0095e645b7c",
  setup: ["pnpm install --frozen-lockfile --prefer-offline"],
  about: "Planboard is where you, Alex, run your team's work: the tasks, the day's plan, the reports, and what coding agents do for you.",
  told: [
    "It keeps a write-up of every piece of work, with its background, its parts and its history.",
    "It knows which parts of the work depend on others, and who has to move next on each part.",
    "You can correct the wording of a part of the work in place.",
    "You can put a stalled piece of work off, so that it comes back to you after a while.",
    "Recurring checks publish suggestions that wait for your decision. You can tell a check what to do better next time and still leave its suggestion undecided.",
  ],
  prepare: (ctx) => {
    cpSync(join(ctx.repo, "examples/workspace"), workspace(ctx), { recursive: true });
    cpSync(join(ctx.repo, "fixtures"), join(ctx.dir, "fixtures"), { recursive: true });
    mkdirSync(join(ctx.dir, "home"));
    // No run may reach GitHub, open a desktop app or start an agent.
    const bin = join(ctx.dir, "bin");
    mkdirSync(bin);
    for (const name of ["gh", "open", "claude", "codex", "acli"]) {
      writeFileSync(join(bin, name), "#!/bin/sh\nexit 1\n");
      chmodSync(join(bin, name), 0o755);
    }
  },
  serve: (ctx) => ({
    cmd: process.execPath,
    args: ["--experimental-strip-types", join(ctx.repo, "cli.ts"), "serve"],
    cwd: workspace(ctx),
    env: {
      PLANNING_ROOT: workspace(ctx),
      PORT: String(ctx.port),
      PLAN_VIEWER_PORT: String(ctx.port),
      PLAN_VIEWER_SAMPLE_STREAMS: join(ctx.repo, "examples/agent-logs"),
      PLAN_VIEWER_DRY_RUN: "1",
      PLAN_VIEWER_WATCH: "0",
      HOME: join(ctx.dir, "home"),
      CLAUDE_CONFIG_DIR: join(ctx.dir, "home/.claude"),
      CODEX_HOME: join(ctx.dir, "home/.codex"),
      GH_CONFIG_DIR: join(ctx.dir, "home/gh"),
      GIT_CEILING_DIRECTORIES: ctx.dir,
      PATH: [join(ctx.dir, "bin"), dirname(process.execPath), "/usr/bin", "/bin"].join(":"),
    },
  }),
  health: "/",
};

export const cases: Case[] = [
  {
    id: "lost-events",
    start: "/",
    goal: "In October an incident made you lose some payment events. Find out how many were lost.",
    scenario: "lost_events",
    path: 0,
    hits: [
      { url: /view=tasks/ },
      { js: `/billing webhooks/i.test(document.querySelector("#document-title")?.textContent)` },
      { answer: /\b(12|twelve)\b/i },
    ],
    oracle: ({ answer }) => /\b(12|twelve)\b/i.test(answer),
    golden: async (page) => {
      await page.locator("#open-tasks").click();
      await page.getByRole("button", { name: "Move billing webhooks to the queue" }).click();
      const text = await page.locator("#chunks").getByText(/dropped twelve/).first().innerText();
      return `${text.match(/dropped (\w+)/)![1]} events were lost`;
    },
    tests: "The easy case: a sidebar page, a row named in the person's words, a fact in plain text.",
  },
  {
    id: "ready-work",
    start: "/",
    goal: "Someone on the team is free this afternoon. Across all unfinished work, find each piece they could begin right now: nothing else has to happen first, and nobody is on it yet. Answer with only the names of those pieces.",
    scenario: "ready_work",
    path: 0,
    hits: [
      { url: /view=steps/ },
      { js: `!!document.querySelector('[data-step-move="agent"][aria-pressed="true"], [data-step-move="all"][aria-pressed="true"]')` },
      { answer: /^(?=[\s\S]*(pending invites|W3\.1))(?=[\s\S]*cold (load|start))(?=[\s\S]*(issue per|flaky.spec issues))/i },
    ],
    // All three ready steps, and none that is active, waiting or blocked.
    oracle: ({ answer }) =>
      [/pending invites|W3\.1/i, /cold (load|start)/i, /issue per|flaky.spec issues/i].every((r) => r.test(answer))
      && !/revoke|transactional mailer|replays? events|backfill|inline handlers|charts bundle|summary query|quarantine suite|behind the invites flag/i.test(answer),
    golden: async (page) => {
      await page.locator("#open-steps").click();
      await page.locator('[data-step-move="agent"]').click();
      const names: string[] = [];
      for (const row of await page.locator("tr[data-select-step]").all()) {
        const status = row.locator('[data-step-edit="status"]');
        if (await status.count() && await status.inputValue() === "open") names.push(await row.locator(".step-title-cell").innerText());
      }
      return names.join("; ");
    },
    tests: "The judgement case: whether a label that names who moves next (0.65) finds ready work, and whether people read status right in a ranked list (0.85).",
  },
  {
    id: "fix-wording",
    start: "/",
    goal: "In the work on the dashboard's slow first load, the first item asks for the top five costs. You want the top ten. Change the wording of that item so whoever picks it up reads ten.",
    scenario: "fix_wording",
    path: 0,
    hits: [
      { url: /view=steps/ },
      { js: `!!${step("TASK-0103:W1")}` },
      { js: `!!${step("TASK-0103:W1")}?.querySelector("input.step-title-input")` },
      { js: `/top (ten|10)\\b/i.test(${step("TASK-0103:W1")}?.querySelector(".step-title-cell")?.textContent)` },
    ],
    oracle: ({ ctx }) => {
      const line = read(ctx, "tasks/TASK-0103/TASK-0103.md").match(/^- W1: .*$/m)?.[0] ?? "";
      return /\b(ten|10)\b/i.test(line) && /cost/i.test(line) && !/\bfive\b/i.test(line);
    },
    golden: async (page) => {
      await page.locator("#open-steps").click();
      await page.locator('[data-step-move="agent"]').click();
      const row = page.locator('tr[data-select-step="TASK-0103:W1"]');
      // The mapped double-click cannot work in this window: its first click opens the step dialog over the table.
      // F2 on the focused row, listed only in the keyboard guide, is the way that is left.
      await row.locator(".step-title-cell").dblclick();
      await page.locator("#work-item-dialog[open]").waitFor();
      await page.keyboard.press("Escape");
      await row.press("F2");
      await page.waitForTimeout(300);
      await page.locator("input.step-title-input").fill("Profile a cold load and list the top ten costs");
      await page.keyboard.press("Enter");
      await row.getByText("top ten").waitFor();
      return "The item asks for the top ten costs now.";
    },
    tests: "The hidden control: a double-click that only a browser tooltip announces, scored as told (0.7). In this 1280 px window it cannot work, and only F2 is left.",
  },
  {
    id: "check-back",
    start: "/",
    goal: "Moving billing to the queue is stuck until another team delivers, and they now say it will take about a month. Arrange for this piece of work to come back to your attention in four weeks.",
    scenario: "check_back",
    path: 0,
    hits: [
      { url: /view=tasks/ },
      { js: `document.querySelector("#status-menu").matches(":popover-open")` },
      // The notice names the date, so a shorter length does not count.
      { js: `new RegExp("check in .*\\\\b" + new Date(Date.now() + 28 * 864e5).getDate() + "\\\\b", "i").test(document.querySelector("#toaster").textContent)` },
    ],
    oracle: ({ ctx }) => {
      const front = read(ctx, "tasks/TASK-0102/TASK-0102.md").split("\n---")[0];
      const date = front.match(/^check_in: (\S+)$/m)?.[1];
      // Relative to the run's own day, so the case holds on any date.
      const days = date ? (Date.parse(date) - Date.now()) / 864e5 : 0;
      return /^status: waiting$/m.test(front) && days > 26 && days < 29;
    },
    golden: async (page) => {
      await page.locator("#open-tasks").click();
      await page.locator('tr[data-select-task$="TASK-0102.md"] .task-status-mark').click();
      await page.waitForTimeout(300);
      await page.locator("#status-menu").getByRole("menuitem", { name: "4w" }).click();
      await page.locator("#toaster").getByText(/check in/i).waitFor();
      return "It comes back in four weeks.";
    },
    tests: "The hard case: an unlabelled mark (0.85, extrapolated in the odds table) opens a menu whose 4w is not the person's word (0.65).",
  },
  {
    id: "feedback",
    start: "/",
    goal: "The recurring check on invitation deliveries suggested looking into the slow invitations. You are not ready to decide on that. But next time you want the check to also say who already owns the problem. Pass that on for its future runs, and leave the suggestion undecided.",
    scenario: "feedback",
    path: 0,
    hits: [
      { url: /view=needs/ },
      { js: `/18 invitations took over ten minutes/.test(document.querySelector("#chunks").innerText)` },
      { js: `!!document.querySelector('form:popover-open textarea[aria-label="Routine feedback"]')` },
      { js: `/own/i.test(document.querySelector('form:popover-open textarea[aria-label="Routine feedback"]')?.value)` },
      { js: `!!document.querySelector("details.rt-feedback")` },
    ],
    oracle: ({ ctx }) => {
      const dir = "reference/delivery-audit/records";
      const files = readdirSync(join(workspace(ctx), dir)).filter((f) => !f.startsWith("run-"));
      return files.length > 0 && files.every((f) => f.startsWith("feedback-"))
        && files.some((f) => { const saved = JSON.parse(read(ctx, `${dir}/${f}`)); return /:latency$/.test(saved.key) && /own|responsib/i.test(saved.text); });
    },
    golden: async (page) => {
      await page.locator("#open-needs").click();
      await page.locator("tr.code-row", { hasText: "Investigate slow invitations" }).click();
      await page.getByRole("button", { name: "Give feedback" }).click();
      await page.waitForTimeout(300);
      await page.getByLabel("Routine feedback").fill("Include the existing owner next time");
      await page.waitForTimeout(300);
      await page.getByRole("button", { name: "Save note" }).click();
      await page.locator("details.rt-feedback").waitFor();
      return "The check will name the owner next time, and the suggestion is still open.";
    },
    tests: "The repo's own scenario with its own odds: a multi-step save where the wrong button closes or queues the suggestion.",
  },
];
