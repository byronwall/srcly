import type { Page } from "@playwright/test";

/** What one run of an app gets. `dir` is a fresh folder for this run's data. */
export type RunCtx = {
  /** The app's pinned clone. Never write to it. */
  repo: string;
  dir: string; port: number };

export type App = {
  name: string;
  /** Folder name of the checkout beside srcly's own, such as "plan-viewer". */
  source: string;
  /** Folder name of the clone, when a set drives another commit than the app's own. */
  clone?: string;
  /** Full commit the map and cases were written at. `setup` clones the app there. */
  commit: string;
  /** Shell commands that make the clone runnable: install, build. Run once, from the clone's root. */
  setup: string[];
  /** One sentence a new person is told in both briefs: what the app is for. */
  about: string;
  /** The features a read-in person was told about once: what exists, never where it is or what it is labelled. */
  told: string[];
  /** Copy fixtures into ctx.dir, create a database, and so on. */
  prepare?: (ctx: RunCtx) => Promise<void> | void;
  serve: (ctx: RunCtx) => { cmd: string; args: string[]; cwd: string; env?: Record<string, string> };
  /** Path polled until it answers below 500. */
  health: string;
  cleanup?: (ctx: RunCtx) => Promise<void> | void;
};

export type OracleCtx = { page: Page; answer: string; ctx: RunCtx };

/** When a step counts as done, checked after each action. Every key given must hold. */
export type Hit = {
  /** The label of the thing clicked, or of its nearest control. */
  target?: RegExp;
  url?: RegExp;
  /** An expression in the page that is truthy once the step is done. */
  js?: string;
  act?: "click" | "double_click" | "right_click" | "type" | "press" | "hover" | "drag" | "scroll" | "choose_option";
  key?: RegExp;
  /** The step is reading, so only the final answer shows it. */
  answer?: RegExp;
};

export type Case = {
  id: string;
  /** Path to the page the person starts on, or a function of the run when the path holds its folder. */
  start: string | ((ctx: RunCtx) => string);
  /** The job in the person's own words. No labels, no control names. */
  goal: string;
  /** The scenario and path in map.yaml that hold srcly's odds. `hits[i]` belongs to step i + 1 of that path. */
  scenario: string;
  path: number;
  hits: Hit[];
  /** Did the job get done? Reads the page, the answer or the app's data. */
  oracle: (o: OracleCtx) => Promise<boolean> | boolean;
  /** Walk the mapped path with real selectors. Returns the answer. Proves that the job can be done and that the oracle works. */
  golden: (page: Page, ctx: RunCtx) => Promise<string>;
  /** What this case tests in srcly's accounting. */
  tests: string;
};
