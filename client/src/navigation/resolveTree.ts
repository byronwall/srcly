import { normalizeScopeName, splitAt, treePathFromAt, isExternal, atFromTreePath } from "./location";

export interface TreeLike {
  path?: string;
  name?: string;
  start_line?: number;
  children?: TreeLike[] | null;
}

export interface TreeResolution<T> {
  node: T;
  /** The location of `node` (may differ from the requested `at`). */
  at: string;
  /**
   * How the request matched: "exact"; "scope" when a bare graph symbol matched
   * a decorated scope, or fell back to its file; "moved" when the scope starts
   * on another line than `at` says; "external" for a graph-only
   * package (shown as the root); "missing" when the path is gone and an
   * ancestor is shown instead.
   */
  match: "exact" | "scope" | "moved" | "external" | "missing";
}

/**
 * The nodes from `root` down to `target`, or down to its deepest ancestor that is still there.
 * A name can start with a sibling's (`a` and `a::before` in CSS), so a dead end tries the next one.
 */
export function chainTo<T extends TreeLike>(root: T, target: string): T[] {
  if (root.path === target) return [root];
  let best: T[] = [];
  for (const child of (root.children ?? []) as T[]) {
    const p = child.path;
    if (!p || !(p === target || target.startsWith(`${p}/`) || target.startsWith(`${p}::`))) continue;
    const chain = chainTo(child, target);
    if (chain[chain.length - 1].path === target) return [root, ...chain];
    if (chain.length > best.length) best = chain;
  }
  return [root, ...best];
}

/**
 * Where `target` went when edits moved the line in its path (`useEffect(ƒ)@295`): the same-named
 * scope nearest that line, step by step. Null when no scope has the name.
 */
function moved<T extends TreeLike>(root: T, target: string): T | null {
  const chain = chainTo(root, target);
  const node = chain[chain.length - 1];
  if (node.path === target) return node;
  const m = /^::(.+?)@(\d+)(?:\.\d+)?(::.*)?$/.exec(target.slice(node.path?.length ?? 0));
  if (!m) return null;
  const off = (c: TreeLike) => Math.abs((c.start_line ?? 0) - Number(m[2]));
  const near = ((node.children ?? []) as T[]).filter((c) => c.name === m[1]).sort((a, b) => off(a) - off(b))[0];
  return near ? moved(near, `${near.path}${m[3] ?? ""}`) : null;
}

/**
 * The scan-tree node for `at`, walking down by path prefix (no full-tree
 * search). A graph symbol ("a.py#Foo") matches the file's scope whose bare
 * name is "Foo"; anything else that's gone resolves to its nearest ancestor.
 */
export function resolveTreeAt<T extends TreeLike>(
  tree: T,
  rootPath: string,
  at: string
): TreeResolution<T> {
  if (!at) return { node: tree, at: "", match: "exact" };
  if (isExternal(at)) return { node: tree, at: "", match: "external" };

  const target = treePathFromAt(at, rootPath);
  const node = chainTo(tree, target).at(-1)!;
  const resolvedAt = (n: T) => atFromTreePath(n.path ?? "", rootPath) ?? "";
  if (node.path === target) return { node, at, match: "exact" };
  const now = moved(tree, target);
  if (now) return { node: now, at: resolvedAt(now), match: "moved" };

  const { file, scopes } = splitAt(at);
  if (scopes.length && node.path === treePathFromAt(file, rootPath)) {
    const want = normalizeScopeName(scopes[0]);
    const scope = (node.children ?? []).find(
      (c) => c.name !== undefined && normalizeScopeName(c.name) === want
    ) as T | undefined;
    const hit = scope ?? node;
    return { node: hit, at: resolvedAt(hit), match: "scope" };
  }
  return { node, at: resolvedAt(node), match: "missing" };
}
