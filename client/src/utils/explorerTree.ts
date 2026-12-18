export type ExplorerTreeNode = {
  name: string;
  path: string;
  type: string;
  children?: ExplorerTreeNode[];
};

export type ExplorerTreeRow<T extends ExplorerTreeNode = ExplorerTreeNode> = {
  node: T;
  depth: number;
  hasChildren: boolean;
  /** The row's parent node, or undefined for a top-level row. */
  parent?: T;
};

/** Explorer row height in px; virtualization and keyboard scrolling share it. */
export const EXPLORER_ROW_HEIGHT = 24;

export function sortExplorerChildren<T extends ExplorerTreeNode>(
  children: readonly T[],
  getValue: (node: T) => string | number | null,
  direction: "asc" | "desc"
): T[] {
  const multiplier = direction === "asc" ? 1 : -1;
  return [...children].sort((a, b) => {
    const aIsFolder = a.type === "folder";
    const bIsFolder = b.type === "folder";
    if (aIsFolder !== bIsFolder) return aIsFolder ? -1 : 1;

    const valA = getValue(a);
    const valB = getValue(b);
    // N/A rows go last whichever way the column sorts.
    if ((valA === null) !== (valB === null)) return valA === null ? 1 : -1;
    if (valA !== null && valB !== null && valA < valB) return -1 * multiplier;
    if (valA !== null && valB !== null && valA > valB) return 1 * multiplier;

    const nameA = a.name.toLowerCase();
    const nameB = b.name.toLowerCase();
    return nameA < nameB ? -1 : nameA > nameB ? 1 : 0;
  });
}

/** Siblings in a code scope that share a name this many times or more fold into one summary row. */
export const REPEAT_GROUP_MIN = 3;

/** The path of the summary row for `name` repeated under `parentPath`. Never a scan path. */
export function repeatGroupPath(parentPath: string, name: string): string {
  return `${parentPath}::*${name}`;
}

/**
 * Fold repeated names (`object`, `map(ƒ)`, `(anonymous)`) under a code scope
 * into one summary row each, in place of their first member, so the named
 * scopes stay in view. The row's children are the original nodes, unchanged.
 * Its metrics sum `loc` and take the max of every other number.
 */
function groupRepeats<T extends ExplorerTreeNode>(parent: T, children: T[]): T[] {
  if (parent.type === "folder") return children;
  const counts = new Map<string, number>();
  for (const child of children) counts.set(child.name, (counts.get(child.name) ?? 0) + 1);
  if (![...counts.values()].some((n) => n >= REPEAT_GROUP_MIN)) return children;
  const out: T[] = [];
  const groups = new Map<string, T[]>();
  for (const child of children) {
    if ((counts.get(child.name) ?? 0) < REPEAT_GROUP_MIN) {
      out.push(child);
      continue;
    }
    let members = groups.get(child.name);
    if (!members) {
      members = [];
      groups.set(child.name, members);
      const metrics: Record<string, number> = {};
      const group = { name: child.name, path: repeatGroupPath(parent.path, child.name), type: "group", children: members, metrics } as unknown as T;
      out.push(group);
    }
    members.push(child);
  }
  for (const group of out) {
    if (group.type !== "group") continue;
    const metrics = (group as unknown as { metrics: Record<string, number> }).metrics;
    for (const member of group.children ?? []) {
      const m = (member as unknown as { metrics?: Record<string, unknown> }).metrics ?? {};
      for (const [key, value] of Object.entries(m)) {
        if (typeof value !== "number" || !Number.isFinite(value)) continue;
        metrics[key] = key === "loc" ? (metrics[key] ?? 0) + value : Math.max(metrics[key] ?? value, value);
      }
    }
  }
  return out;
}

export function flattenExplorerTree<T extends ExplorerTreeNode>(
  root: T | null | undefined,
  options: {
    isExpanded: (node: T) => boolean;
    getValue: (node: T) => string | number | null;
    direction: "asc" | "desc";
    /** False lists the root's children as the top level (when it has any). */
    includeRoot?: boolean;
    /** Fold repeated sibling names under a code scope into summary rows (type "group"). */
    groupRepeats?: boolean;
  }
): ExplorerTreeRow<T>[] {
  if (!root) return [];
  const rows: ExplorerTreeRow<T>[] = [];
  const stack: Array<{ node: T; depth: number; parent?: T }> = [];
  const pushChildren = (node: T, depth: number) => {
    let sorted = sortExplorerChildren((node.children ?? []) as T[], options.getValue, options.direction);
    if (options.groupRepeats && node.type !== "group") sorted = groupRepeats(node, sorted);
    for (let i = sorted.length - 1; i >= 0; i--) {
      stack.push({ node: sorted[i], depth, parent: node });
    }
  };

  if (options.includeRoot === false && root.children?.length) pushChildren(root, 0);
  else stack.push({ node: root, depth: 0 });

  while (stack.length) {
    const { node, depth, parent } = stack.pop()!;
    const hasChildren = Boolean(node.children?.length);
    rows.push({ node, depth, hasChildren, parent });
    if (hasChildren && options.isExpanded(node)) pushChildren(node, depth + 1);
  }

  return rows;
}

export function getVirtualTreeRange(
  scrollTop: number,
  viewportHeight: number,
  itemCount: number,
  rowHeight = EXPLORER_ROW_HEIGHT,
  overscan = 8
) {
  const maxScrollTop = Math.max(0, itemCount * rowHeight - viewportHeight);
  const visibleScrollTop = Math.min(Math.max(0, scrollTop), maxScrollTop);
  const start = Math.min(itemCount, Math.max(0, Math.floor(visibleScrollTop / rowHeight) - overscan));
  const end = Math.min(
    itemCount,
    Math.ceil((visibleScrollTop + viewportHeight) / rowHeight) + overscan
  );
  return {
    start,
    end,
    top: start * rowHeight,
    bottom: Math.max(0, (itemCount - end) * rowHeight),
  };
}

/**
 * Paths to expand so the tree opens filled but not overflowing: starting
 * from the root, open the largest folders (by LOC) in order while the
 * visible rows stay within `budget`. Only folders open; files keep their scopes closed.
 */
export function autoExpandPaths<T extends ExplorerTreeNode & { metrics?: { loc?: number } }>(
  root: T,
  budget: number
): Set<string> {
  const expanded = new Set<string>([root.path]);
  let rows = root.children?.length ?? 0;
  const loc = (node: T) => node.metrics?.loc ?? 0;
  const isFolder = (node: T) => node.type === "folder" && Boolean(node.children?.length);
  const queue = ((root.children ?? []) as T[]).filter(isFolder);

  while (queue.length) {
    queue.sort((a, b) => loc(b) - loc(a));
    const folder = queue.shift()!;
    const children = (folder.children ?? []) as T[];
    // Stop at the first folder that doesn't fit; opening smaller ones
    // instead would expand arbitrary corners of the tree.
    if (rows + children.length > budget) break;
    expanded.add(folder.path);
    rows += children.length;
    queue.push(...children.filter(isFolder));
  }
  return expanded;
}
