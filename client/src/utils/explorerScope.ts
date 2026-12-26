import { witnessOf } from "./explorerColumns";
import type { MetricDef } from "./metricsStore";

export type ScopeNode = {
  name: string;
  path: string;
  type: string;
  kind?: string | null;
  children?: ScopeNode[];
  metrics?: Record<string, unknown>;
};

/** Nodes from `root` down to the node at `path`, inclusive; empty when not found. */
export function ancestorChain<T extends ScopeNode>(root: T, path: string): T[] {
  if (root.path === path) return [root];
  for (const child of (root.children ?? []) as T[]) {
    const chain = ancestorChain(child, path);
    if (chain.length) return [root, ...chain];
  }
  return [];
}

export type ScopeSummary<T> = {
  files: number;
  folders: number;
  /** Executable functions (not classes, types, JSX containers or bodies). */
  functions: number;
  loc: number;
  /** The file that most needs attention under the color metric; N/A files never are. */
  worst?: { node: T; value: number };
};

/** The value, or null when N/A. */
const num = (node: ScopeNode, key: string) => {
  const value = node.metrics?.[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
};

/** Counts under `root`, plus its worst (highest) file by `metric`. */
export function summarizeScope<T extends ScopeNode>(root: T, metric: MetricDef): ScopeSummary<T> {
  const summary: ScopeSummary<T> = { files: 0, folders: 0, functions: 0, loc: num(root, "loc") ?? 0 };
  // Inside a file there is no file to name: the function that most needs attention.
  const inFile = root.type !== undefined && root.type !== "folder";
  const rank = (node: T) => {
    const value = num(node, metric.id);
    if (value !== null && value > (summary.worst?.value ?? 0)) summary.worst = { node, value };
  };
  const stack: T[] = [...((root.children ?? []) as T[])];
  if (!root.children?.length) stack.push(root);
  while (stack.length) {
    const node = stack.pop()!;
    if (node.type === "folder") summary.folders++;
    else if (node.type === "file") {
      summary.files++;
      rank(node);
    } else if (node.type === "function") {
      if (node.kind === "function") summary.functions++;
      if (inFile && node !== root) rank(node);
    }
    stack.push(...((node.children ?? []) as T[]));
  }
  return summary;
}

/**
 * What the scope bar's Top row names, from the same node as its value. The scope itself keeps its
 * unfiltered max under a sidebar filter, so its witness can be in a hidden file.
 */
export function topWitness(summary: ScopeSummary<ScopeNode>, metricId: string) {
  return summary.worst ? witnessOf(summary.worst.node, metricId) : null;
}

/** A node's label: the scan root shows its folder's name instead of "root". */
export function scopeDisplayName(node: { name: string; path: string }, scanRootPath?: string): string {
  if (node.path !== scanRootPath) return node.name;
  return node.path.split(/[\\/]/).filter(Boolean).pop() ?? node.name;
}

/**
 * The server names the scan root "root". Give it its folder's name once, as
 * the tree arrives, so tiles, tooltips ("in …") and labels match the
 * breadcrumb. Older cached scans get the same fix.
 */
export function nameScanRoot<T extends { name: string; path: string } | null | undefined>(tree: T): T {
  if (tree && tree.name === "root") tree.name = scopeDisplayName(tree, tree.path);
  return tree;
}
