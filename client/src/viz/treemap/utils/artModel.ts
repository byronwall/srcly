import type { HierarchyRectangularNode } from "d3";
import { metricIsNA, treemapRampPosition } from "./colors";
import type { ArtStyle, PatternVar, TileTone } from "./artStyles";
import { nodeSignal, type Cutoffs } from "../../signal/cutoffs";

type Node = HierarchyRectangularNode<any>;

/** 0 no pattern; 1–3 the second variable's top 30%, 15% and 5% of area. */
export type PatternLevel = 0 | 1 | 2 | 3;

export type ArtTile = { fill: string; tone: TileTone; level: PatternLevel };

/** One color on the map: its real value range and file count, for the legend. */
export type LegendColor = { fill: string; min: number; max: number; files: number; na: boolean };

/** One pattern step: the second variable's real range and file count. */
export type LegendLevel = { level: PatternLevel; min: number; max: number; files: number };

export type ArtModel = {
  tiles: Map<Node, ArtTile>;
  colors: LegendColor[];
  levels: LegendLevel[];
  /** No drawn unit has a value for the pattern's variable (no Git history, not measured per function). */
  patternMissing: boolean;
  /** What one colored tile is: a file, or a function when the view is inside one file. */
  unit: "file" | "function";
};

const LEVEL_CUTS: [PatternLevel, number][] = [
  [3, 0.95],
  [2, 0.85],
  [1, 0.7],
];

const TEST_PATH = /(^|\/)(tests?|__tests__|spec|e2e)(\/|$)|\.(test|spec)\.[cm]?[jt]sx?$|(^|\/)test_[^/]*\.py$|_test\.(py|go)$/;

export const isTestPath = (path: string) => TEST_PATH.test(path);

/** The filler for a function's own lines beside its nested scopes. */
const isBody = (n: Node) => n.data?.type === "function_body" || n.data?.name === "(body)";

const area = (n: Node) => (n.x1 - n.x0) * (n.y1 - n.y0);
const num = (value: unknown) => {
  const n = Number(value);
  return value === null || value === undefined || !Number.isFinite(n) ? null : n;
};

/**
 * Rank units by a weight: drawn area for files, so a style that rations by
 * rank rations area (the hot files are usually the big ones), and 1 for
 * functions, where a file's few units would let one big one take the whole
 * top band. Units order by `key`, then the raw value.
 */
function rankBy(items: { node: Node; key: number; raw: number }[], weight: (n: Node) => number, out: Map<Node, number>) {
  items.sort((a, b) => a.key - b.key || a.raw - b.raw);
  const total = items.reduce((sum, i) => sum + weight(i.node), 0) || 1;
  // A unit's rank is where its group's weight ends, so the view's hottest
  // unit reaches 1 and equal values always share a rank (and so a color).
  let sum = 0;
  for (let start = 0; start < items.length; ) {
    let end = start;
    while (end < items.length && items[end].key === items[start].key && items[end].raw === items[start].raw) {
      sum += weight(items[end].node);
      end += 1;
    }
    for (let i = start; i < end; i++) out.set(items[i].node, sum / total);
    start = end;
  }
}

/** A function drawn as a frame around other functions (not just its own body). */
export const holdsFunctions = (n: Node) => !!n.children?.some((c) => area(c) > 0 && !isBody(c));

/**
 * One view's colors and patterns, worked out once so the canvas and the
 * legend read the same numbers.
 */
export function buildArtModel(
  nodes: Node[],
  style: ArtStyle,
  metricId: string,
  pvar: PatternVar,
  cutoffs?: Cutoffs
): ArtModel {
  // A style that reads the shared cutoffs colors a tile as every other
  // surface colors the same file; the trial styles still rank on their own.
  const shared = style.signalFill && cutoffs?.metricId === metricId ? style.signalFill : null;
  // The units colored and ranked: the view's files, except inside one file
  // (the view's root), where every function is, frames included.
  // With shared cutoffs this follows their unit, so a function scope colors its functions too.
  const inFile = shared ? cutoffs!.unit === "function" : !style.chunkFill && nodes[0]?.data?.type === "file";
  const files = nodes.filter((n) =>
    n.depth > 0 && area(n) > 0 && !isBody(n) &&
    (inFile ? n.data?.type !== "file" : n.data?.type === "file")
  );

  const colorRank = new Map<Node, number>();
  rankBy(
    files
      .filter((n) => !metricIsNA(metricId, n.data?.metrics))
      .map((n) => ({
        node: n,
        key: treemapRampPosition(metricId, n.data?.metrics ?? {}),
        raw: num(n.data?.metrics?.[metricId]) ?? 0,
      })),
    inFile ? () => 1 : area,
    colorRank
  );

  const levelOf = new Map<Node, PatternLevel>();
  let patternMissing = false;
  if (pvar.kind === "test") {
    // Scan nodes can lack a path, so read the folder names above each file.
    const pathOf = (n: Node) => n.ancestors().reverse().map((a) => String(a.data?.name ?? "")).join("/");
    for (const n of files) if (isTestPath(pathOf(n))) levelOf.set(n, 2);
  } else if (pvar.metric) {
    const metric = pvar.metric;
    const measured = files.filter((n) => num(n.data?.metrics?.[metric]) !== null);
    patternMissing = measured.length === 0;
    const rank = new Map<Node, number>();
    rankBy(
      measured.map((n) => ({ node: n, key: num(n.data.metrics[metric])!, raw: 0 })),
      inFile ? () => 1 : area,
      rank
    );
    for (const n of measured) {
      if ((num(n.data.metrics[metric]) ?? 0) <= 0) continue;
      const r = rank.get(n) ?? 0;
      const hit = LEVEL_CUTS.find(([, cut]) => r >= cut);
      if (hit) levelOf.set(n, hit[0]);
    }
  }

  const tiles = new Map<Node, ArtTile>();
  const colors = new Map<string, LegendColor & { tSum: number }>();
  const levels = new Map<PatternLevel, LegendLevel>();
  for (const n of files) {
    const metrics = n.data?.metrics ?? {};
    const na = metricIsNA(metricId, metrics);
    const t = na ? 0 : treemapRampPosition(metricId, metrics);
    const tone: TileTone = { t, rank: colorRank.get(n) ?? 0, na };
    // The model's answer for this unit (tiles are copies; the scan key finds it).
    const fill = shared ? shared[nodeSignal(cutoffs!, n.data) ?? "calm"] : style.fileFill(tone);
    // A mark needs room to read; below 8px a tile stays plain.
    const level = Math.min(n.x1 - n.x0, n.y1 - n.y0) >= 8 ? levelOf.get(n) ?? 0 : 0;
    tiles.set(n, { fill, tone, level });

    const raw = num(metrics[metricId]) ?? 0;
    const c = colors.get(fill) ?? { fill, min: Infinity, max: -Infinity, files: 0, na, tSum: 0 };
    c.files += 1;
    c.tSum += t;
    if (!na) {
      c.min = Math.min(c.min, raw);
      c.max = Math.max(c.max, raw);
      c.na = false;
    }
    colors.set(fill, c);

    if (level > 0) {
      const second = pvar.metric ? num(metrics[pvar.metric]) ?? 0 : 0;
      const l = levels.get(level) ?? { level, min: Infinity, max: -Infinity, files: 0 };
      l.files += 1;
      l.min = Math.min(l.min, second);
      l.max = Math.max(l.max, second);
      levels.set(level, l);
    }
  }

  return {
    tiles,
    // Hottest first; N/A last.
    colors: [...colors.values()]
      .sort((a, b) => Number(a.na) - Number(b.na) || b.tSum / b.files - a.tSum / a.files || b.max - a.max)
      .map(({ tSum: _t, ...c }) => c),
    levels: [...levels.values()].sort((a, b) => b.level - a.level),
    patternMissing,
    unit: inFile ? "function" : "file",
  };
}
