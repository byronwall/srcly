import * as d3 from "d3";
import { metricDef } from "../../utils/metricsStore";
import { metricIsNA } from "../treemap/utils/colors";

/**
 * The calm color rule, as numbers. In one scope (a folder, or one file) only
 * the hottest few units get a color. The rank that decides "hottest" is
 * worked out here once, from data, and kept as two badness bounds. Every
 * screen then asks one question of one value (`signalOf`), so the treemap,
 * the sidebar, Hot Spots and the Graph agree by construction.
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
  /** What was ranked: files in a folder scope, functions inside a file. */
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
   * The unit nodes that were ranked. A unit the scope shows but the ranking
   * left out (a file the treemap's filters hide) gets no mention from
   * `nodeSignal`, since these cutoffs never measured it against its peers.
   */
  ranked: WeakSet<object>;
};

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

const EMPTY = (metricId: string, unit: Cutoffs["unit"], worse: Cutoffs["worse"]): Cutoffs => ({
  metricId, unit, worse, bands: [], red: null, yellow: null, redMin: Infinity, yellowMin: Infinity, ranked: new WeakSet(),
});

/**
 * Cutoffs for one scope (a scan tree node) and one metric. A folder ranks
 * its files by LOC, which is the treemap's area. A file (or a function)
 * ranks the functions inside it, one vote each.
 */
export function buildCutoffs(scope: any | null, metricId: string): Cutoffs {
  const sign: 1 | -1 = metricDef(metricId)?.direction === "lower-worse" ? -1 : 1;
  const worse = sign === 1 ? "higher" : "lower";
  const unit: Cutoffs["unit"] = scope?.type && scope.type !== "folder" ? "function" : "file";
  const c = EMPTY(metricId, unit, worse);
  if (!scope) return c;

  const nodes: any[] = [];
  walkUnits(unit, scope, nodes);

  let naCount = 0;
  const units: Unit[] = [];
  for (const node of nodes) {
    if (node && typeof node === "object") c.ranked.add(node);
    if (metricIsNA(metricId, node.metrics)) {
      naCount += 1;
      continue;
    }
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

  const band = (signal: SignalBand["signal"]): SignalBand => ({ signal, min: null, max: null, count: 0 });
  const bands = { red: band("red"), yellow: band("yellow"), calm: band("calm"), na: band("na") };
  bands.na.count = naCount;
  for (const u of units) {
    const b = bands[signalOf(c, u.node.metrics) ?? "calm"];
    b.count += 1;
    b.min = b.min === null ? u.raw : Math.min(b.min, u.raw);
    b.max = b.max === null ? u.raw : Math.max(b.max, u.raw);
  }
  c.bands = [bands.red, bands.yellow, bands.calm, bands.na].filter((b) => b.count > 0);
  return c;
}

/** The signal for ONE node's own value: a comparison, no ranking. */
export function signalOf(c: Cutoffs, metrics: Record<string, unknown> | undefined): Signal {
  if (metricIsNA(c.metricId, metrics)) return "na";
  const b = (c.worse === "lower" ? -1 : 1) * rawOf(c.metricId, metrics);
  if (b >= c.redMin) return "red";
  if (b >= c.yellowMin) return "yellow";
  return null;
}

// Worst signal among a node's descendant units: 0 none, 1 all N/A, 2 calm, 3 yellow, 4 red.
const LEVEL = { na: 1, calm: 2, yellow: 3, red: 4 } as const;
const held = new WeakMap<Cutoffs, WeakMap<object, number>>();

function heldLevel(c: Cutoffs, node: any, memo: WeakMap<object, number>): number {
  const hit = memo.get(node);
  if (hit !== undefined) return hit;
  let level = 0;
  for (const child of node?.children ?? []) {
    if (level === 4) break;
    if (isBody(child)) continue;
    if (isUnit(c.unit, child) && c.ranked.has(child)) level = Math.max(level, LEVEL[signalOf(c, child.metrics) ?? "calm"]);
    if (c.unit === "function" || child?.type !== "file") level = Math.max(level, heldLevel(c, child, memo));
  }
  memo.set(node, level);
  return level;
}

/**
 * What a row or box shows. A ranked unit (and any function) shows its own
 * signal. A container (a folder, or a file when functions are ranked) shows
 * the worst signal it holds, so a folder chip means "holds a flagged file":
 * "na" only when every unit inside is N/A, and null when it holds none.
 */
export function nodeSignal(c: Cutoffs, node: any): Signal {
  if (!node || isBody(node)) return null;
  if (isUnit(c.unit, node)) return c.ranked.has(node) ? signalOf(c, node.metrics) : null;
  if (!isContainer(node)) return signalOf(c, node.metrics);
  let memo = held.get(c);
  if (!memo) held.set(c, (memo = new WeakMap()));
  const level = heldLevel(c, node, memo);
  return level === 4 ? "red" : level === 3 ? "yellow" : level === 1 ? "na" : null;
}
