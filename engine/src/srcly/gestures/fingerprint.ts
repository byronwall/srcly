import { createHash } from "node:crypto";
import path from "node:path";
import type * as TypeScript from "typescript";
import type { Code, Node } from "./code";
import type { Event, eventRules } from "./rules";

const MAX_REACH = 2000;
export const digest = (words: unknown[]) => createHash("sha256").update(words.join(" ")).digest("hex").slice(0, 12);

/**
 * Hashes what a handler runs for one event. A changed branch, call, constant or
 * helper changes the hash; a rename, a comment, a type or a line move does not.
 * It covers the handler's own code, so a call nobody recognised still counts.
 * A prop's plain value (`props.limit`), a list computed by a call, and an effect
 * that runs on a state the gesture writes are followed no further than their names.
 */
export function fingerprinter(code: Code, rules: ReturnType<typeof eventRules>, root: string) {
  const { ts, strip, isFn, isOwn, functionsOf, declarationsOf, assigned, cells, nameOf, isComponentName, isStore, isJsx, attribute, attributeValue } = code;
  const K = ts.SyntaxKind;
  const rel = (node: Node) => path.relative(root, node.getSourceFile().fileName).split(path.sep).join("/");

  const isLocal = (d: Node) => ts.isParameter(d) || ts.isVariableDeclaration(d) || ts.isFunctionDeclaration(d) || ts.isFunctionExpression(d) || ts.isBindingElement(d) || ts.isClassDeclaration(d) || ts.isEnumDeclaration(d);
  /** The objects that `ref.current = { ... }` puts in a variable. A function put there is followed when it is called. */
  const put = (d: Node) => (assigned.get(d) ?? []).filter((v) => ts.isObjectLiteralExpression(strip(v)) || ts.isArrayLiteralExpression(strip(v)));
  /** A declaration with code of its own to read. */
  const hasBody = (d: Node) => isFn(d) || ts.isArrayLiteralExpression(d) || ts.isObjectLiteralExpression(d) || ((ts.isBindingElement(d) || ts.isPropertyDeclaration(d)) && !!d.initializer) || ts.isClassDeclaration(d) || ts.isEnumDeclaration(d) || (ts.isVariableDeclaration(d) && (!!d.initializer || put(d).length > 0));
  const isComponent = (d: Node) => (isFn(d) || ts.isVariableDeclaration(d)) && isComponentName(nameOf(d) ?? "") && /\.[jt]sx$/.test(d.getSourceFile().fileName) && !!(ts.isVariableDeclaration(d) ? functionsOf(d.name)[0] : d);

  /** The literals a list is made of: `TABS`, `TABS.filter(...)`, `Object.entries(TABS)`. */
  const literals = (list: Node, hops = 0): Node[] => {
    const n = strip(list);
    if (ts.isArrayLiteralExpression(n) || ts.isObjectLiteralExpression(n)) return [n];
    if (hops > 5) return [];
    if (ts.isConditionalExpression(n)) return [n.whenTrue, n.whenFalse].flatMap((e) => literals(e, hops + 1));
    if (ts.isCallExpression(n)) return [...(ts.isPropertyAccessExpression(n.expression) ? [n.expression.expression] : []), ...n.arguments.slice(0, 1)].flatMap((e) => literals(e, hops + 1));
    const d = ts.isIdentifier(n) || ts.isPropertyAccessExpression(n) ? declarationsOf(ts.isIdentifier(n) ? n : n.name).find(isOwn) : undefined;
    return d && (ts.isVariableDeclaration(d) || ts.isPropertyAssignment(d)) && d.initializer ? literals(d.initializer, hops + 1) : [];
  };
  /** Where the item of `TABS.map((tab) => ...)` or `<For each={TABS}>{(tab) => ...}</For>` comes from. */
  const itemsOf = (declaration: Node): Node[] => {
    let d = declaration;
    while (ts.isBindingElement(d)) d = d.parent.parent;
    if (!ts.isParameter(d) || d.parent.parameters[0] !== d) return [];
    const call = d.parent.parent;
    if (ts.isCallExpression(call) && ts.isPropertyAccessExpression(call.expression)) return literals(call.expression.expression);
    const each = ts.isJsxExpression(call) && isJsx(call.parent) ? attributeValue(attribute(call.parent, "each")) : undefined;
    return each ? literals(each) : [];
  };
  /** What a state's setter runs of the app's own: the hook that made it with what it was given, or the reducer. */
  const setterCode = (setter: Node): Node[] => {
    const d = ts.isBindingElement(setter) ? setter.parent.parent : undefined;
    const made = d && ts.isVariableDeclaration(d) && d.initializer ? strip(d.initializer) : undefined;
    if (!made || !ts.isCallExpression(made)) return [];
    if (functionsOf(made.expression).some(isOwn)) return [d!];
    return made.arguments.flatMap((a) => functionsOf(a).filter((fn) => fn.parameters.length)).filter(isOwn);
  };

  /** One piece of code as a hash, with the declarations it names in order. `settled`: the event decided something in it. */
  type Piece = { hash: string; names: { node: Node; follow: boolean }[]; settled: boolean };
  const read = (roots: Node[], event: Event, whole: boolean): Piece => {
    const out: unknown[] = [];
    const ids = new Map<Node, number>();
    const names: Piece["names"] = [];
    /** The objects whose called member is followed instead of all of them. */
    const holders = new Set<Node>();
    let settled = false;
    const idOf = (declaration: Node, follow = true) => {
      // `const press = () => ...` is its function.
      const value = ts.isVariableDeclaration(declaration) && declaration.initializer ? strip(declaration.initializer) : declaration;
      const node = isFn(value) ? value : declaration;
      let id = ids.get(node);
      if (id === undefined) {
        ids.set(node, (id = ids.size));
        names.push({ node, follow });
      } else if (follow) names[id]!.follow = true;
      return `#${id}`;
    };
    const settle = (node: Node) => {
      const value = rules.settle(node, event);
      if (value !== undefined) settled = true;
      return value;
    };
    /** Writes a node's words; true when it surely leaves the function. */
    const go = (node: Node | undefined): boolean => {
      if (!node || ts.isTypeNode(node) || ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)) return false;
      const n = strip(node);
      if (ts.isBlock(n)) return n.statements.some(go);
      if (ts.isIfStatement(n)) {
        const value = settle(n.expression);
        if (value !== undefined) return go(value ? n.thenStatement : n.elseStatement);
        out.push("if");
        go(n.expression);
        out.push("then");
        const yes = go(n.thenStatement);
        out.push("else");
        const no = go(n.elseStatement);
        out.push("end");
        return yes && no;
      }
      if (ts.isConditionalExpression(n)) {
        const value = settle(n.condition);
        if (value !== undefined) return go(value ? n.whenTrue : n.whenFalse), false;
      }
      if (ts.isBinaryExpression(n) && (n.operatorToken.kind === K.AmpersandAmpersandToken || n.operatorToken.kind === K.BarBarToken)) {
        const value = settle(n);
        if (value !== undefined) return out.push(value), false;
        // `e.metaKey && open()`: the left side is settled and the right side is what runs.
        if (settle(n.left) !== undefined) return go(n.right), false;
      }
      if (ts.isSwitchStatement(n) && event.key !== undefined && rules.isKey(n.expression)) return clauses(n, event.key);
      if (ts.isIdentifier(n)) return word(n), false;
      if (ts.isCallExpression(n) && isStore(n.expression)) holders.add(n.expression);
      // `store.hide(id)` with a known `hide`: the store's other members are not run.
      if (ts.isPropertyAccessExpression(n) && functionsOf(n).some(isOwn)) {
        let holder: Node = n.expression;
        while (ts.isPropertyAccessExpression(holder) || (ts.isCallExpression(holder) && ts.isPropertyAccessExpression(holder.expression))) holder = ts.isCallExpression(holder) ? (holder.expression as TypeScript.PropertyAccessExpression).expression : holder.expression;
        if (ts.isIdentifier(holder)) holders.add(holder);
      }
      out.push(n.kind);
      if (ts.isPrefixUnaryExpression(n) || ts.isPostfixUnaryExpression(n)) out.push(n.operator);
      const text = (n as { text?: unknown }).text;
      if (typeof text === "string") out.push(JSON.stringify(text));
      if (isFn(n)) {
        n.parameters.forEach(go);
        go(n.body);
        return out.push("end"), false;
      }
      ts.forEachChild(n, (child) => void go(child));
      out.push(";");
      return ts.isReturnStatement(n) || ts.isThrowStatement(n);
    };
    const clauses = (n: TypeScript.SwitchStatement, key: string) => {
      settled = true;
      const all = n.caseBlock.clauses;
      let from = all.findIndex((c) => ts.isCaseClause(c) && ts.isStringLiteralLike(c.expression) && rules.sameKey(c.expression.text, key));
      if (from < 0) from = all.findIndex(ts.isDefaultClause);
      if (from < 0) return false;
      for (const clause of all.slice(from)) {
        for (const s of clause.statements.flatMap((s) => (ts.isBlock(s) ? [...s.statements] : [s]))) {
          if (ts.isBreakStatement(s)) return false;
          if (go(s)) return true;
        }
      }
      return false;
    };
    const word = (n: TypeScript.Identifier) => {
      const parent = n.parent;
      if (ts.isShorthandPropertyAssignment(parent)) out.push(n.text);
      const declarations = declarationsOf(n);
      const cell = declarations.map((d) => cells.get(d)).find(Boolean);
      if (cell) {
        const isRead = declarations.some((d) => ts.isBindingElement(d) && d.parent.elements[0] === d);
        out.push("state", cell.name, isRead ? "read" : "write");
        if (!isRead) for (const fn of declarations.flatMap(setterCode)) out.push(idOf(fn));
        return;
      }
      const d = declarations.find(isOwn);
      const isMember = (ts.isPropertyAccessExpression(parent) && parent.name === n) || (ts.isPropertyAssignment(parent) && parent.name === n) || (ts.isBindingElement(parent) && parent.propertyName === n) || ts.isJsxAttribute(parent) || ts.isEnumMember(parent) || ts.isMethodDeclaration(parent) || ts.isPropertyDeclaration(parent);
      if (d && isLocal(d) && !isMember) {
        out.push(idOf(d, !holders.has(n)));
        // A destructured name is a member under a local name: the member counts.
        if (ts.isBindingElement(d) && ts.isObjectBindingPattern(d.parent)) out.push((d.propertyName ?? d.name).getText());
        for (const list of itemsOf(d)) out.push(idOf(list));
      } else {
        out.push(n.text);
        // `api.LIMIT` of a namespace, `box.grow()` and `Box.open` of a class: the member has code of its own.
        if (d && ts.isPropertyAccessExpression(parent) && (isLocal(d) || isFn(d) || ts.isPropertyDeclaration(d)) && hasBody(d)) out.push(idOf(d));
      }
      const access = ts.isPropertyAccessExpression(parent) && parent.name === n ? parent : n;
      const holder = access.parent;
      const runs = roots.includes(access) || (ts.isCallExpression(holder) && (holder.expression === access || holder.arguments.includes(access)));
      if (runs) for (const fn of functionsOf(access)) if (isOwn(fn) && fn !== d && !(holders.has(n) && isStore(n))) out.push(idOf(fn));
    };

    for (const node of roots) {
      go(node);
      // `useCallback(...)`, `cond ? a : b`: what the whole expression can be, beside its words.
      if (whole) for (const fn of functionsOf(node)) if (isOwn(fn) && fn !== strip(node)) out.push(idOf(fn));
      out.push("/");
    }
    return { hash: digest(out), names, settled };
  };

  const parts = (d: Node): Node[] => {
    if (isFn(d)) return [...d.parameters, d.body];
    if (ts.isVariableDeclaration(d)) return [...(d.initializer ? [d.initializer] : []), ...put(d)];
    const out: Node[] = [];
    ts.forEachChild(d, (child) => void out.push(child));
    return out;
  };
  /** A declaration no event decides anything in reads the same for every gesture. */
  const same = new Map<Node, Piece>();
  const readDeclaration = (d: Node, event: Event) => {
    const known = same.get(d);
    if (known) return known;
    const piece = read(parts(d), event, false);
    if (!piece.settled && event.key !== undefined) same.set(d, piece);
    return piece;
  };

  const print = (roots: Node[], event: Event) => {
    const ids = new Map<Node, number>();
    const queue: Node[] = [];
    const queued = new Set<Node>();
    const out: unknown[] = [];
    const take = ({ hash, names }: Piece) => {
      out.push(hash);
      for (const { node, follow } of names) {
        let id = ids.get(node);
        if (id === undefined) ids.set(node, (id = ids.size));
        if (follow && !queued.has(node) && hasBody(node)) {
          queued.add(node);
          queue.push(node);
        }
        out.push(id);
      }
    };
    take(read(roots, event, true));
    const reached: Node[] = [];
    for (let i = 0; i < queue.length && i < MAX_REACH; i += 1) {
      const d = queue[i]!;
      out.push(`@${ids.get(d)}`);
      if (isComponent(d)) out.push(nameOf(d));
      else {
        reached.push(d);
        take(readDeclaration(d, event));
      }
    }
    return { fingerprint: digest(out), reached };
  };

  /** Every reached declaration by id, for a caller that says which one changed. */
  const functions: { id: string; line: number; hash: string }[] = [];
  const indexOf = new Map<Node, number>();
  const taken = new Map<string, number>();
  const register = (d: Node): number => {
    const known = indexOf.get(d);
    if (known !== undefined) return known;
    const names: string[] = [];
    for (let at: Node | undefined = d; at && !ts.isSourceFile(at); at = at.parent) {
      if (at !== d && !isFn(at) && !ts.isClassDeclaration(at)) continue;
      const name = nameOf(at);
      if (name && names[0] !== name) names.unshift(name);
    }
    const base = `${rel(d)}::${names.join(".") || "(inline)"}`;
    const nth = (taken.get(base) ?? 0) + 1;
    taken.set(base, nth);
    const source = d.getSourceFile();
    const index = functions.push({ id: nth > 1 ? `${base}~${nth}` : base, line: source.getLineAndCharacterOfPosition(d.getStart(source)).line + 1, hash: read(parts(d), {}, false).hash }) - 1;
    indexOf.set(d, index);
    return index;
  };

  return { functions, rel, print, register };
}
