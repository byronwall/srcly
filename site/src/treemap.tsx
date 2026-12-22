import { hierarchy, treemap, treemapSquarify, type HierarchyRectangularNode } from 'd3-hierarchy';
import { For } from 'solid-js';
import tree from './data/tree.json';
import catalog from './data/catalog.json';

/**
 * One node of `data/tree.json`: name, LOC, then max complexity (c), commits in 90 days (m)
 * and findings (f). An absent value is N/A. Folders have children (k).
 */
export type TreeNode = { n: string; l: number; c?: number; m?: number; f?: number; k?: TreeNode[] };
export const sourceTree = tree as TreeNode;

/** The signals the page can color by, with the catalog's stops and rollup. */
export type MapMetric = { key: 'c' | 'm' | 'f'; id: string; label: string; unit: string; domain: [number, number, number]; perFile: boolean };
export const MAP_METRICS: MapMetric[] = ([['c', 'complexity', 'CCN'], ['m', 'commit_count', 'commits'], ['f', 'finding_count', 'findings']] as const).map(([key, id, unit]) => {
  const def = catalog.metrics.find(metric => metric.id === id)!;
  return { key, id, label: id === 'complexity' ? 'Complexity' : def.label, unit, domain: def.color_domain as [number, number, number], perFile: def.color_per_file };
});

/**
 * The calm color plan, as in the app (DESIGN.md, "Metric color: calm by default"; client/src/viz/signal/cutoffs.ts).
 * Two signal colors only. Among the files in scope, ranked by the metric with LOC as the weight, red is the
 * hottest 3% of the weight and yellow the next 5%. A color also needs the value itself to be notable:
 * red from the catalog's midpoint, yellow from 30% of the way to it. Equal values share a color.
 * Every other file is calm, and a folder shows the worst color it holds.
 */
export type Level = 'na' | 'calm' | 'yellow' | 'red';
const RED_RANK = 0.97;
const YELLOW_RANK = 0.92;
const RED_FLOOR = 0.5;
const YELLOW_FLOOR = 0.3;

/** Where a value sits on the catalog's [fine, midpoint, look here] stops: 0, 0.5 and 1. */
function rampPosition(value: number, [low, mid, high]: [number, number, number]) {
  if (value <= mid) return Math.max(0, (value - low) / (mid - low)) / 2;
  return Math.min(1, 0.5 + (value - mid) / (high - mid) / 2);
}

export type Band = { level: Level; min?: number; max?: number; count: number };
export type Signal = { levelOf: (node: TreeNode | undefined) => Level; bands: Band[]; red?: number; yellow?: number };
const signals = new Map<string, Signal>();

/** Cutoffs for one metric over the files under `from` (the whole tree by default). */
export function signalFor(metric: MapMetric, from = ''): Signal {
  const id = `${metric.key}|${from}`;
  const hit = signals.get(id);
  if (hit) return hit;
  const files: TreeNode[] = [];
  const collect = (node: TreeNode) => node.k ? node.k.forEach(collect) : files.push(node);
  collect(nodeAt(from) ?? sourceTree);
  const measured = files.filter(file => file[metric.key] !== undefined).sort((a, b) => a[metric.key]! - b[metric.key]!);
  const total = measured.reduce((sum, file) => sum + file.l, 0) || 1;
  let redMin = Infinity;
  let yellowMin = Infinity;
  let sum = 0;
  for (let start = 0; start < measured.length;) {
    const value = measured[start][metric.key]!;
    let end = start;
    while (end < measured.length && measured[end][metric.key] === value) sum += measured[end++].l;
    const t = rampPosition(value, metric.domain);
    if (yellowMin === Infinity && sum / total >= YELLOW_RANK && t >= YELLOW_FLOOR) yellowMin = value;
    if (redMin === Infinity && sum / total >= RED_RANK && t >= RED_FLOOR) redMin = value;
    start = end;
  }
  const own = (node: TreeNode): Level => node[metric.key] === undefined ? 'na' : node[metric.key]! >= redMin ? 'red' : node[metric.key]! >= yellowMin ? 'yellow' : 'calm';
  const rank = { na: 0, calm: 1, yellow: 2, red: 3 };
  const held = new Map<TreeNode, Level>();
  const levelOf = (node: TreeNode | undefined): Level => {
    if (!node) return 'na';
    if (!node.k) return own(node);
    let level = held.get(node);
    if (!level) {
      level = 'na';
      for (const child of node.k) { const next = levelOf(child); if (rank[next] > rank[level]) level = next; }
      held.set(node, level);
    }
    return level;
  };
  const bands = (['red', 'yellow', 'calm', 'na'] as const).map((level): Band => {
    const members = files.filter(file => own(file) === level);
    const values = members.map(file => file[metric.key]).filter((value): value is number => value !== undefined);
    return { level, count: members.length, min: values.length ? Math.min(...values) : undefined, max: values.length ? Math.max(...values) : undefined };
  }).filter(band => band.count > 0);
  const signal = { levelOf, bands, red: redMin === Infinity ? undefined : redMin, yellow: yellowMin === Infinity ? undefined : yellowMin };
  signals.set(id, signal);
  return signal;
}

/** Find a folder or file by its repo path, such as `client/src/viz`. */
export function nodeAt(path: string): TreeNode | undefined {
  let node: TreeNode | undefined = sourceTree;
  for (const part of path.split('/').filter(Boolean)) node = node?.k?.find(child => child.n === part);
  return node;
}

export type Tile = { x: number; y: number; w: number; h: number; name: string; depth: number; folder: boolean; label: boolean; path: string; node: TreeNode; files: number };

/** A tile's level for a metric. A folder drawn as a frame shows the worst level it holds, as in the app. */
export function tileLevel(tile: Tile, metric: MapMetric, from = ''): Level {
  return signalFor(metric, from).levelOf(tile.node);
}

/** Lay the tree out in a `width` × `height` box; tiles are in percent of that box. */
export function layout(width: number, height: number, maxDepth: number, from = ''): Tile[] {
  const root = hierarchy(nodeAt(from) ?? sourceTree, node => node.k?.length ? node.k : undefined)
    .sum(node => (node.k?.length ? 0 : node.l))
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
  const laid = treemap<TreeNode>().tile(treemapSquarify.ratio(1.2)).size([width, height]).round(false)
    .paddingOuter(2).paddingInner(1)
    .paddingTop(node => (node.depth > 0 && node.depth < maxDepth && (node.x1 - node.x0) > 56 && (node.y1 - node.y0) > 44 ? 17 : 2))(root);
  const tiles: Tile[] = [];
  const fits = (node: HierarchyRectangularNode<TreeNode>) => node.depth <= maxDepth && node.x1 - node.x0 >= 3 && node.y1 - node.y0 >= 3;
  const visit = (node: HierarchyRectangularNode<TreeNode>) => {
    if (!fits(node)) return;
    const w = node.x1 - node.x0;
    const h = node.y1 - node.y0;
    // A folder whose children are all too small to draw is filled like a file.
    const open = !!node.children?.some(fits);
    if (node.depth > 0) {
      tiles.push({
        x: (node.x0 / width) * 100, y: (node.y0 / height) * 100, w: (w / width) * 100, h: (h / height) * 100,
        name: node.data.n, depth: node.depth, folder: open, node: node.data, files: node.leaves().length,
        label: w > 56 && h > (open ? 44 : 22),
        path: [from, ...node.ancestors().reverse().slice(1).map(item => item.data.n)].filter(Boolean).join('/'),
      });
    }
    node.children?.forEach(visit);
  };
  visit(laid);
  return tiles;
}

/**
 * A real treemap of Srcly's own source: area is LOC, red and yellow mark the units worth a look for the chosen metric, gray is N/A.
 * Static HTML that the browser can recolor; `onHover` reports the tile under the pointer.
 */
export function SourceTreemap(props: { width: number; height: number; depth: number; root?: string; class?: string; metric?: () => MapMetric; onHover?: (tile: Tile | undefined) => void }) {
  const tiles = layout(props.width, props.height, props.depth, props.root);
  const metric = () => props.metric?.() ?? MAP_METRICS[0];
  const pick = (event: Event) => {
    const index = (event.target as HTMLElement).closest<HTMLElement>('[data-i]')?.dataset.i;
    props.onHover?.(index === undefined ? undefined : tiles[Number(index)]);
  };
  return <div class={`source-treemap ${props.class ?? ''}`} style={{ 'aspect-ratio': `${props.width} / ${props.height}`, '--strip': String((17 / props.width) * 100) }}
    aria-hidden="true" onPointerOver={pick} onPointerDown={pick} onPointerLeave={() => props.onHover?.(undefined)}>
    <For each={tiles}>{(tile, i) => <div
      classList={{ tile: true, folder: tile.folder }}
      data-level={tileLevel(tile, metric(), props.root ?? '')} data-depth={tile.depth}
      style={{ left: `${tile.x}%`, top: `${tile.y}%`, width: `${tile.w}%`, height: `${tile.h}%` }}
      data-i={i()}
    >{tile.label ? <span>{tile.name}{tile.folder ? '/' : ''}</span> : null}</div>}</For>
  </div>;
}
