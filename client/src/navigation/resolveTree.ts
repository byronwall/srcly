import { normalizeScopeName, SCOPE_LINE, splitAt, treePathFromAt, isExternal, atFromTreePath } from "./location";

export interface TreeLike {
  path?: string;
  name?: string;
  children?: TreeLike[] | null;
}

export interface TreeResolution<T> {
  node: T;
  /** The location of `node` (may differ from the requested `at`). */
  at: string;
  /**
   * How the request matched: "exact"; "scope" when a bare graph symbol matched
   * a decorated scope; "file" when a bare name matched no scope and its file is
   * shown (a graph symbol such as a constant, or a scope that is gone);
   * "external" for a graph-only package (shown as the root); "missing" when the
   * path is gone and an ancestor is shown instead.
   */
  match: "exact" | "scope" | "file" | "external" | "missing";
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

  const { file, scopes } = splitAt(at);
  // A line in the name (`useEffect(ƒ)@295`) told same-named siblings apart. When no scope starts there now,
  // nothing says which one was meant, or that it still exists: it is missing, never the nearest one.
  // Only one bare name can be a graph symbol. A chain is a scan path, and so is a CSS `.pill::before@8`, which splits like one.
  if (scopes.length === 1 && !SCOPE_LINE.test(scopes[0]) && node.path === treePathFromAt(file, rootPath)) {
    const want = normalizeScopeName(scopes[0]);
    const hits = ((node.children ?? []) as T[]).filter(
      (c) => c.name !== undefined && normalizeScopeName(c.name) === want
    );
    const scope = hits[0];
    // Two scopes with one raw name (two `it(ƒ)`, a Python redefinition): the old link names neither.
    if (scope && hits.filter((c) => c.name === scope.name).length > 1) return { node, at: resolvedAt(node), match: "missing" };
    return scope ? { node: scope, at: resolvedAt(scope), match: "scope" } : { node, at: resolvedAt(node), match: "file" };
  }
  return { node, at: resolvedAt(node), match: "missing" };
}
