// Joins treemap metrics onto dependency-graph boxes.
//
// The treemap tree already holds LOC and every metric, keyed by the same
// absolute path the graph carries as `absPath`. Indexing it once per scan
// lets the graph show LOC and the treemap's color without any server change.

import type { GraphIndex } from "./hierarchy";
import type { ViewNode } from "./viewModel";
import { nodeSignal, type Cutoffs, type Signal } from "../signal/cutoffs";

/** The parts of a treemap node this join reads. */
export interface MetricsNode {
  name: string;
  path: string;
  type: string;
  children?: MetricsNode[];
  metrics?: Record<string, any>;
}

export type MetricsIndex = Map<string, MetricsNode>;

/** absPath → folder/file node, built once per scan (scopes stay under their file). */
export function buildMetricsIndex(root: MetricsNode | null | undefined): MetricsIndex {
  const index: MetricsIndex = new Map();
  const stack = root ? [root] : [];
  while (stack.length) {
    const n = stack.pop()!;
    if (n.type !== "folder" && n.type !== "file") continue;
    index.set(n.path, n);
    if (n.type === "folder") for (const c of n.children ?? []) stack.push(c);
  }
  return index;
}

/** Metrics for a folder or file by absolute path; undefined when the treemap has no match. */
export function nodeMetrics(index: MetricsIndex | undefined, absPath: string | undefined): Record<string, any> | undefined {
  if (!index || !absPath) return undefined;
  return index.get(absPath)?.metrics;
}

/**
 * Metrics for a symbol: the file's top-level scope with that name. Scope
 * names may carry a kind, e.g. `ViewNode (interface)` or `(class) ScanJob`.
 */
export function symbolMetrics(
  index: MetricsIndex | undefined,
  fileAbsPath: string | undefined,
  name: string,
): Record<string, any> | undefined {
  return symbolScope(index, fileAbsPath, name)?.metrics;
}

/** The scan scope a symbol box stands for: its file's top-level scope of that name. */
function symbolScope(index: MetricsIndex | undefined, fileAbsPath: string | undefined, name: string): MetricsNode | undefined {
  if (!index || !fileAbsPath) return undefined;
  const scopes = index.get(fileAbsPath)?.children ?? [];
  return (
    scopes.find((s) => s.name === name) ??
    scopes.find((s) => s.name.startsWith(`${name} (`) || /^\([^)]*\) /.test(s.name) && s.name.replace(/^\([^)]*\) /, "") === name)
  );
}

/** Metrics per box id for the boxes that have a treemap match. */
export function viewMetrics(graph: GraphIndex, nodes: ViewNode[], index: MetricsIndex | undefined): Map<string, Record<string, any>> {
  const out = new Map<string, Record<string, any>>();
  if (!index) return out;
  for (const n of nodes) {
    const g = graph.byId.get(n.graphId);
    if (!g) continue;
    const m =
      g.kind === "symbol"
        ? symbolMetrics(index, g.parent ? graph.byId.get(g.parent)?.absPath : undefined, g.name)
        : nodeMetrics(index, g.absPath);
    if (m) out.set(n.id, m);
  }
  return out;
}

/** One child of a folder box: what the contents strip and the folder card show. */
export interface ContentItem {
  name: string;
  kind: "folder" | "file";
  loc: number;
  metrics: Record<string, any>;
  /** The treemap node, so the strip can ask the scope's cutoffs about it. */
  node: MetricsNode;
}

/**
 * Each box's mention under the scope's cutoffs, as the sidebar and treemap
 * give it: a file by its value, a folder when it holds a flagged file, a
 * symbol by its own scope's value. Boxes with no treemap match are absent.
 */
export function viewSignals(graph: GraphIndex, nodes: ViewNode[], index: MetricsIndex | undefined, cutoffs: Cutoffs): Map<string, Signal> {
  const out = new Map<string, Signal>();
  if (!index) return out;
  for (const n of nodes) {
    const g = graph.byId.get(n.graphId);
    if (!g) continue;
    if (g.kind === "symbol") {
      const scope = symbolScope(index, g.parent ? graph.byId.get(g.parent)?.absPath : undefined, g.name);
      if (scope) out.set(n.id, nodeSignal(cutoffs, scope));
      continue;
    }
    const node = g.absPath ? index.get(g.absPath) : undefined;
    if (node) out.set(n.id, nodeSignal(cutoffs, node));
  }
  return out;
}

/**
 * Folder boxes only: their direct children (subfolders and files), largest
 * first by LOC, from the treemap tree. Folders without a treemap match are absent.
 */
export function viewContents(graph: GraphIndex, nodes: ViewNode[], index: MetricsIndex | undefined): Map<string, ContentItem[]> {
  const out = new Map<string, ContentItem[]>();
  if (!index) return out;
  for (const n of nodes) {
    if (n.kind !== "folder") continue;
    const kids = index.get(graph.byId.get(n.graphId)?.absPath ?? "")?.children ?? [];
    const items = kids
      .filter((c) => c.type === "folder" || c.type === "file")
      .map((c): ContentItem => ({ name: c.name, kind: c.type as ContentItem["kind"], loc: Number(c.metrics?.loc) || 0, metrics: c.metrics ?? {}, node: c }))
      .filter((c) => c.loc > 0)
      .sort((a, b) => b.loc - a.loc || a.name.localeCompare(b.name));
    if (items.length) out.set(n.id, items);
  }
  return out;
}

export interface StripSegment {
  x: number;
  w: number;
  /** One child, or the children too small to draw on their own (`rest`). */
  item?: ContentItem;
  rest?: ContentItem[];
}

/**
 * A folder's contents strip: one segment per child, widths by LOC across
 * `width`. Children narrower than `minW` fold into one trailing segment.
 */
export function stripSegments(items: ContentItem[], width: number, minW = 3): StripSegment[] {
  const total = items.reduce((a, c) => a + c.loc, 0);
  if (total <= 0 || width <= 0) return [];
  const out: StripSegment[] = [];
  const rest: ContentItem[] = [];
  let x = 0;
  for (const item of items) {
    const w = (width * item.loc) / total;
    if (w < minW) rest.push(item);
    else {
      out.push({ x, w, item });
      x += w;
    }
  }
  if (rest.length) out.push({ x, w: width - x, rest });
  return out;
}

/** `840 LOC`, `4.1k LOC`, `12k LOC`. */
export function formatLoc(loc: number): string {
  if (loc < 1000) return `${Math.round(loc)} LOC`;
  const k = loc / 1000;
  return `${k < 10 ? k.toFixed(1).replace(/\.0$/, "") : Math.round(k)}k LOC`;
}
