// User flow maps ("journeys"): the payload from /api/journeys and the pure rules the view draws from.
// A map is schema v0 (docs/intent/user-flow-maps/shape-brief.md); the server normalizes it.

export type FileState = "current" | "changed" | "missing" | "unstamped" | "not-in-repo";
export type MapStatus = "fresh" | "needs-review" | "unstamped" | "no-files";

/** A screenshot: `src` is drawn; `full` (an uncropped picture) opens on click; `label` captions it. */
export interface Shot {
  src: string;
  full?: string;
  label?: string;
  below_fold?: boolean;
  inner_scroller?: boolean;
}

export interface Surface {
  id: string;
  title: string;
  group?: string | null;
  status: string;
  controls: string[];
  note?: string | null;
  files: string[];
  capabilities: string[];
  shots: Shot[];
  summary?: string | null;
  /** On every screen (a sidebar, an ask box): reachable from anywhere, so moves through it need no transition. */
  global?: boolean;
  /** A proposed screen's size estimate: S is 1 unit of work, M 2, L 4, XL 8. */
  effort?: Effort | null;
  /** The proposal a proposed screen comes from (a file beside the map, or "in-map"); null for today's screens. */
  proposal?: string | null;
  /** The page this surface is a part of: the graph draws the page as a frame around its parts. */
  part_of?: string | null;
  extra?: Record<string, unknown>;
}

export interface Effort {
  size: "S" | "M" | "L" | "XL";
  units: number;
  reason: string | null;
}

export interface Transition {
  id: string;
  from: string;
  to: string;
  label?: string | null;
  status: string;
  kind?: string | null;
  proposal?: string | null;
}

/** Why a step fails when the odds alone do not say: hard to find or do, impossible, or done with a wrong result. */
export type Outcome = "blocked" | "wrong-result" | "friction";

/** A step's `cite` checked against the repo: `file::symbol`, and the line it resolved to. */
export interface Cite {
  cite: string;
  file?: string;
  symbol?: string | null;
  /** null when the server did not check it. */
  found: boolean | null;
  line?: number | null;
  kind?: "declaration" | "name" | null;
}

export interface Step {
  at?: string;
  /** Surfaces passed through on the way to `at`. */
  via: string[];
  /** A `via` that names a transition label instead of a surface. */
  via_label?: string | null;
  /** The transition `via_label` resolves to (resolve_via in services/journeys.py); null when no move into `at` has that label; absent with no label or no move to pick from. */
  move?: string | null;
  verbs: string[];
  do?: string;
  see?: string;
  p?: number | null;
  why?: string;
  adds?: string;
  shots: Shot[];
  outcome?: Outcome | null;
  cites?: Cite[];
  /** The screen gives no sign of this move (shortcut, hover, drag, right-click, unmarked). */
  hidden?: string | null;
  /** How the person learned the move, true, or false when nothing tells them. */
  told?: string | boolean | null;
  /** The server's words for `told` ("Never shown", "Told: ⌘K hint"), the same ones `show` prints. */
  told_text?: string | null;
  /** For a new feature: the share aware of it and the share who choose it over the way they know. */
  uptake?: Uptake | null;
  /** An observer's checkpoint (a test or a reviewer confirms the result): shown, never scored. */
  check?: boolean;
  [key: string]: unknown;
}

export interface Uptake {
  aware: number;
  chooses: number;
  /** "estimate", or the launch events the figures were measured from. */
  source: string;
  measured: boolean;
}

/** Right after launch (path_launch in journeys_digest.py): who takes the path, and who takes it and gets there. */
export interface Launch {
  take: number;
  land: number | null;
  steps: number;
  measured: boolean;
  sources: string[];
  /** The server's sentence for these figures, the same one `show` prints. */
  text: string;
}

export interface JourneyPath {
  id: string;
  name: string;
  kind: string;
  steps: Step[];
  /** What the screen shows after the last step. */
  end_shots: Shot[];
  /** The proposal a proposed path comes from. */
  proposal?: string | null;
  /** Who walks it: a regular user, or a power user who knows the shortcuts. */
  user?: "regular" | "power";
  /** The path's facts from the server (services/journeys_digest.py), copied onto the path: the view never recomputes them. */
  odds?: number | null;
  survival?: (number | null)[];
  unscored_steps?: number[];
  hardest?: PathFacts["hardest"];
  outcome?: Outcome | null;
  outcome_step?: number | null;
  launch?: Launch | null;
  [key: string]: unknown;
}

export interface Expect {
  value?: string;
  where?: string;
  means?: string;
  /** The test that observes it, `<file>::<name>`, and an optional fixture path. */
  test?: string;
  test_found?: boolean;
  fixture?: string;
  /** The last result `srcly journeys record` wrote: stale when recorded at another commit or the test changed since. */
  evidence?: { state: "pass" | "fail" | "stale" | "none"; result?: "pass" | "fail"; commit?: string | null; recorded?: string; why?: string };
}

/** An expectation's recorded test result in a few words: "Passes at 1a2b3c4d", "Stale: passed at …", "No result recorded". */
export function evidenceText(e: Expect): string {
  const ev = e.evidence ?? { state: "none" as const };
  if (ev.state === "none") return "No result recorded";
  const at = `at ${(ev.commit ?? "no commit").slice(0, 8)}`;
  if (ev.state === "stale") return `Stale: ${ev.result === "pass" ? "passed" : "failed"} ${at}`;
  return `${ev.state === "pass" ? "Passes" : "Fails"} ${at}`;
}

export interface Scenario {
  id: string;
  title: string;
  who?: string;
  question?: string;
  story?: string;
  expect: Expect[];
  /** Short names of the map-wide gaps this scenario runs into. */
  gaps: string[];
  paths: JourneyPath[];
  wrong_turns?: { at?: string; turn?: string; cost?: string }[];
  [key: string]: unknown;
}

export interface Freshness {
  lock: string;
  stamped: string | null;
  map_edited: boolean;
  status: MapStatus;
  counts: Partial<Record<FileState, number>>;
  /** Each file a surface links or a step cites; a cited file names its citing steps. */
  files: { path: string; state: FileState; surfaces: string[]; steps?: { scenario: string; path: string; step: number }[] }[];
  stale_surfaces: string[];
  /** The proposal files beside the map, against the stamp. */
  proposals?: { file: string; state: "current" | "changed" | "added" | "removed" }[];
  /** "incomplete": stamped before proposals and cited code were recorded, so it needs a new stamp. */
  coverage?: "complete" | "incomplete";
  /** The commit the stamp was made at, and why it was stamped when linked files changed and the map did not. */
  commit?: string | null;
  reason?: string | null;
}

/** One path at a glance, computed on the server (services/journeys_digest.py). */
export interface PathFacts {
  id: string;
  name: string;
  kind: string;
  steps: number;
  /** 0 when a step is blocked or gives a wrong result; null when a step has no estimate. */
  odds: number | null;
  /** blocked or wrong-result when a step ends the job (blocked wins), at `outcome_step`; null when the path works. */
  outcome: Outcome | null;
  outcome_step: number | null;
  /** Right after launch, when any step carries `uptake`; null otherwise. */
  launch: Launch | null;
  /** The step with the lowest estimate: the one fewest people get past (a blocked or wrong step counts as 0). */
  hardest: { step: number; p: number; at?: string; outcome?: Outcome } | null;
  /** The step that loses the most of the people who start (an early weak step can beat a later weaker one). */
  biggest_loss: { step: number; lost: number; at?: string } | null;
  think_steps: number;
  unmapped_moves: number;
  /** Share still on the path after each step: the path's funnel; null from the first step with no estimate on. */
  survival: (number | null)[];
  /** The steps that still need an estimate when they leave the path unscored (odds null); else empty. */
  unscored_steps: number[];
  /** Steps with an estimate, and how many of those give a reason (`why`). */
  estimates: number;
  reasons: number;
}

export interface ScenarioFacts {
  id: string;
  title: string;
  question?: string | null;
  paths: PathFacts[];
  best_today: string | null;
  best_proposed: string | null;
  /** Each kind's best scored path, else its first (unscored) path: the comparison's cell for that kind. */
  best_by_kind: Record<string, string>;
  /** Paths a step without an estimate leaves out of the comparison. */
  unscored: string[];
  /** What the best path today, and the best proposed path, come to. */
  today_outcome: "blocked" | "wrong-result" | "possible" | null;
  proposed_outcome: "blocked" | "wrong-result" | "possible" | null;
  /** Proposed odds minus the best odds today, when both exist. */
  lift: number | null;
  /** The proposed path's steps that need something built. */
  needs: { step: number; at: string; adds: string | null; new_surface: boolean; power?: true }[];
  flags: ("proposal-not-better" | "works-today")[];
  /** The best path a person clicks through today, and what the proposal adds over it. */
  best_click: string | null;
  click_lift: number | null;
  /** Build it or not, in one sentence (the CLI prints it; the view composes its own line from the same facts). */
  decision: { verdict: "build" | "weak" | "power" | "no" | "unknown"; sentence: string } | null;
  /** The same job for someone who knows the shortcuts, compared apart; null when no path is walked for them. */
  power: { today: string | null; proposed: string | null; lift: number | null; steps_saved: number | null; better: boolean; text: string } | null;
  /** Steps standing on (or passing through) a surface whose linked files changed since the stamp. */
  stale_steps: { path: string; step: number; at?: string }[];
}

export interface Analysis {
  headline: string | null;
  scenarios: ScenarioFacts[];
  /**
   * Proposed surfaces: what the proposals need built. `lift` is each needing scenario's lift split evenly among
   * its new screens; `value` is lift points per unit of effort (null when the screen has no size).
   */
  build: {
    surface: string;
    title: string;
    scenarios: string[];
    steps: number;
    adds: string[];
    lift: number;
    effort: Effort | null;
    value: number | null;
    /** The page at the top of the screen's `part_of` chain; null for a screen that is no part. */
    page?: string | null;
  }[];
  /**
   * The build list rolled up by page: each page with parts in the list, in the order its best row ranks. `rows` are
   * build screens, the page's own first when the page is new; `value` is null while any of them has no size.
   */
  pages?: { surface: string; title: string; status: string; rows: string[]; lift: number; units: number; unsized: string[]; value: number | null }[];
  /** "value" (points per unit of work) once every build screen has a size; "lift" while any lacks one. */
  build_rank: "value" | "lift";
  /** Build screens with no effort size. */
  unsized: string[];
  unused_moves: string[];
  counts: Record<string, number>;
}

export interface JourneyMap {
  file: string;
  map: string;
  title: string;
  subtitle?: string | null;
  modalities: string[];
  groups: { id: string; label: string }[];
  surfaces: Surface[];
  transitions: Transition[];
  scenarios: Scenario[];
  verbs: Record<string, string>;
  verb_docs: Record<string, string>;
  context?: string | null;
  sources: { label?: string; href?: string; note?: string }[];
  gaps?: { title?: string; detail?: string; scenarios?: string[] }[] | null;
  capabilities: { map: boolean; ids: Record<string, { exists: boolean | null; title?: string; promise?: string }> };
  freshness: Freshness;
  problems: Problem[];
  meta: Record<string, unknown>;
  analysis: Analysis;
  /** The selection this payload was read with: "today", a proposal's id, or "all". */
  proposal: string;
  /** Where the proposal files live: `<map path without .yaml>/`. */
  proposal_folder: string;
  /** One row per proposal, then All (when there is any), for the picker and the Proposals page. */
  proposals: ProposalRow[];
  /** The proposals in the order they can be built: each after the ones it uses, with its own size and the running total. */
  build_order: BuildStep[];
  /** What is on screen together in a dense app, state by state; null for a map without the block. */
  viewport: Viewport | null;
}

/** How a pane stands to what is picked: marks it, shows something else, marks nothing, or the map does not say. */
export type PaneMark = "pick" | "other" | "nothing" | "unsaid";

export interface ViewState {
  id: string;
  title: string;
  from: string | null;
  /** Pane id → the surface it holds; an empty pane is left out. */
  shows: Record<string, string>;
  /** What is picked; false: the map says nothing is; null: it does not say. */
  pick: string | false | null;
  about: Record<string, string | false | null>;
  /** What a pane shows for the pick when it uses other words. */
  words: Record<string, string>;
  marks: Record<string, PaneMark>;
  /** The panes this state changes against the one it comes from. */
  changed: string[];
  note?: string | null;
  shots: Shot[];
}

export interface ViewAction {
  id: string;
  /** The surface it is done on; null for a key that works anywhere. */
  in: string | null;
  states: string[];
  object: string | null;
  do: string;
  does: string;
  /** Tried here, and nothing happened. */
  dead: boolean;
  to: string | null;
  /** Text names it, false says there is none, null is not said. */
  back: string | boolean | null;
  hint: string | boolean | null;
  uses_pick: boolean | null;
  results: string[];
  tells: string | boolean | null;
  note?: string | null;
  cites: Cite[];
  stale: boolean;
}

export interface ViewFinding {
  id: string;
  rule: string;
  text: string;
  states: string[];
  actions: string[];
  /** The reason that closes it, when the map says it is intended. */
  meant: string | null;
  /** The states that show it, in the order it happens, each with what to look at. */
  evidence: { state: string; say: string }[];
}

/** The one change that would close some findings, and a brief to hand on. */
export interface ViewChange {
  text: string;
  rule: string;
  findings: string[];
  brief: string;
}

/** What one gesture on one object does in one pane of one view (services/journeys_controls.py). */
export interface ControlCell {
  view: string;
  in: string | null;
  actions: string[];
  does: string[];
  /** Tried here, and nothing happened. */
  dead: boolean;
  /** States of this view where the map says nothing of the gesture, though it does in others. */
  silent: string[];
  /** The object is here and the map does not say what the gesture does to it. */
  untried: boolean;
}

/** One thing a gesture does on one object, and every pane where it does it. */
export interface ControlAnswer {
  does: string;
  kind: "works" | "dead" | "untried";
  places: string[];
  actions: string[];
  /** The states of its panes where the map says nothing of the gesture. */
  silent: { in: string | null; states: string[] }[];
}

export interface ViewRoute {
  object: string | null;
  does: string;
  ways: { in: string | null; do: string; states: string[]; actions: string[]; hint: string | boolean | null; uses_pick: boolean | null; one_meaning: boolean }[];
}

/** The viewport block as the server read it (services/journeys_viewport.py): the view draws it and works out nothing. */
export interface Viewport {
  window: string | null;
  panes: { id: string; title: string; at: "left" | "main" | "right" | "top" | "bottom" | "over" }[];
  states: ViewState[];
  actions: ViewAction[];
  findings: ViewFinding[];
  unsaid: string[];
  routes: ViewRoute[];
  changes: ViewChange[];
  controls: {
    views: { id: string; title: string; surfaces: (string | null)[] }[];
    rows: { object: string | null; do: string; cells: ControlCell[]; answers: ControlAnswer[] }[];
    /** Action ids with nothing to compare: a button, or what an overlay offers. */
    single: string[];
    untried: { object: string | null; do: string; in: string; view: string }[];
  };
}

export const FINDING_LABEL: Record<string, string> = {
  "pick-not-marked": "Pick not marked in the main view",
  "panes-disagree": "Panes disagree",
  "pick-lost": "Pick lost on a view change",
  "two-results": "One gesture, two results",
  "panes-differ": "One gesture, a result per pane",
  "unclear-result": "Result not clear beforehand",
  "no-way-back": "No way back",
  "one-pane-only": "Works in one pane only",
  unhinted: "Nothing on screen says so",
  "pick-ignored": "Pick ignored",
};

export const STATE_W = 232;
export const STATE_H = 160;
const STATE_GAP_X = 44;
const STATE_GAP_Y = 64;

/**
 * Where each state is drawn: a row for each surface the main pane holds, in map order, so a row reads as one view and
 * what can happen in it. A row longer than the map is wide wraps.
 */
export function stateLayout(v: Viewport) {
  const mains = v.panes.filter((p) => p.at === "main").map((p) => p.id);
  const rows = new Map<string, ViewState[]>();
  for (const s of v.states) {
    const key = mains.map((m) => s.shows[m] ?? "").join("|");
    rows.set(key, [...(rows.get(key) ?? []), s]);
  }
  const wide = Math.max(4, Math.ceil(Math.sqrt(v.states.length * 1.5)));
  const at: Record<string, { col: number; row: number; x: number; y: number }> = {};
  let row = 0;
  for (const states of rows.values()) {
    states.forEach((s, i) => {
      const col = i % wide;
      const r = row + Math.floor(i / wide);
      at[s.id] = { col, row: r, x: col * (STATE_W + STATE_GAP_X), y: r * (STATE_H + STATE_GAP_Y) };
    });
    row += Math.ceil(states.length / wide);
  }
  const cols = Math.max(1, ...Object.values(at).map((p) => p.col + 1));
  // Room above the first row for the labels an arrow puts on a state.
  return { at, wide, bounds: { x: 0, y: -28, width: cols * (STATE_W + STATE_GAP_X) - STATE_GAP_X, height: row * (STATE_H + STATE_GAP_Y) - STATE_GAP_Y + 28 } };
}

/** An arrow between two states: straight to a neighbour, over the top along a row, from edge to edge across rows. */
export function statePath(l: ReturnType<typeof stateLayout>, from: string, to: string): string {
  const a = l.at[from];
  const b = l.at[to];
  // Each arrow leaves and lands at a place of its own along the edge, so two never lie on each other.
  const port = (box: typeof a, other: typeof a) => box.x + STATE_W * (0.15 + (0.7 * (other.col + 0.5 * (other.row % 2) + 0.25)) / (l.wide + 0.5));
  if (a.row === b.row) {
    const right = b.col > a.col;
    if (Math.abs(b.col - a.col) === 1) {
      const y = a.y + STATE_H * (right ? 0.45 : 0.6);
      return `M${right ? a.x + STATE_W : a.x},${y} L${right ? b.x : b.x + STATE_W},${y}`;
    }
    const x1 = port(a, b);
    const x2 = port(b, a);
    const up = 18 + 7 * Math.abs(b.col - a.col);
    return `M${x1},${a.y} C${x1},${a.y - up} ${x2},${b.y - up} ${x2},${b.y}`;
  }
  const down = b.row > a.row;
  if (a.col === b.col && Math.abs(b.row - a.row) > 1) {
    // Past the states between them, down the side: behind them it would read as leaving each one.
    const out = a.x - 14 * Math.abs(b.row - a.row);
    const [y1, y2] = [a.y + STATE_H * (down ? 0.5 : 0.35), b.y + STATE_H * (down ? 0.35 : 0.5)];
    return `M${a.x},${y1} C${out},${y1} ${out},${y1 + (y2 - y1) * 0.1} ${out},${(y1 + y2) / 2} C${out},${y1 + (y2 - y1) * 0.9} ${out},${y2} ${b.x},${y2}`;
  }
  const [x1, y1] = [port(a, b), down ? a.y + STATE_H : a.y];
  const [x2, y2] = [port(b, a), down ? b.y : b.y + STATE_H];
  const bend = (down ? 1 : -1) * STATE_GAP_Y * 0.8;
  return `M${x1},${y1} C${x1},${y1 + bend} ${x2},${y2 - bend} ${x2},${y2}`;
}

/** The actions that lead from one state to another, one arrow a pair: several ways between two states share it. */
export function stateEdges(v: Viewport): { id: string; from: string; to: string; actions: ViewAction[] }[] {
  const by = new Map<string, { id: string; from: string; to: string; actions: ViewAction[] }>();
  for (const a of v.actions)
    for (const from of a.states) {
      if (!a.to || a.to === from) continue;
      const id = `${from}>${a.to}`;
      if (!by.has(id)) by.set(id, { id, from, to: a.to, actions: [] });
      by.get(id)!.actions.push(a);
    }
  return [...by.values()];
}

export const actionText = (a: Pick<ViewAction, "do" | "object">) => [a.do, a.object].filter(Boolean).join(" ");

/**
 * The code a proposal's `touches` (capability IDs) and `concepts` (`file::symbol`) reach, measured by srcly
 * (services/footprint.py, the same numbers `srcly capabilities footprint` prints). LOC is whole files; null when the scan did not measure them.
 */
export interface Footprint {
  files: number;
  loc: number | null;
  complexity: number | null;
  /** Files the scan does not measure, left out of `loc`. */
  unmeasured: number;
  tests: number;
  /** The capabilities that claim any of the files. */
  capabilities: string[];
  capability_count: number | null;
  concepts: { query: string; found: boolean; files: number; loc: number | null }[];
  touches: { id: string; found: boolean; files: number; loc: number | null }[];
  /** Who bound the concepts' references: "checker" (the TypeScript checker) or "tree-sitter"; null with no concepts. */
  binder: string | null;
  binder_reason: string | null;
  file_loc: Record<string, number | null>;
}

/** A proposal's own footprint, and with the proposals it uses when one of them names code too. */
export interface Measured {
  own: Footprint | null;
  with_uses: Footprint | null;
}

export interface BuildStep {
  proposal: string;
  title: string;
  /** The proposals it uses, built before it. */
  uses: string[];
  /** Its own new screens. */
  screens: { id: string; title: string; size: Effort["size"] | null }[];
  /** Its own work items: sized work that adds no screen. */
  work?: { id: string; title: string; size: Effort["size"] | null }[];
  units: number;
  unsized: string[];
  /** Units of work up to and including this step. */
  total_units: number;
  points: number;
  /** It is in a cycle of `uses`, so it cannot be ordered. */
  cycle: boolean;
  /** The cycle members it waits on through its `uses`, when it is not in the cycle itself. */
  blocked_by: string[];
  /** What its own touches and concepts reach; null when it names none. */
  measured: Footprint | null;
  /** Code files (and their LOC) every step up to and including this one reaches together. */
  reached_files: number | null;
  /** Null when none of those files has a size: not measured, never 0. */
  reached_loc: number | null;
  reached_unmeasured: number | null;
}

/** A proposal at a glance, each checked and analysed against today on its own (services/journeys_proposals.py). */
export interface ProposalRow {
  id: string;
  title: string;
  summary?: string | null;
  /** The map gap titles it closes. */
  closes: string[];
  /** Other proposals whose screens and moves it stands on. */
  uses: string[];
  uses_titles: string[];
  /** Capability IDs and `file::symbol` concepts it says it changes. */
  touches: string[];
  concepts: string[];
  /** Their measured footprint; null when it names neither. */
  measured: Measured | null;
  file: string | null;
  inline: boolean;
  /** The screens it adds itself. */
  surfaces: { id: string; title: string; effort: Effort | null }[];
  moves: number;
  /** Each scenario it has a path for: the lift against the best path today. */
  scenarios: {
    scenario: string;
    lift: number | null;
    today: number | null;
    proposed: number | null;
    today_outcome: ScenarioFacts["today_outcome"];
    proposed_outcome: ScenarioFacts["proposed_outcome"];
    path: string;
    verdict: string | null;
  }[];
  covered: number;
  lifted: number;
  /** The scenarios it makes better for a power user (odds or steps); points count regular users only. */
  power?: { scenario: string; path: string; text: string }[];
  /** Lift points summed over the scenarios it improves. */
  points: number;
  /** Every screen it needs built: its own and those of every proposal it uses; `stood` when one of its paths stands on it. */
  build: { surface: string; title: string; effort: Effort | null; own: boolean; proposal: string | null; stood: boolean }[];
  /** Work items that add no screen, its own and those of every proposal it uses, each counted once. */
  work?: { id: string; title: string; effort: Effort | null; proposal: string; own: boolean }[];
  /** Units of work for every screen in `build` and every item in `work`. */
  units: number;
  unsized: string[];
  /** Points per unit of work, once every screen it needs has a size. */
  value: number | null;
  problems: Partial<Record<"error" | "warning" | "hint", number>>;
}

/** A load warning: `where` names a surface or scenario; a step's problem also names its scenario, path and step. */
export interface Problem {
  severity: "error" | "warning" | "hint" | string;
  /** The rule (services/journeys_lint.py RULES), and the YAML that clears it. */
  code?: string;
  fix?: string;
  /** A missing move's ends, so the view and the check group the steps that need one transition. */
  move?: { from: string; to: string };
  /** The proposal the problem belongs to, when it is one proposal's own. */
  proposal?: string;
  message: string;
  where?: string;
  scenario?: string;
  path?: string;
  step?: number;
}

export interface MapSummary {
  file: string;
  /** The folder the map sits in: docs/journeys, or wherever under docs/ srcly found it. */
  folder?: string;
  map?: string;
  problems?: number;
  title: string;
  surfaces?: number;
  scenarios?: number;
  /** How many proposal files sit beside it. */
  proposals?: number;
  freshness?: Pick<Freshness, "status" | "counts">;
  error?: string;
}

const q = (o: Record<string, string>) => new URLSearchParams(o).toString();

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

// One request per URL while it is pending. Journeys can take minutes on a cold repo; leaving the view and coming
// back (which mounts it again) waits on the same request instead of starting another one beside it.
const pending = new Map<string, Promise<unknown>>();
function shared<T>(url: string, read: (r: Response) => Promise<T>): Promise<T> {
  let p = pending.get(url) as Promise<T> | undefined;
  if (!p) {
    p = fetch(url)
      .then(read)
      .finally(() => pending.delete(url));
    pending.set(url, p);
  }
  return p;
}

export const fetchJourneyList = (path: string) =>
  shared(`/api/journeys?${q({ path })}`, (r) => json<{ folder: string; maps: MapSummary[] }>(r));
export const fetchJourneyMap = (path: string, file: string, proposal?: string | null) =>
  shared(`/api/journeys/map?${q({ path, file, ...(proposal ? { proposal } : {}) })}`, (r) => json<JourneyMap>(r));
/** A person marking the map reviewed in the view is the review: the reason says so, and the lock keeps it. */
export const stampJourneyMap = (path: string, file: string, reason = "Marked reviewed in the srcly view") =>
  fetch(`/api/journeys/stamp?${q({ path, file, reason })}`, { method: "POST" }).then((r) => json<JourneyMap>(r));
export const fetchJourneyVersion = (path: string, file: string) =>
  fetch(`/api/journeys/version?${q({ path, file })}`).then((r) => json<{ version: string }>(r));

/** A file a map links, seen from the code: which map and surface name it, and how many scenario steps stand there. */
export interface FileJourney {
  map: string;
  map_title: string;
  surface: string;
  surface_title: string;
  steps: number;
  state: FileState | null;
}
export const fetchJourneyFiles = (path: string) =>
  fetch(`/api/journeys/files?${q({ path })}`).then((r) => json<{ files: Record<string, FileJourney[]> }>(r));
export const assetUrl = (path: string, file: string, src: string) => `/api/journeys/asset?${q({ path, file, src })}`;

/** The odds of a whole path, as the server computed them: 0 when a step is blocked, null when a step has no estimate. */
export const pathOdds = (path: JourneyPath): number | null => path.odds ?? null;

/** The share still on the path after each step (the server's funnel), so the step list can show where a path loses people. */
export const cumulativeOdds = (path: JourneyPath): (number | null)[] => path.survival ?? [];

/** A path at a glance: its odds and outcome, step count, and the step fewest people get past. */
export function pathSummary(path: JourneyPath): { odds: number | null; outcome: Outcome | null; steps: number; worst: { step: number; p: number } | null } {
  const h = path.hardest;
  return { odds: pathOdds(path), outcome: path.outcome ?? null, steps: path.steps.length, worst: h ? { step: h.step, p: h.p } : null };
}

const OUTCOME_TEXT: Partial<Record<string, string>> = { blocked: "not possible", "wrong-result": "wrong result" };

/** A path's result as a person reads it: "not possible", "wrong result", "unscored", or its odds (odds_text in journeys_digest.py). */
export const oddsText = (p: number | null, outcome?: string | null, unscored?: number[] | null) =>
  p == null && unscored?.length && !outcome ? "unscored" : OUTCOME_TEXT[outcome ?? ""] ?? pct(p);

/** "step 2 needs an estimate (p)" for an unscored path, else "" (unscored_text in journeys_digest.py). */
export const unscoredText = (steps?: number[] | null) =>
  steps?.length ? `step${steps.length > 1 ? "s" : ""} ${steps.join(", ")} need${steps.length === 1 ? "s" : ""} an estimate (p)` : "";

/** A path's tone: a blocked or wrong path is a break, not low odds. */
export const resultTone = (p: number | null, outcome?: string | null) => (outcome && OUTCOME_TEXT[outcome] ? "break" : oddsTone(p));

/** One step's result: a blocked or wrong-result step says so; any other shows its estimate. */
export const stepText = (s: Step) =>
  s.check ? "check" : s.outcome === "blocked" ? "blocked" : s.outcome === "wrong-result" ? "wrong" : pct(typeof s.p === "number" ? s.p : null);
export const stepTone = (s: Step) => (s.check ? oddsTone(null) : s.outcome && OUTCOME_TEXT[s.outcome] ? "break" : oddsTone(typeof s.p === "number" ? s.p : null));

/** The load warnings that name one step of a path, by step number. */
export function stepProblems(map: JourneyMap, scenario: string, path: string): Map<number, Problem[]> {
  const out = new Map<number, Problem[]>();
  for (const p of map.problems) {
    if (p.scenario !== scenario || p.path !== path || typeof p.step !== "number") continue;
    out.set(p.step, [...(out.get(p.step) ?? []), p]);
  }
  return out;
}

/** Everything the graph layout depends on, so a reload that changes only prose keeps the drawing and the camera. */
export const graphSignature = (map: JourneyMap) => JSON.stringify(graphInput(map));

/** Low odds need attention (red), middling ones are a weak spot (amber); good odds stay neutral. */
export const oddsTone = (p: number | null): "lo" | "mid" | "ok" | "none" => (p == null ? "none" : p < 0.4 ? "lo" : p < 0.7 ? "mid" : "ok");
export const pct = (p: number | null) => (p == null ? "–" : p > 0 && p < 0.01 ? "<1%" : `${Math.round(p * 100)}%`);

export interface LitPath {
  /** Surface id → the step numbers (1-based) that stand on it. */
  badges: Map<string, number[]>;
  /** Surfaces a step passes through (`via`) without standing on them. */
  passes: Set<string>;
  /** Transition ids the path walks. */
  edges: Set<string>;
  /** Moves between two surfaces that the map has no transition for: step number → from → to. */
  unmapped: { step: number; from: string; to: string }[];
  /**
   * Moves into a surface that is on every screen (a sidebar, an ask box): the map needs no transition for them,
   * but the graph draws a dashed hop so the path does not seem to jump from one box to another.
   */
  jumps: { step: number; from: string; to: string; how: "everywhere" | "on-screen" }[];
  /**
   * How the person got into each step (1-based): the move's label when the map has one, else how the hop is made
   * (a surface on every screen, one on the screen they are on, or a move the map is missing). None for a first step
   * or a step that stays on its screen.
   */
  into: Map<number, Into>;
  /** Every move the path walks, with the step it walks it for (a step through `via` can walk several). */
  walks: { step: number; edge: string }[];
}

export type Into = { from: string; label: string | null; how: "move" | "everywhere" | "on-screen" | "on-page" | "missing"; edge?: string };

/** Each part (`part_of`) → the page at the top of its chain; a surface that is no part maps to itself. */
export function pageRoots(map: JourneyMap): Map<string, string> {
  const up = new Map(map.surfaces.filter((s) => s.part_of).map((s) => [s.id, s.part_of!]));
  const roots = new Map<string, string>();
  for (const s of map.surfaces) {
    let top = s.id;
    const seen = new Set([top]);
    while (up.has(top) && !seen.has(up.get(top)!)) seen.add((top = up.get(top)!));
    roots.set(s.id, top);
  }
  return roots;
}

/**
 * What a path lights on the graph: its surfaces with step numbers, and the transitions between consecutive
 * steps on different surfaces (a step's `via` picks among several by label). A move with no transition is named.
 */
export function litPath(map: JourneyMap, path: JourneyPath | null): LitPath {
  const badges = new Map<string, number[]>();
  const passes = new Set<string>();
  const edges = new Set<string>();
  const unmapped: LitPath["unmapped"] = [];
  const jumps: LitPath["jumps"] = [];
  const into: LitPath["into"] = new Map();
  const walks: LitPath["walks"] = [];
  if (!path) return { badges, passes, edges, unmapped, jumps, into, walks };
  const globals = new Set(map.surfaces.filter((s) => s.global).map((s) => s.id));
  const roots = pageRoots(map);
  let prev: string | undefined;
  // `sel` is a step's `via` label and the transition the server resolved it to: an unresolved label is a missing move.
  const move = (from: string, to: string, step: number, sel?: { move: string | null }) => {
    if (from === to) return;
    const chosen = sel ? map.transitions.find((t) => t.id === sel.move) : undefined;
    if (sel && !chosen) {
      unmapped.push({ step, from, to });
      return void into.set(step, { from, label: null, how: "missing" });
    }
    const options = map.transitions.filter((t) => t.from === from && t.to === to);
    const pick = chosen ? (chosen.from === from ? chosen : undefined) : options[0];
    // The last hop into a step names how the person got there.
    const note = (v: Into) => into.set(step, v);
    if (pick) {
      edges.add(pick.id);
      walks.push({ step, edge: pick.id });
      return void note({ from, label: pick.label ?? null, how: "move", edge: pick.id });
    }
    // Between a page and its parts, or two parts of one page: the person stays on the page. The frame shows it; no line.
    if (roots.get(from) === roots.get(to)) return void note({ from, label: null, how: "on-page" });
    if (globals.has(to)) {
      jumps.push({ step, from, to, how: "everywhere" });
      return void note({ from, label: null, how: "everywhere" });
    }
    // A global surface (on every screen) that leads to `to` is the way the person went: light that move.
    const through = chosen ?? map.transitions.find((t) => t.to === to && globals.has(t.from));
    if (through) {
      passes.add(through.from);
      edges.add(through.id);
      walks.push({ step, edge: through.id });
      if (through.from !== from) jumps.push({ step, from, to: through.from, how: "everywhere" });
      note({ from: through.from, label: through.label ?? null, how: "move", edge: through.id });
    } else {
      unmapped.push({ step, from, to });
      note({ from, label: null, how: "missing" });
    }
  };
  path.steps.forEach((s, i) => {
    const at = s.at;
    if (!at) return;
    // A step that goes through the sidebar to a concept starts at the sidebar: it needs no move from the last screen.
    const via = s.via ?? [];
    via.forEach((v, j) => {
      passes.add(v);
      if (j > 0) move(via[j - 1], v, i + 1);
      // Into the first via from the last screen: a real move when the map has one, else a hop to a global surface.
      else if (prev && prev !== v) {
        const t = map.transitions.find((x) => x.from === prev && x.to === v);
        // A via surface is on the screen the person is on (the server's rule too), so no move is missing.
        if (t) {
          edges.add(t.id);
          walks.push({ step: i + 1, edge: t.id });
          into.set(i + 1, { from: prev, label: t.label ?? null, how: "move", edge: t.id });
        } else {
          const how = globals.has(v) ? "everywhere" : "on-screen";
          jumps.push({ step: i + 1, from: prev, to: v, how });
          into.set(i + 1, { from: prev, label: null, how });
        }
      }
    });
    const from = via.length ? via[via.length - 1] : prev;
    if (from) move(from, at, i + 1, s.move !== undefined ? { move: s.move } : undefined);
    badges.set(at, [...(badges.get(at) ?? []), i + 1]);
    prev = at;
  });
  return { badges, passes, edges, unmapped, jumps, into, walks };
}

// About 1.8:1, so a box's sides are long enough for several moves to land apart, and a title gets two lines.
export const NODE_W = 136;
export const NODE_H = 52;
/** A proposed screen also shows its summary, on two more lines. */
const NODE_H_PROPOSED = 76;
/** A proposed screen lists its controls, one line each: the first three, then "+N more". */
export const CONTROL_LINES = 3;
const CONTROL_H = 14;

/** The controls a proposed screen's box lists, and how many more it has. Today's screens list none. */
export function boxControls(s: Surface): { shown: string[]; more: number } {
  if (s.status !== "proposed") return { shown: [], more: 0 };
  return { shown: s.controls.slice(0, CONTROL_LINES), more: Math.max(0, s.controls.length - CONTROL_LINES) };
}

/** A box's height: title and status line, then a proposed screen's controls (or, with none, its summary). */
export function nodeHeight(s: Surface): number {
  const c = boxControls(s);
  if (c.shown.length) return NODE_H + 4 + CONTROL_H * (c.shown.length + (c.more ? 1 : 0));
  return s.status === "proposed" && s.summary ? NODE_H_PROPOSED : NODE_H;
}

/** The layout id of a page's frame. */
export const pageFrame = (id: string) => `page:${id}`;

/**
 * The layout input for @draftably/runtime/graph: groups are frames, surfaces fixed-size boxes, transitions labeled lines.
 * Groups sit side by side in one row, each a column, so a move reads left to right and no group folds under another.
 * A surface on every screen (a top bar, a sidebar) leads everywhere: its moves are not laid out, since they would cross
 * the whole canvas. The canvas draws one as a straight hop when a path walks it or its ends are hovered or selected.
 */
export function graphInput(map: JourneyMap) {
  const groupIds = new Set(map.groups.map((g) => g.id));
  const used = new Set(map.surfaces.map((s) => s.group).filter((g): g is string => !!g && groupIds.has(g)));
  const ids = new Set(map.surfaces.map((s) => s.id));
  const globals = new Set(map.surfaces.filter((s) => s.global).map((s) => s.id));
  const byId = new Map(map.surfaces.map((s) => [s.id, s]));
  // A page (a surface some part names in `part_of`) is a frame: its own box first, then its parts, in a column.
  const parts = new Map<string, Surface[]>();
  for (const s of map.surfaces) if (s.part_of && ids.has(s.part_of)) parts.set(s.part_of, [...(parts.get(s.part_of) ?? []), s]);
  const frame = (s: Surface): string | undefined =>
    s.part_of && parts.has(s.part_of) ? pageFrame(s.part_of) : s.group && used.has(s.group) ? `g:${s.group}` : undefined;
  // Each page before its parts, so the page's box heads its frame; the rest keep the map's order.
  const order: Surface[] = [];
  const put = (s: Surface) => {
    if (order.includes(s)) return;
    order.push(s);
    (parts.get(s.id) ?? []).forEach(put);
  };
  map.surfaces.filter((s) => !(s.part_of && byId.has(s.part_of))).forEach(put);
  map.surfaces.forEach(put);
  return {
    fit: "wide" as const,
    arrange: "row" as const,
    fold: "never" as const,
    groups: [
      ...map.groups.filter((g) => used.has(g.id)).map((g) => ({ id: `g:${g.id}`, label: g.label })),
      ...order.filter((s) => parts.has(s.id)).map((s) => ({ id: pageFrame(s.id), arrange: "column" as const, ...(frame(s) ? { parent: frame(s) } : {}) })),
    ],
    nodes: order.map((s) => ({
      id: s.id,
      label: s.title,
      width: NODE_W,
      height: nodeHeight(s),
      ...(parts.has(s.id) ? { parent: pageFrame(s.id) } : frame(s) ? { parent: frame(s) } : {}),
    })),
    edges: map.transitions
      .filter((t) => ids.has(t.from) && ids.has(t.to) && t.from !== t.to && !globals.has(t.from))
      .map((t) => ({ id: t.id, source: t.from, target: t.to, label: t.label ?? undefined, dashed: t.status === "proposed" })),
  };
}

/** A verb's family colors its chip: acting, asking an agent, looking, thinking. */
export const verbFamily = (verbs: Record<string, string>, v: string) => verbs[v] ?? "other";

/** One step of one path: where a move or a surface is used. */
export interface StepUse {
  scenario: string;
  path: string;
  pathName: string;
  kind: string;
  step: number;
}

/**
 * Which scenario steps walk each move and stand on each surface, over every path of the map as loaded (today's
 * paths and the selected proposal's). Built once per map, read by the graph's hover card and the rail.
 */
export function usageIndex(map: JourneyMap): { edges: Map<string, StepUse[]>; surfaces: Map<string, StepUse[]> } {
  const edges = new Map<string, StepUse[]>();
  const surfaces = new Map<string, StepUse[]>();
  const add = (m: Map<string, StepUse[]>, k: string, u: StepUse) => m.set(k, [...(m.get(k) ?? []), u]);
  for (const s of map.scenarios)
    for (const p of s.paths) {
      const lit = litPath(map, p);
      for (const w of lit.walks) add(edges, w.edge, { scenario: s.id, path: p.id, pathName: p.name, kind: p.kind, step: w.step });
      p.steps.forEach((st, i) => st.at && add(surfaces, st.at, { scenario: s.id, path: p.id, pathName: p.name, kind: p.kind, step: i + 1 }));
    }
  return { edges, surfaces };
}
