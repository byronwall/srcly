import * as d3 from "d3";
import { metricDef } from "../../utils/metricsStore";
import { metricIsNA } from "../treemap/utils/colors";

/**
 * The calm color rule, as numbers. In one scope (the repo, or the folder or
 * file in view) only the hottest few units get a color. The rank that decides "hottest" is
 * worked out here once, from data, and kept as two badness bounds. The same
 * pass records the answer for every unit and container in the scope, keyed
 * by the unit's scan identity (`sigKey`), so the treemap, the sidebar, Hot
 * Spots, the Graph and tooltips read one model and agree by construction,
 * even on copies of a node (the treemap clones scopes) and on rows the scan
 * does not have (a group of same-named siblings shows its worst member).
 *
 * Badness is one number per unit: the unit's own raw value, negated for a
 * lower-worse metric, so "worse" is always "greater".
 *  - higher-worse: badness = value.
 *  - lower-worse: badness = -value (the low values get the color).
 *  - neutral (LOC, size, counts): treated as higher-worse. The catalog still
 *    gives these a [fine, midpoint, needs attention] domain and the treemap
 *    has always colored their high end, so "the biggest files here" keeps a
 *    color. Hot Spots does not rank neutral metrics; that is its own rule.
 *  - color_per_file: a unit is a file or a function, never a folder, so its
 *    badness is its own value with no division by `file_count`. (The old
 *    ramp divided only folder totals.) A folder shows its worst file through
 *    `nodeSignal`, not a color for its own total.
 *
 * The floor uses the catalog ramp position `t` of the same value. `t` never
 * falls as badness rises, and values past the domain top (all `t` = 1) still
 * order by badness, so they do not collapse into one group.
 */

export type Signal = "red" | "yellow" | "na" | null; // null = calm / no mention
export const SIGNAL_FILL: { red: string; yellow: string } = { red: "#D63A2A", yellow: "#F4CB2C" };

export type SignalBand = {
  signal: "red" | "yellow" | "calm" | "na";
  /** Real raw values of the units in the band; null for the N/A band. */
  min: number | null;
  max: number | null;
  count: number;
};

export type Cutoffs = {
  metricId: string;
  /** What the key counts: files in a folder, functions inside a file. */
  unit: "file" | "function";
  /** For the legend: red, yellow, calm, na; only the non-empty ones, hottest first. */
  bands: SignalBand[];
  /** Which end of the raw scale is bad; the legend writes "≥" or "≤" from it. */
  worse: "higher" | "lower";
  /** Raw value at each cutoff ("red at CCN ≥ 79"); null when nothing reached it. */
  red: number | null;
  yellow: number | null;
  /** The same cutoffs as badness bounds (`Infinity` = none). `signalOf` reads these. */
  redMin: number;
  yellowMin: number;
  /**
   * The model: each ranked unit's level, and each container's worst level,
   * by `sigKey`. A unit the ranking left out (a file the treemap's filters
   * hide) is in neither map, so it gets no mention.
   */
  levels: Map<string, Level>;
};

/** 0 nothing ranked, 1 all N/A, 2 calm, 3 yellow, 4 red. */
export type Level = 0 | 1 | 2 | 3 | 4;
const LEVEL = { na: 1, calm: 2, yellow: 3, red: 4 } as const;
const SIGNAL_AT: Signal[] = [null, "na", null, "yellow", "red"];

/** A node's scan identity: its path for a folder or file, else its parent's key and `name@line`. Copies keep it. */
export const SIG_KEY = "sigKey";
const keyOf = (n: any): string | undefined => n?.[SIG_KEY];

/**
 * Gives every node under `root` its `sigKey`, once. App runs it on each scan
 * as it arrives; `buildCutoffs` runs it on a scope that has none (tests,
 * synthetic scopes). Spread copies of a keyed node carry the key.
 */
export function keyScan(root: any, parentKey = "", taken?: Set<string>): void {
  if (!root || typeof root !== "object" || keyOf(root) !== undefined) return;
  const own = root.type === "folder" || root.type === "file" ? root.path : undefined;
  let key = own ?? `${parentKey}/${root.name ?? ""}${root.start_line ? `@${root.start_line}` : ""}`;
  // Siblings can share a name and a line (two `object` literals on line 81): number the repeats.
  for (let n = 2; taken?.has(key); n++) key = `${key.replace(/#\d+$/, "")}#${n}`;
  taken?.add(key);
  root[SIG_KEY] = key;
  const siblings = new Set<string>();
  for (const child of root.children ?? []) keyScan(child, key, siblings);
}

/** Red: the hottest 3% of the scope's weight. Yellow: the next 5%. */
export const RED_RANK = 0.97;
export const YELLOW_RANK = 0.92;
/** A color also needs the value itself to be notable: a floor on the catalog ramp position. */
export const RED_FLOOR = 0.5;
export const YELLOW_FLOOR = 0.3;

type Unit = { node: any; b: number; raw: number; weight: number };

const isBody = (n: any) => n?.type === "function_body" || n?.type === "file_body" || n?.name === "(body)";
const isContainer = (n: any) => n?.type === "folder" || n?.type === "file";
const isUnit = (unit: Cutoffs["unit"], n: any) =>
  unit === "file" ? n?.type === "file" : !!n && !isContainer(n) && !isBody(n);

/** A measured value as a number; anything unreadable counts as 0, as the ramp does. */
const rawOf = (metricId: string, metrics: Record<string, unknown> | undefined) => {
  const n = Number(metrics?.[metricId]);
  return Number.isFinite(n) ? n : 0;
};

/** Ramp position that never falls as badness rises (flipped if the domain runs against the direction). */
function positionOf(metricId: string, sign: 1 | -1) {
  const domain = metricDef(metricId)?.color_domain ?? [0, 10, 50];
  const t = d3.scaleLinear().domain(domain).range([0, 0.5, 1]).clamp(true);
  const hotAtHigh = domain[2] >= domain[0];
  const flip = hotAtHigh !== (sign === 1);
  // The ramp reads a value at or below 0 as 0 (`treemapRampPosition`).
  return (raw: number) => {
    const p = t(raw > 0 ? raw : 0);
    return flip ? 1 - p : p;
  };
}

function walkUnits(unit: Cutoffs["unit"], node: any, out: any[]) {
  for (const c of node?.children ?? []) {
    if (isBody(c)) continue;
    if (isUnit(unit, c)) out.push(c);
    // Files hold no files; functions can hold functions.
    if (unit === "function" || c?.type !== "file") walkUnits(unit, c, out);
  }
}

/** What one vote is in a scope: a file of a folder, or a function of a file. */
const unitOf = (scope: any | null): Cutoffs["unit"] => (scope?.type && scope.type !== "folder" ? "function" : "file");

const EMPTY = (metricId: string, unit: Cutoffs["unit"], worse: Cutoffs["worse"]): Cutoffs => ({
  metricId, unit, worse, bands: [], red: null, yellow: null, redMin: Infinity, yellowMin: Infinity, levels: new Map(),
});

/**
 * Cutoffs for one scope (a scan tree node) and one metric. A folder ranks
 * its files by LOC, which is the treemap's area. A file (or a function)
 * ranks the functions inside it, one vote each.
 */
export function buildCutoffs(scope: any | null, metricId: string): Cutoffs {
  const sign: 1 | -1 = metricDef(metricId)?.direction === "lower-worse" ? -1 : 1;
  const worse = sign === 1 ? "higher" : "lower";
  const unit = unitOf(scope);
  const c = EMPTY(metricId, unit, worse);
  if (!scope) return c;
  if (keyOf(scope) === undefined) keyScan(scope);

  const nodes: any[] = [];
  walkUnits(unit, scope, nodes);

  const units: Unit[] = [];
  for (const node of nodes) {
    if (metricIsNA(metricId, node.metrics)) continue;
    const raw = rawOf(metricId, node.metrics);
    const loc = Number(node.metrics?.loc);
    // `+ 0` turns -0 into 0, so a measured 0 is one group under either sign.
    units.push({ node, raw, b: sign * raw + 0, weight: unit === "function" ? 1 : loc > 0 ? loc : 0 });
  }

  units.sort((x, y) => x.b - y.b);
  let total = units.reduce((sum, u) => sum + u.weight, 0);
  // No LOC anywhere (an empty or unmeasured scope): one vote per file.
  if (total <= 0) {
    for (const u of units) u.weight = 1;
    total = units.length || 1;
  }

  // Equal badness shares one rank: the cumulative weight where the group
  // ends, so the hottest group reaches 1. Rank and position both rise with
  // badness, so the first group to pass a test starts that band.
  const position = positionOf(metricId, sign);
  let sum = 0;
  for (let start = 0; start < units.length; ) {
    let end = start;
    while (end < units.length && units[end].b === units[start].b) {
      sum += units[end].weight;
      end += 1;
    }
    const rank = sum / total;
    const t = position(units[start].raw);
    if (c.yellowMin === Infinity && rank >= YELLOW_RANK && t >= YELLOW_FLOOR) c.yellowMin = units[start].b;
    if (c.redMin === Infinity && rank >= RED_RANK && t >= RED_FLOOR) c.redMin = units[start].b;
    start = end;
  }
  // Red starts at or above yellow; when they start together there is no yellow band.
  c.red = c.redMin === Infinity ? null : sign * c.redMin + 0;
  c.yellow = c.yellowMin === Infinity || c.yellowMin >= c.redMin ? null : sign * c.yellowMin + 0;

  c.bands = bandsOf(c, nodes);
  record(c, scope);
  return c;
}

/** The key's bands for some units: each color's real range and count. */
function bandsOf(c: Cutoffs, nodes: any[]): SignalBand[] {
  const band = (signal: SignalBand["signal"]): SignalBand => ({ signal, min: null, max: null, count: 0 });
  const bands = { red: band("red"), yellow: band("yellow"), calm: band("calm"), na: band("na") };
  for (const node of nodes) {
    const b = bands[signalOf(c, node.metrics) ?? "calm"];
    b.count += 1;
    if (b.signal === "na") continue;
    const raw = rawOf(c.metricId, node.metrics);
    b.min = b.min === null ? raw : Math.min(b.min, raw);
    b.max = b.max === null ? raw : Math.max(b.max, raw);
  }
  return [bands.red, bands.yellow, bands.calm, bands.na].filter((b) => b.count > 0);
}

/**
 * A wider scope's cutoffs (the repo's), as one view inside it shows them: the
 * colors stay the wider scope's, and the key counts only the view's units,
 * which are functions when the view is inside one file.
 */
export function cutoffsInView(c: Cutoffs, view: any | null): Cutoffs {
  const unit = unitOf(view);
  const nodes: any[] = [];
  walkUnits(unit, view, nodes);
  return { ...c, unit, bands: bandsOf(c, nodes) };
}

/**
 * The view's key with the files of `boxes` outside it (the Graph's neighbors) counted too, so no box has a
 * color the key leaves out. A file the cutoffs did not rank shows no color, and is not counted.
 */
export function withOutside(c: Cutoffs, view: any | null, boxes: any[]): Cutoffs {
  const at = view?.path;
  const under = (path: string, top: string) => path === top || path.startsWith(`${top}/`) || path.startsWith(`${top}::`);
  const files: any[] = [];
  walkUnits("file", { children: boxes }, files);
  const outside = [...new Set(files)].filter((f) => at && c.levels.has(keyOf(f) ?? "") && !under(f.path, at) && !under(at, f.path));
  if (!outside.length) return c;
  const pick = (of: (...n: number[]) => number, a: number | null, b: number | null) => (a === null ? b : b === null ? a : of(a, b));
  const all = [...c.bands, ...bandsOf(c, outside)];
  const bands = (["red", "yellow", "calm", "na"] as const).flatMap((signal) => {
    const same = all.filter((b) => b.signal === signal);
    return same.length
      ? [same.reduce((a, b) => ({ signal, min: pick(Math.min, a.min, b.min), max: pick(Math.max, a.max, b.max), count: a.count + b.count }))]
      : [];
  });
  return { ...c, bands };
}

/** The signal for ONE node's own value: a comparison, no ranking. */
export function signalOf(c: Cutoffs, metrics: Record<string, unknown> | undefined): Signal {
  if (metricIsNA(c.metricId, metrics)) return "na";
  const b = (c.worse === "lower" ? -1 : 1) * rawOf(c.metricId, metrics);
  if (b >= c.redMin) return "red";
  if (b >= c.yellowMin) return "yellow";
  return null;
}

/**
 * Fills `levels`: each ranked unit's own level, and each node that holds
 * units the worst of them. Walks the scope as `walkUnits` does.
 */
function record(c: Cutoffs, node: any): Level {
  let level: Level = 0;
  for (const child of node?.children ?? []) {
    if (isBody(child)) continue;
    if (isUnit(c.unit, child)) {
      const own = LEVEL[signalOf(c, child.metrics) ?? "calm"];
      c.levels.set(keyOf(child)!, own);
      // A function unit can hold functions: it shows its own level, and its holder sees theirs too.
      const inner = c.unit === "function" ? record(c, child) : 0;
      level = Math.max(level, own, inner) as Level;
      // A ranked file's functions each show their own value (which one makes the file red),
      // but they do not raise the file: it shows its own.
      if (c.unit === "file") recordOwn(c, child);
    } else if (c.unit === "function" || child?.type !== "file") {
      const held = record(c, child);
      if (held > level) level = held;
    }
  }
  const key = keyOf(node);
  if (key !== undefined && !(isUnit(c.unit, node) && c.levels.has(key))) c.levels.set(key, level);
  return level;
}

/** Each function under a ranked file, by its own value against the file cutoffs. */
function recordOwn(c: Cutoffs, node: any) {
  for (const child of node?.children ?? []) {
    if (isBody(child) || isContainer(child)) continue;
    const key = keyOf(child);
    if (key !== undefined) c.levels.set(key, LEVEL[signalOf(c, child.metrics) ?? "calm"]);
    recordOwn(c, child);
  }
}

/** A node's level in the model; a row the scan lacks (no key) takes its worst member. */
function levelOf(c: Cutoffs, node: any): Level {
  if (!node || isBody(node)) return 0;
  const key = keyOf(node);
  if (key !== undefined) {
    const hit = c.levels.get(key);
    if (hit !== undefined) return hit;
    // A keyed node the scope did not rank (filtered out, or outside it).
    if (isUnit(c.unit, node) || !node.children?.length) return 0;
  }
  let level: Level = 0;
  for (const child of node.children ?? []) {
    const l = levelOf(c, child);
    if (l > level) level = l;
  }
  return level;
}

/**
 * What a row, tile or box shows. A ranked unit shows its own signal. A node
 * that holds units (a folder, a file when functions are ranked) shows the
 * worst signal it holds, so a folder chip means "holds a flagged file":
 * "na" only when every unit inside is N/A, and null when it holds none.
 */
export function nodeSignal(c: Cutoffs, node: any): Signal {
  return SIGNAL_AT[levelOf(c, node)];
}
