import type * as TypeScript from "typescript";
import type { StateCluster, StateFunction, StateStatus, StateToken } from "./contracts/state-signals";

type Ts = typeof TypeScript;
type Node = TypeScript.Node;
type Fn = TypeScript.SignatureDeclaration;

/**
 * Rules A, B and C (contracts/state-signals.ts) over one file's syntax. A
 * port of TASK-0102's `statemap.cjs` probe: the same rules and thresholds,
 * so the engine and the probe give the same answer on the same file.
 */
export type FileStateSignals = { clusters: StateCluster[]; tokens: StateToken[]; statuses: StateStatus[] };

/** Folders and files the rules skip: generated output, fixtures, docs and tests. */
const SKIP_DIR = /(^|\/)(node_modules|dist|dist-[a-z]+|build|coverage|\.git|\.claude|tmp|docs|reference|examples|e2e)(\/|$)/;
const SKIP_FILE = /\.d\.ts$|\.(test|spec|stories|probe)\.|\/tests?\//;

/** Whether the rules read a file, by its path relative to the root. */
export function stateSignalsRead(rel: string): boolean {
  return /\.(ts|tsx)$/.test(rel) && !SKIP_FILE.test(rel) && !SKIP_DIR.test(rel.split("/").slice(0, -1).join("/"));
}

/** Methods that change their receiver. */
const MUT = new Set(["set", "delete", "clear", "add", "push", "pop", "shift", "unshift", "splice"]);
/** Calls that make one cell, destructured as `[value, setValue]`. */
const CELL = /^(useState|createSignal|createStore|useReducer)$/;
/** Writers that load or reset every slot at once: not a transition. */
const RESET = /^(reset|init|clear|load|hydrate|dispose)/i;

export function fileStateSignals(ts: Ts, sf: TypeScript.SourceFile, rel: string): FileStateSignals {
  const isFn = (n: Node): n is Fn =>
    ts.isFunctionDeclaration(n) || ts.isMethodDeclaration(n) || ts.isArrowFunction(n) || ts.isFunctionExpression(n) || ts.isGetAccessor(n) || ts.isSetAccessor(n) || ts.isConstructorDeclaration(n);
  const line = (n: Node) => sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1;

  const fnName = (n: Fn): string | null => {
    if (n.name && ts.isIdentifier(n.name)) return n.name.text;
    if (ts.isConstructorDeclaration(n)) return "constructor";
    const p = n.parent;
    if (ts.isVariableDeclaration(p) && ts.isIdentifier(p.name)) return p.name.text;
    if (ts.isPropertyAssignment(p) && (ts.isIdentifier(p.name) || ts.isStringLiteral(p.name))) return p.name.text;
    if (ts.isPropertyDeclaration(p) && ts.isIdentifier(p.name)) return p.name.text;
    if (ts.isJsxExpression(p) && ts.isJsxAttribute(p.parent)) return `<${p.parent.name.getText(sf)}>`;
    return null; // a callback: its writes belong to the named function around it
  };

  // Declarations per scope (a function or the file); block scopes fold in.
  const decls = new Map<Node, Set<string>>();
  const setters = new Map<string, string>(); // setter name -> cell name
  const scopeOf = (n: Node): Node => {
    let p = n.parent;
    while (p && !isFn(p) && !ts.isSourceFile(p)) p = p.parent;
    return p;
  };
  const declare = (scope: Node, name: string) => {
    let names = decls.get(scope);
    if (!names) decls.set(scope, (names = new Set()));
    names.add(name);
  };
  const bindNames = (b: TypeScript.BindingName, out: string[]) => {
    if (ts.isIdentifier(b)) out.push(b.text);
    else for (const e of b.elements) if (!ts.isOmittedExpression(e)) bindNames(e.name, out);
  };
  (function visit(n: Node) {
    if (ts.isVariableDeclaration(n)) {
      const scope = scopeOf(n);
      const names: string[] = [];
      bindNames(n.name, names);
      for (const x of names) declare(scope, x);
      const init = n.initializer;
      if (init && ts.isCallExpression(init) && CELL.test(init.expression.getText(sf)) && ts.isArrayBindingPattern(n.name)) {
        const [a, b] = n.name.elements;
        if (a && b && !ts.isOmittedExpression(a) && !ts.isOmittedExpression(b) && ts.isIdentifier(a.name) && ts.isIdentifier(b.name)) setters.set(b.name.text, a.name.text);
      }
    }
    if (ts.isParameter(n) && ts.isIdentifier(n.name)) declare(n.parent, n.name.text);
    if (ts.isFunctionDeclaration(n) && n.name) declare(scopeOf(n), n.name.text);
    ts.forEachChild(n, visit);
  })(sf);

  const owner = (n: Node): Fn | null => {
    for (let p = n.parent; p; p = p.parent) if (isFn(p) && fnName(p)) return p;
    return null;
  };
  const encloses = (a: Node, b: Node) => {
    for (let p: Node | undefined = b; p; p = p.parent) if (p === a) return true;
    return false;
  };
  const declScope = (n: Node, name: string): Node | null => {
    for (let p = n.parent; p; p = p.parent) if ((isFn(p) || ts.isSourceFile(p)) && decls.get(p)?.has(name)) return p;
    return null;
  };

  // The slot a target expression names, if it outlives the writer's call.
  const slotOf = (e: TypeScript.Expression, w: Fn | null): string | null => {
    while (ts.isParenthesizedExpression(e) || ts.isNonNullExpression(e)) e = e.expression;
    if (ts.isIdentifier(e)) {
      const d = declScope(e, e.text);
      if (!d) return null;
      return ts.isSourceFile(d) || (w && d !== w && encloses(d, w)) ? e.text : null;
    }
    if (ts.isPropertyAccessExpression(e)) {
      let base: TypeScript.Expression = e;
      const chain: string[] = [];
      while (ts.isPropertyAccessExpression(base)) {
        chain.unshift(base.name.text);
        base = base.expression;
      }
      if (base.kind === ts.SyntaxKind.ThisKeyword) return `this.${chain[0]}`;
      const b = slotOf(base, w);
      if (!b) return null;
      return chain[0] === "current" ? b : `${b}.${chain[0]}`;
    }
    return null;
  };

  type Write = { slot: string; node: Node; fn: Fn | null; own: boolean };
  const writes: Write[] = [];
  const literalWrites: { cell: string; value: string; fn: Fn | null; node: Node }[] = [];
  const bumps: { token: string; fn: Fn }[] = [];
  const assignment = (k: TypeScript.SyntaxKind) => k >= ts.SyntaxKind.FirstAssignment && k <= ts.SyntaxKind.LastAssignment;
  (function visit(n: Node) {
    const w = owner(n);
    let target: TypeScript.Expression | null = null;
    let bump = false;
    if (ts.isBinaryExpression(n) && assignment(n.operatorToken.kind)) {
      target = n.left;
      const op = n.operatorToken.kind;
      bump = op === ts.SyntaxKind.PlusEqualsToken || (op === ts.SyntaxKind.EqualsToken && ts.isBinaryExpression(n.right) && n.right.operatorToken.kind === ts.SyntaxKind.PlusToken && n.right.left.getText(sf) === n.left.getText(sf));
    } else if ((ts.isPrefixUnaryExpression(n) || ts.isPostfixUnaryExpression(n)) && (n.operator === ts.SyntaxKind.PlusPlusToken || n.operator === ts.SyntaxKind.MinusMinusToken)) {
      target = n.operand;
      bump = n.operator === ts.SyntaxKind.PlusPlusToken;
    } else if (ts.isCallExpression(n)) {
      const c = n.expression;
      // A setter called in the body that declares its cell (an effect that
      // loads a form) is a load, not a transition: mark it.
      if (ts.isIdentifier(c) && setters.has(c.text)) writes.push({ slot: setters.get(c.text)!, node: n, fn: w, own: !!(w && decls.get(w)?.has(c.text)) });
      else if (ts.isPropertyAccessExpression(c) && setters.has(c.name.text)) writes.push({ slot: setters.get(c.name.text)!, node: n, fn: w, own: false });
      else if (ts.isPropertyAccessExpression(c) && MUT.has(c.name.text)) {
        const s = slotOf(c.expression, w);
        if (s) writes.push({ slot: s, node: n, fn: w, own: false });
      }
      // Rule C input: string literals a setter stores ("saving", "conflict").
      const setter = ts.isIdentifier(c) ? c.text : ts.isPropertyAccessExpression(c) ? c.name.text : null;
      // One argument only: a store's setState("key", v) names a path, not a value.
      if (setter && setters.has(setter) && n.arguments.length === 1) {
        const lits: string[] = [];
        const lit = (a: TypeScript.Expression) => {
          if (ts.isStringLiteral(a) && /^[A-Za-z][\w-]{0,23}$/.test(a.text)) lits.push(a.text);
          else if (ts.isConditionalExpression(a)) {
            lit(a.whenTrue);
            lit(a.whenFalse);
          } else if (ts.isParenthesizedExpression(a)) lit(a.expression);
        };
        lit(n.arguments[0]);
        for (const value of lits) literalWrites.push({ cell: setters.get(setter)!, value, fn: w, node: n });
      }
    }
    if (target && w) {
      const s = slotOf(target, w);
      if (s) {
        writes.push({ slot: s, node: n, fn: w, own: false });
        if (bump) bumps.push({ token: s, fn: w });
      }
    }
    ts.forEachChild(n, visit);
  })(sf);

  // Calls between the file's named functions, for Rule B.
  const byName = new Map<string, Fn[]>();
  const calls: [Fn, string][] = [];
  (function visit(n: Node) {
    if (isFn(n) && fnName(n)) {
      const k = fnName(n)!;
      const list = byName.get(k) ?? [];
      list.push(n);
      byName.set(k, list);
    }
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression)) {
      const w = owner(n);
      if (w) calls.push([w, n.expression.text]);
    }
    ts.forEachChild(n, visit);
  })(sf);
  const fnOf = (f: Fn | null): StateFunction => (f ? { name: fnName(f)!, line: line(f) } : { name: "<module>", line: 1 });
  // Functions are keyed by name and line, as the probe keys them: two same-named functions on one line are one writer.
  const keyOf = (f: Fn | null) => (f ? `${fnName(f)}@${line(f)}` : "<module>");

  // ---- Rule A: state clusters
  const byWriter = new Map<string, { fn: Fn; slots: Set<string> }>();
  for (const { slot, fn, own } of writes) {
    if (!fn || own) continue;
    const k = keyOf(fn);
    let entry = byWriter.get(k);
    if (!entry) byWriter.set(k, (entry = { fn, slots: new Set() }));
    entry.slots.add(slot);
  }
  const clusters: StateCluster[] = [];
  const resets = [...byWriter.keys()].filter((k) => RESET.test(k));
  const pairs = new Map<string, number>();
  for (const [k, { slots }] of byWriter) {
    if (resets.includes(k)) continue;
    const s = [...slots].sort();
    for (let i = 0; i < s.length; i++) for (let j = i + 1; j < s.length; j++) pairs.set(`${s[i]}|${s[j]}`, (pairs.get(`${s[i]}|${s[j]}`) ?? 0) + 1);
  }
  const coupled = new Set<string>();
  for (const [p, n] of pairs) if (n >= 2) for (const x of p.split("|")) coupled.add(x);
  const writers = [...byWriter].filter(([k, { slots }]) => !resets.includes(k) && [...slots].filter((x) => coupled.has(x)).length >= 2);
  if (coupled.size >= 3 && writers.length >= 2) {
    clusters.push({
      file: rel,
      slots: [...coupled].sort(),
      writers: writers.map(([, { fn, slots }]) => ({
        ...fnOf(fn),
        slots: [...slots].filter((x) => coupled.has(x)),
        lines: unique(writes.filter((x) => x.fn && keyOf(x.fn) === keyOf(fn) && !x.own && coupled.has(x.slot)).map((x) => line(x.node))),
      })),
      resets: resets.map((k) => k.split("@")[0]),
      score: coupled.size * writers.length,
    });
  }

  // ---- Rule B: token guards
  const tokens: StateToken[] = [];
  const tokenBumpers = new Map<string, Set<Fn>>();
  for (const { token, fn } of bumps) {
    let set = tokenBumpers.get(token);
    if (!set) tokenBumpers.set(token, (set = new Set()));
    set.add(fn);
  }
  const EQ = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken]);
  const compares = (cond: Node, t: string) => {
    let hit = false;
    (function v(x: Node) {
      if (ts.isBinaryExpression(x) && EQ.has(x.operatorToken.kind)) {
        const w = owner(x);
        if (slotOf(x.left, w) === t || slotOf(x.right, w) === t) hit = true;
      }
      ts.forEachChild(x, v);
    })(cond);
    return hit;
  };
  const exits = (st: TypeScript.Statement) => ts.isReturnStatement(st) || ts.isThrowStatement(st) || (ts.isBlock(st) && st.statements.some((s) => ts.isReturnStatement(s) || ts.isThrowStatement(s)));
  const guarded = (n: Node, t: string, w: Fn) => {
    for (let c: Node = n, p: Node | undefined = n.parent; p && c !== w; c = p, p = p.parent) {
      if (ts.isIfStatement(p) && c === p.thenStatement && compares(p.expression, t)) return true;
      if (ts.isConditionalExpression(p) && c === p.whenTrue && compares(p.condition, t)) return true;
      if (ts.isBinaryExpression(p) && p.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken && c === p.right && compares(p.left, t)) return true;
      if (ts.isBlock(p) || ts.isSourceFile(p)) {
        for (const st of p.statements) {
          if (st === c) break;
          if (ts.isIfStatement(st) && exits(st.thenStatement) && compares(st.expression, t)) return true;
        }
      }
    }
    return false;
  };
  const reach = (f: Fn, seen = new Set<Fn>()): Set<Fn> => {
    if (seen.has(f)) return seen;
    seen.add(f);
    for (const [caller, callee] of calls) if (caller === f) for (const g of byName.get(callee) ?? []) reach(g, seen);
    return seen;
  };
  for (const [t, bumpers] of tokenBumpers) {
    const users = new Map<Fn, { guarded: Map<string, number[]>; plain: Set<string> }>();
    for (const { slot, node, fn } of writes) {
      if (!fn || slot === t || bumpers.has(fn)) continue;
      let u = users.get(fn);
      if (!u) users.set(fn, (u = { guarded: new Map(), plain: new Set() }));
      if (guarded(node, t, fn)) u.guarded.set(slot, [...(u.guarded.get(slot) ?? []), line(node)]);
      else u.plain.add(slot);
    }
    const guardUsers = [...users].filter(([, u]) => u.guarded.size);
    if (!guardUsers.length) continue;
    // A bumper's writes include those of the file's functions it calls.
    const bumperWrites = new Map(
      [...bumpers].map((b) => {
        const fns = reach(b);
        return [b, new Set(writes.filter((x) => x.fn && fns.has(x.fn)).map((x) => x.slot))];
      }),
    );
    const findings: StateToken["findings"] = [];
    for (const [f, u] of guardUsers) {
      for (const [slot, lines] of u.guarded) {
        const missing = [...bumpers].filter((b) => !bumperWrites.get(b)!.has(slot)).map(fnOf);
        if (missing.length) findings.push({ slot, writer: fnOf(f), lines: unique(lines), stuck: u.plain.has(slot), missing });
      }
    }
    tokens.push({ file: rel, token: t, bumpers: [...bumpers].map(fnOf), guardUsers: guardUsers.map(([f]) => fnOf(f)), findings });
  }

  // ---- Rule C: one status cell, many values, many writers
  const statuses: StateStatus[] = [];
  const byCell = new Map<string, Map<string, { writers: Map<string, StateFunction>; lines: number[] }>>();
  for (const { cell, value, fn, node } of literalWrites) {
    let m = byCell.get(cell);
    if (!m) byCell.set(cell, (m = new Map()));
    let v = m.get(value);
    if (!v) m.set(value, (v = { writers: new Map(), lines: [] }));
    v.writers.set(keyOf(fn), fnOf(fn));
    v.lines.push(line(node));
  }
  for (const [cell, m] of byCell) {
    const all = new Set([...m.values()].flatMap((v) => [...v.writers.keys()]));
    if (m.size >= 4 && all.size >= 4) {
      statuses.push({ file: rel, cell, values: [...m].map(([value, v]) => ({ value, writers: [...v.writers.values()], lines: unique(v.lines) })), writers: all.size });
    }
  }
  return { clusters, tokens, statuses };
}

const unique = (lines: number[]) => [...new Set(lines)].sort((a, b) => a - b);
