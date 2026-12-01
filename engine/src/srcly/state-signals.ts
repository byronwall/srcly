import type * as TypeScript from "typescript";
import { CellSites, pairRole } from "../analysis/cells";
import { builtinLibraryModels, builtinTsModel, changesReceiver, libraryMemberModel, standardMutation } from "../analysis/library-models";
import { browserMember } from "../analysis/program-evidence-support";
import { testsProp } from "../analysis/slots";
import type { StateCluster, StateFunction, StateGuard, StateStatus, StateToken } from "./contracts/state-signals";

type Ts = typeof TypeScript;
type Node = TypeScript.Node;
type Fn = TypeScript.SignatureDeclaration;

/**
 * Rules A, B and C (contracts/state-signals.ts) over the Program's files.
 * One pass builds an index of state accesses; the rules only read it
 * (docs/dataflow-engine.md, Implicit state). Each access keeps three things
 * apart:
 *
 * - the slot: the declaration a write reaches, through the checker (a store's
 *   setter called from a view writes the store's slot);
 * - the receiver: the object a field belongs to, through `const` aliases, so
 *   `const s = state; s.a = 1` writes `state.a`, and a fresh instance's
 *   `draft.token` is not `this.token`;
 * - the lifetime: the function or file the receiver lives as long as. A write
 *   is state only when it outlives the writer's call.
 *
 * Library rows say which calls make a cell (`cell`) and which methods change
 * their receiver (`mutates`, or `consumes` with `writes: "this"`), never a
 * list of names here.
 */
export type StateSignals = { clusters: StateCluster[]; tokens: StateToken[]; statuses: StateStatus[] };

/** Folders and files the rules skip: generated output, fixtures, docs and tests. */
const SKIP_DIR = /(^|\/)(node_modules|dist|dist-[a-z]+|build|coverage|\.git|\.claude|tmp|docs|reference|examples|e2e)(\/|$)/;
const SKIP_FILE = /\.d\.ts$|\.(test|spec|stories|probe)\.|\/tests?\//;

/** Whether the rules read a file, by its path relative to the root. */
export function stateSignalsRead(rel: string): boolean {
  return /\.(ts|tsx)$/.test(rel) && !SKIP_FILE.test(rel) && !SKIP_DIR.test(rel.split("/").slice(0, -1).join("/"));
}

/** Writers that set every slot at once (a constructor, a load or a reset): not a transition. */
const RESET = /^(reset|init|clear|load|hydrate|dispose|constructor)/i;

/** A slot: what outlives one call, by the declaration it is (`key`), the name shown, and the file it lives in. */
type Slot = { key: string; name: string; home: string; line: number };
/** The object a field belongs to. `local` when it dies with a call: it is only ever itself. */
type Receiver = { key: string; local: boolean };
type Access = { slot: Slot; life: Node; receiver: Receiver };
type Write = { slot: Slot; receiver: Receiver; node: Node; fn: Fn | null; file: string; own: boolean; bump: boolean };

/** A file to read and the checker that binds it: its own tsconfig's, when that resolves imports differently from the primary's. */
export type BoundFile = { source: TypeScript.SourceFile; checker: TypeScript.TypeChecker };

export function stateSignals(ts: Ts, files: readonly BoundFile[], rel: (file: string) => string): StateSignals {
  // One cell index per checker, over the files it binds.
  const cellsOf = new Map<TypeScript.TypeChecker, CellSites>();
  for (const f of files) if (!cellsOf.has(f.checker)) cellsOf.set(f.checker, new CellSites(ts, f.checker, files.filter((g) => g.checker === f.checker).map((g) => g.source)));
  // The file being read: every lookup below binds with its checker.
  let checker = files[0]?.checker;
  let cells = files[0] ? cellsOf.get(files[0].checker)! : null;
  const bindWith = (f: BoundFile) => {
    checker = f.checker;
    cells = cellsOf.get(f.checker)!;
  };
  const models = builtinLibraryModels();
  const isFn = (n: Node): n is Fn =>
    ts.isFunctionDeclaration(n) || ts.isMethodDeclaration(n) || ts.isArrowFunction(n) || ts.isFunctionExpression(n) || ts.isGetAccessor(n) || ts.isSetAccessor(n) || ts.isConstructorDeclaration(n);
  const line = (n: Node) => n.getSourceFile().getLineAndCharacterOfPosition(n.getStart()).line + 1;
  const at = (n: Node) => `${rel(n.getSourceFile().fileName)}:${n.getStart()}`;

  const fnName = (n: Fn): string | null => {
    if (n.name && ts.isIdentifier(n.name)) return n.name.text;
    if (ts.isConstructorDeclaration(n)) return "constructor";
    const p = n.parent;
    if (ts.isVariableDeclaration(p) && ts.isIdentifier(p.name)) return p.name.text;
    if (ts.isPropertyAssignment(p) && (ts.isIdentifier(p.name) || ts.isStringLiteral(p.name))) return p.name.text;
    if (ts.isPropertyDeclaration(p) && ts.isIdentifier(p.name)) return p.name.text;
    if (ts.isJsxExpression(p) && ts.isJsxAttribute(p.parent)) return `<${p.parent.name.getText()}>`;
    return null; // a callback: its writes belong to the named function around it
  };
  /** The named function a node runs in; callbacks roll up to it. */
  const owner = (n: Node): Fn | null => {
    for (let p = n.parent; p; p = p.parent) if (isFn(p) && fnName(p)) return p;
    return null;
  };
  /** The function or file whose call a declaration lives as long as; block scopes fold in. */
  const lifetime = (n: Node): Node => {
    let p = n.parent;
    while (p && !isFn(p) && !ts.isSourceFile(p)) p = p.parent;
    return p;
  };
  const encloses = (a: Node, b: Node) => {
    for (let p: Node | undefined = b; p; p = p.parent) if (p === a) return true;
    return false;
  };
  const unwrap = (e: TypeScript.Expression) => {
    while (ts.isParenthesizedExpression(e) || ts.isNonNullExpression(e) || ts.isAsExpression(e) || ts.isSatisfiesExpression(e)) e = e.expression;
    return e;
  };

  // A name's symbol and declaration, through import aliases.
  const symbolOf = (id: TypeScript.Node): TypeScript.Symbol | undefined => {
    let symbol = checker.getSymbolAtLocation(id);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    return symbol;
  };
  const declarationOf = (id: TypeScript.Node): TypeScript.Declaration | null => symbolOf(id)?.valueDeclaration ?? null;
  const variableLike = (d: Node): d is TypeScript.VariableDeclaration | TypeScript.BindingElement | TypeScript.ParameterDeclaration =>
    ts.isVariableDeclaration(d) || ts.isBindingElement(d) || ts.isParameter(d);
  /** A class field: a property declaration or a constructor parameter property, shared by every method and subclass and by reads through an instance. */
  const classField = (d: Node | null): d is TypeScript.PropertyDeclaration | TypeScript.ParameterDeclaration =>
    !!d && (ts.isPropertyDeclaration(d) || (ts.isParameter(d) && ts.isConstructorDeclaration(d.parent) && !!ts.getModifiers(d)?.length));
  /** A variable: its own slot, receiver and lifetime. */
  const variable = (d: TypeScript.VariableDeclaration | TypeScript.BindingElement | TypeScript.ParameterDeclaration, fallback: string): Access => {
    const life = lifetime(d);
    return {
      slot: { key: at(d), name: ts.isIdentifier(d.name) ? d.name.text : fallback, home: rel(d.getSourceFile().fileName), line: line(d) },
      life,
      receiver: { key: at(d), local: !ts.isSourceFile(life) },
    };
  };

  /** The half of a state pair a callee is, through the checker (`setX`, `state.setX`, `{ x } = store`). */
  const pair = (callee: TypeScript.Expression) => {
    if (!ts.isIdentifier(callee) && !ts.isPropertyAccessExpression(callee)) return null;
    const role = pairRole(cells!.handleOf(callee));
    if (!role) return null;
    const getter = role.getter;
    const slot: Slot = { key: at(getter), name: getter.text, home: rel(getter.getSourceFile().fileName), line: line(getter) };
    return { role: role.role, slot, maker: lifetime(ts.findAncestor(getter, ts.isVariableDeclaration) ?? getter) };
  };

  // ---- Access resolution: one answer per expression, shared by every rule.
  const accessMemo = new Map<Node, Access | null>();
  /**
   * The object an expression names, as a receiver of fields: `this`; a
   * variable; a `const` alias of either, which is the object it copies (an
   * alias does not shorten the object's life); a field path (`this.state`),
   * whose own fields fold into it; or a value made here (`new X()`, a call),
   * which lives as long as the function that made it.
   */
  const object = (e: TypeScript.Expression, depth = 0): { receiver: Receiver; life: Node; slot: Slot | null; path: boolean } => {
    e = unwrap(e);
    if (e.kind === ts.SyntaxKind.ThisKeyword) {
      const cls = ts.findAncestor(e, ts.isClassLike);
      return { receiver: { key: `this@${cls ? at(cls) : rel(e.getSourceFile().fileName)}`, local: false }, life: e.getSourceFile(), slot: null, path: false };
    }
    if (ts.isIdentifier(e)) {
      const d = declarationOf(e);
      if (d && ts.isVariableDeclaration(d) && ts.isIdentifier(d.name) && d.initializer && depth < 4 && ts.isVariableDeclarationList(d.parent) && d.parent.flags & ts.NodeFlags.Const) {
        const init = unwrap(d.initializer);
        if (init.kind === ts.SyntaxKind.ThisKeyword || ts.isIdentifier(init) || ts.isPropertyAccessExpression(init)) return object(init, depth + 1);
      }
      if (d && variableLike(d)) {
        const v = variable(d, e.text);
        return { ...v, path: false };
      }
    } else if (ts.isPropertyAccessExpression(e)) {
      const a = access(e);
      if (a) return { ...a, path: true };
    }
    const life = lifetime(e);
    return { receiver: { key: at(e), local: true }, life, slot: null, path: false };
  };

  /**
   * The slot an expression names, with its receiver and lifetime: a variable,
   * a class field (`this.x`, `store.x`, `ns.store.x`), a field of a variable
   * (`a.b`; `ref.current` is the ref). Deeper paths are the first field's slot.
   * A class field lives as long as its receiver: `this` outlives the method, a
   * `new X()` kept in a local dies with the call. A bare name is its own
   * variable even when it copies another: a primitive copy is a snapshot.
   */
  function access(e: TypeScript.Expression): Access | null {
    e = unwrap(e);
    if (accessMemo.has(e)) return accessMemo.get(e)!;
    let out: Access | null = null;
    if (ts.isIdentifier(e)) {
      const d = declarationOf(e);
      out = d && variableLike(d) ? variable(d, e.text) : null;
    } else if (ts.isPropertyAccessExpression(e)) out = field(e);
    accessMemo.set(e, out);
    return out;
  }
  const field = (e: TypeScript.PropertyAccessExpression): Access | null => {
    const chain: TypeScript.PropertyAccessExpression[] = [];
    let base: TypeScript.Expression = e;
    while (ts.isPropertyAccessExpression(base)) {
      chain.unshift(base);
      base = unwrap(base.expression);
    }
    let obj: { receiver: Receiver; life: Node; slot: Slot | null; path: boolean };
    let next = 0;
    if (ts.isIdentifier(base) && (symbolOf(base)?.flags ?? 0) & ts.SymbolFlags.Module) {
      // `ns.state.x`: a namespace import's member is the variable it exports.
      const d = declarationOf(chain[0].name);
      if (!d || !variableLike(d)) return null;
      const v = variable(d, chain[0].name.text);
      if (chain.length === 1) return v;
      obj = { ...v, path: false };
      next = 1;
    } else obj = object(base);
    const at0 = chain[next];
    const decl = declarationOf(at0.name);
    if (classField(decl)) {
      // A static field lives with its class; an instance field as long as its receiver.
      const isStatic = !!ts.getModifiers(decl)?.some((m) => m.kind === ts.SyntaxKind.StaticKeyword);
      return {
        slot: { key: at(decl), name: `this.${at0.name.text}`, home: rel(decl.getSourceFile().fileName), line: line(decl) },
        life: isStatic ? decl.getSourceFile() : obj.life,
        receiver: isStatic ? { key: `static@${at(decl)}`, local: false } : obj.receiver,
      };
    }
    if (base.kind === ts.SyntaxKind.ThisKeyword && next === 0) {
      // A field the class never declares (assigned in a method): one slot per class.
      const cls = ts.findAncestor(e, ts.isClassLike);
      if (!cls) return null;
      return { slot: { key: `${at(cls)}#this.${at0.name.text}`, name: `this.${at0.name.text}`, home: rel(cls.getSourceFile().fileName), line: line(cls) }, life: cls.getSourceFile(), receiver: obj.receiver };
    }
    if (!obj.slot) return null;
    // A field of a field path (`this.state.x`, or an alias of one) is the path's slot.
    if (obj.path || at0.name.text === "current") return { slot: obj.slot, life: obj.life, receiver: obj.receiver };
    const name = at0.name.text;
    return { slot: { key: `${obj.slot.key}.${name}`, name: `${obj.slot.name}.${name}`, home: obj.slot.home, line: obj.slot.line }, life: obj.life, receiver: obj.receiver };
  };
  /** An access a writer in `w` changes: one that outlives the writer's call. A method that mutates its receiver changes the object it names (`const items = this.items; items.push(x)`). */
  const written = (e: TypeScript.Expression, w: Fn | null, receiver = false): Access | null => {
    const o = receiver ? object(e) : null;
    const found = o ? (o.slot ? { slot: o.slot, life: o.life, receiver: o.receiver } : null) : access(e);
    if (!found) return null;
    return ts.isSourceFile(found.life) || (w && found.life !== w && encloses(found.life, w)) ? found : null;
  };
  /** A slot a read sees: a pair's getter called, or a slot named. */
  const readSlot = (e: TypeScript.Expression): Slot | null => {
    e = unwrap(e);
    if (ts.isCallExpression(e)) {
      const p = pair(e.expression);
      return p?.role === "getter" ? p.slot : null;
    }
    return access(e)?.slot ?? null;
  };
  /** Two receivers may be one object unless one dies with its call and they differ. */
  const sameObject = (a: Receiver, b: Receiver) => a.key === b.key || (!a.local && !b.local);

  /** Whether a method call changes its receiver, by its row: a standard-library member's (`Map.delete`), else a package member's. */
  const mutates = (callee: TypeScript.PropertyAccessExpression): boolean => {
    const standard = browserMember(ts, checker, callee);
    return standard ? standardMutation(models, standard) : changesReceiver(libraryMemberModel(models, ts, checker, callee));
  };

  // ---- The index: every write, bump, status literal, test and exit, over all files.
  const writes: Write[] = [];
  const writesAt = new Map<Node, Write[]>();
  const literalWrites: { slot: Slot; value: string; fn: Fn | null; node: Node }[] = [];
  /** Tests (for guards) with the file that binds them, and `return`/`throw` statements by the named function they leave. */
  const conditions: { cond: Node; bound: BoundFile }[] = [];
  const exits = new Map<Fn, Node[]>();
  type Local = { calls: [Fn, string][]; byName: Map<string, Fn[]> };
  const perFile = new Map<TypeScript.SourceFile, Local>();
  const assignment = (k: TypeScript.SyntaxKind) => k >= ts.SyntaxKind.FirstAssignment && k <= ts.SyntaxKind.LastAssignment;
  const testAttributes = (el: TypeScript.JsxOpeningLikeElement): TypeScript.Expression[] => {
    const row = ts.isIdentifier(el.tagName) ? builtinTsModel(ts, checker, el.tagName) : null;
    if (!row) return [];
    return el.attributes.properties.flatMap((a) =>
      ts.isJsxAttribute(a) && ts.isIdentifier(a.name) && a.initializer && ts.isJsxExpression(a.initializer) && a.initializer.expression && testsProp(row, a.name.text) ? [a.initializer.expression] : [],
    );
  };
  const record = (x: Write) => {
    writes.push(x);
    writesAt.set(x.node, [...(writesAt.get(x.node) ?? []), x]);
  };
  for (const bound of files) {
    bindWith(bound);
    const sf = bound.source;
    const file = rel(sf.fileName);
    const local: Local = { calls: [], byName: new Map() };
    perFile.set(sf, local);
    const push = (cond: Node) => conditions.push({ cond, bound });
    const visit = (n: Node) => {
      const w = owner(n);
      let target: TypeScript.Expression | null = null;
      let bump = false;
      if (isFn(n) && fnName(n)) local.byName.set(fnName(n)!, [...(local.byName.get(fnName(n)!) ?? []), n]);
      if ((ts.isReturnStatement(n) || ts.isThrowStatement(n)) && w) exits.set(w, [...(exits.get(w) ?? []), n]);
      if (ts.isIfStatement(n) || ts.isWhileStatement(n) || ts.isDoStatement(n)) push(n.expression);
      else if (ts.isConditionalExpression(n)) push(n.condition);
      else if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) testAttributes(n).forEach(push);
      if (ts.isBinaryExpression(n) && (n.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken || n.operatorToken.kind === ts.SyntaxKind.BarBarToken)) push(n.left);
      if (ts.isBinaryExpression(n) && assignment(n.operatorToken.kind)) {
        target = n.left;
        const op = n.operatorToken.kind;
        bump = op === ts.SyntaxKind.PlusEqualsToken || (op === ts.SyntaxKind.EqualsToken && ts.isBinaryExpression(n.right) && n.right.operatorToken.kind === ts.SyntaxKind.PlusToken && n.right.left.getText() === n.left.getText());
      } else if ((ts.isPrefixUnaryExpression(n) || ts.isPostfixUnaryExpression(n)) && (n.operator === ts.SyntaxKind.PlusPlusToken || n.operator === ts.SyntaxKind.MinusMinusToken)) {
        target = n.operand;
        bump = n.operator === ts.SyntaxKind.PlusPlusToken;
      } else if (ts.isCallExpression(n)) {
        const c = n.expression;
        if (ts.isIdentifier(c) && w) local.calls.push([w, c.text]);
        const p = pair(c);
        if (p?.role === "setter") {
          // A setter called in the body that makes its cell (an effect that loads a form) is a load, not a transition.
          record({ slot: p.slot, receiver: { key: p.slot.key, local: false }, node: n, fn: w, file, own: !!w && p.maker === w, bump: false });
          // Rule C input: string literals a setter stores ("saving", "conflict"). One argument only: a store's setState("key", v) names a path.
          if (n.arguments.length === 1) {
            const lit = (a: TypeScript.Expression) => {
              if (ts.isStringLiteral(a) && /^[A-Za-z][\w-]{0,23}$/.test(a.text)) literalWrites.push({ slot: p.slot, value: a.text, fn: w, node: n });
              else if (ts.isConditionalExpression(a)) {
                lit(a.whenTrue);
                lit(a.whenFalse);
              } else if (ts.isParenthesizedExpression(a)) lit(a.expression);
            };
            lit(n.arguments[0]);
          }
        } else if (ts.isPropertyAccessExpression(c) && mutates(c)) {
          const s = written(c.expression, w, true);
          if (s) record({ slot: s.slot, receiver: s.receiver, node: n, fn: w, file, own: false, bump: false });
        }
      }
      if (target && w) {
        const s = written(target, w);
        if (s) record({ slot: s.slot, receiver: s.receiver, node: n, fn: w, file, own: false, bump });
      }
      ts.forEachChild(n, visit);
    };
    visit(sf);
  }

  /** A writer as the result names it. Top-level code is `<module>` at the write's line; one in another file than `home` names its file. */
  const fnOf = (f: Fn | null, home?: string, node?: Node): StateFunction => {
    const file = f ? rel(f.getSourceFile().fileName) : node ? rel(node.getSourceFile().fileName) : null;
    const named = f ? { name: fnName(f)!, line: line(f) } : { name: "<module>", line: node ? line(node) : 1 };
    return file && home && file !== home ? { ...named, file } : named;
  };
  // Functions are keyed by file, name and line: two same-named functions on one line are one writer. Top-level code is one writer per file.
  const keyOf = (f: Fn | null, node?: Node) => (f ? `${rel(f.getSourceFile().fileName)}#${fnName(f)}@${line(f)}` : `${node ? rel(node.getSourceFile().fileName) : ""}#<module>`);
  const unique = (lines: number[]) => [...new Set(lines)].sort((a, b) => a - b);
  const homes = [...new Set(writes.map((x) => x.slot.home))].sort();

  // ---- Rule A: state clusters, one per file the slots live in.
  const clusters: StateCluster[] = [];
  const clusterKeys: { cluster: StateCluster; keys: Map<string, string> }[] = [];
  for (const home of homes) {
    const here = writes.filter((x) => x.slot.home === home && x.fn && !x.own);
    const byWriter = new Map<string, { fn: Fn; slots: Map<string, string> }>();
    for (const { slot, fn } of here) {
      const k = keyOf(fn);
      let entry = byWriter.get(k);
      if (!entry) byWriter.set(k, (entry = { fn: fn!, slots: new Map() }));
      entry.slots.set(slot.key, slot.name);
    }
    const isReset = (k: string) => RESET.test(k.slice(k.indexOf("#") + 1));
    const pairs = new Map<string, number>();
    for (const [k, { slots }] of byWriter) {
      if (isReset(k)) continue;
      const s = [...slots.keys()].sort();
      for (let i = 0; i < s.length; i++) for (let j = i + 1; j < s.length; j++) pairs.set(`${s[i]}\n${s[j]}`, (pairs.get(`${s[i]}\n${s[j]}`) ?? 0) + 1);
    }
    const coupled = new Set<string>();
    for (const [p, n] of pairs) if (n >= 2) for (const x of p.split("\n")) coupled.add(x);
    const writers = [...byWriter].filter(([k, { slots }]) => !isReset(k) && [...slots.keys()].filter((x) => coupled.has(x)).length >= 2);
    if (coupled.size < 3 || writers.length < 2) continue;
    // One label per slot: two declarations that share a name (`this.ready` in two classes) get their line.
    const coupledSlots = new Map(here.filter((x) => coupled.has(x.slot.key)).map((x) => [x.slot.key, x.slot]));
    const taken = new Map<string, number>();
    for (const slot of coupledSlots.values()) taken.set(slot.name, (taken.get(slot.name) ?? 0) + 1);
    const names = new Map([...coupledSlots].map(([key, slot]) => [key, taken.get(slot.name)! > 1 ? `${slot.name}@${slot.line}` : slot.name]));
    // Declarations on one line still collide: number them.
    const seen = new Map<string, number>();
    for (const [key, name] of names) {
      const n = (seen.get(name) ?? 0) + 1;
      seen.set(name, n);
      if (n > 1) names.set(key, `${name}#${n}`);
    }
    const cluster: StateCluster = {
      file: home,
      slots: [...names.values()].sort(),
      writers: writers.map(([k, { fn, slots }]) => ({
        ...fnOf(fn, home),
        slots: [...slots.keys()].filter((x) => coupled.has(x)).map((x) => names.get(x)!),
        lines: unique(here.filter((x) => keyOf(x.fn) === k && coupled.has(x.slot.key)).map((x) => line(x.node))),
      })),
      resets: [...byWriter.keys()].filter(isReset).map((k) => k.slice(k.indexOf("#") + 1).split("@")[0]),
      score: coupled.size * writers.length,
      guards: [],
    };
    clusters.push(cluster);
    clusterKeys.push({ cluster, keys: names });
  }

  // ---- Guards: tests that read 2+ of a cluster's slots, in any file, with the tests around them.
  if (clusterKeys.length) {
    const wanted = new Set(clusterKeys.flatMap(({ keys }) => [...keys.keys()]));
    const readsIn = new Map<Node, Set<string>>();
    const reads = (cond: Node): Set<string> => {
      const cached = readsIn.get(cond);
      if (cached) return cached;
      const out = new Set<string>();
      (function v(x: Node) {
        // A function in a test runs later, or not at all: its reads are not the test's.
        if (x !== cond && ts.isFunctionLike(x)) return;
        if (ts.isExpression(x)) {
          const s = readSlot(x);
          if (s && wanted.has(s.key)) {
            out.add(s.key);
            if (!ts.isCallExpression(x)) return;
          }
        }
        ts.forEachChild(x, v);
      })(cond);
      readsIn.set(cond, out);
      return out;
    };
    /**
     * The tests a node runs under: branches it sits in, up to its function. A
     * function runs later, under its own tests, unless it is a JSX child that
     * its element calls as it renders (`<Show when>{(s) => …}</Show>`).
     */
    const around = (n: Node): Node[] => {
      const out: Node[] = [];
      for (let c: Node = n, p: Node | undefined = n.parent; p; c = p, p = p.parent) {
        if (ts.isFunctionLike(p) && !(ts.isJsxExpression(p.parent) && ts.isJsxElement(p.parent.parent) && testAttributes(p.parent.parent.openingElement).length)) break;
        if (ts.isIfStatement(p) && c !== p.expression) out.push(p.expression);
        else if (ts.isConditionalExpression(p) && c !== p.condition) out.push(p.condition);
        else if (ts.isBinaryExpression(p) && c === p.right && (p.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken || p.operatorToken.kind === ts.SyntaxKind.BarBarToken)) out.push(p.left);
        else if (ts.isJsxElement(p) && c !== p.openingElement) out.push(...testAttributes(p.openingElement));
      }
      return out;
    };
    for (const { cond, bound } of conditions) {
      bindWith(bound);
      const own = reads(cond);
      if (!own.size) continue;
      const all = new Set([...own, ...around(cond).flatMap((c) => [...reads(c)])]);
      for (const { cluster, keys } of clusterKeys) {
        if (![...own].some((k) => keys.has(k))) continue;
        const slots = [...all].filter((k) => keys.has(k)).map((k) => keys.get(k)!).sort();
        if (slots.length < 2) continue;
        const guard: StateGuard = { file: rel(cond.getSourceFile().fileName), line: line(cond), slots };
        if (!cluster.guards.some((g) => g.file === guard.file && g.line === guard.line && g.slots.join() === guard.slots.join())) cluster.guards.push(guard);
      }
    }
    // The cluster's own file first, then the files that test its state from outside.
    for (const { cluster } of clusterKeys) {
      cluster.guards.sort((a, b) => Number(a.file !== cluster.file) - Number(b.file !== cluster.file) || (a.file < b.file ? -1 : a.file > b.file ? 1 : a.line - b.line));
    }
  }

  // ---- Rule B: token guards, within the file that bumps the token.
  const tokens: StateToken[] = [];
  const EQ = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken]);
  const NE = new Set([ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken]);
  /** Whether a write puts back an empty value (`false`, `null`, `undefined`, `0`, `""`): a reset, not a new state. */
  const resets = (n: Node) => {
    const value = ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.EqualsToken ? n.right : ts.isCallExpression(n) && n.arguments.length === 1 ? n.arguments[0] : null;
    if (!value) return false;
    const v = unwrap(value);
    return v.kind === ts.SyntaxKind.FalseKeyword || v.kind === ts.SyntaxKind.NullKeyword || (ts.isIdentifier(v) && v.text === "undefined") || (ts.isNumericLiteral(v) && v.text === "0") || (ts.isStringLiteral(v) && v.text === "");
  };
  const exitsBlock = (st: TypeScript.Statement) => ts.isReturnStatement(st) || ts.isThrowStatement(st) || (ts.isBlock(st) && st.statements.some((s) => ts.isReturnStatement(s) || ts.isThrowStatement(s)));
  const flip = (k: "eq" | "ne" | null) => (k === "eq" ? "ne" : k === "ne" ? "eq" : null);
  for (const bound of files) {
    bindWith(bound);
    const sf = bound.source;
    const file = rel(sf.fileName);
    const inFile = writes.filter((x) => x.file === file);
    const bumps = inFile.filter((x) => x.bump && x.fn);
    if (!bumps.length) continue;
    const { calls, byName } = perFile.get(sf)!;
    /**
     * How a test compares the token on one of its bumped receivers: `eq` (still
     * current when true), `ne` (superseded when true), or null. A function in
     * the test runs later, or not at all: its comparisons are not the test's.
     */
    const compares = (cond: Node, t: string, receivers: Receiver[]): "eq" | "ne" | null => {
      let hit: "eq" | "ne" | null = null;
      const isToken = (e: TypeScript.Expression) => {
        const a = access(e);
        return !!a && a.slot.key === t && receivers.some((r) => sameObject(r, a.receiver));
      };
      (function v(x: Node) {
        if (hit || (x !== cond && ts.isFunctionLike(x))) return;
        if (ts.isBinaryExpression(x) && EQ.has(x.operatorToken.kind) && (isToken(x.left) || isToken(x.right))) hit = NE.has(x.operatorToken.kind) ? "ne" : "eq";
        ts.forEachChild(x, v);
      })(cond);
      return hit;
    };
    /** Whether a node runs only while the token is current (`current`), only once it is superseded (`stale`), or either way (null). */
    const guarded = (n: Node, t: string, receivers: Receiver[], w: Fn): "current" | "stale" | "reset" | null => {
      const when = (k: "eq" | "ne" | null) => (k === "eq" ? "current" : k === "ne" ? "stale" : null);
      /** A stale write that always runs once the branch is taken (only statements and blocks between) and empties its slot. */
      const stale = (branch: Node) => {
        for (let x: Node = n.parent; x !== branch; x = x.parent) if (!ts.isExpressionStatement(x) && !ts.isBlock(x)) return "stale";
        return resets(n) ? "reset" : "stale";
      };
      const branch = (k: "current" | "stale" | null, c: Node) => (k === "stale" ? stale(c) : k);
      for (let c: Node = n, p: Node | undefined = n.parent; p && c !== w; c = p, p = p.parent) {
        if (ts.isIfStatement(p) && c === p.thenStatement && compares(p.expression, t, receivers)) return branch(when(compares(p.expression, t, receivers)), c);
        if (ts.isIfStatement(p) && c === p.elseStatement && compares(p.expression, t, receivers)) return branch(when(flip(compares(p.expression, t, receivers))), c);
        if (ts.isConditionalExpression(p) && c === p.whenTrue && compares(p.condition, t, receivers)) return when(compares(p.condition, t, receivers));
        if (ts.isBinaryExpression(p) && p.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken && c === p.right && compares(p.left, t, receivers)) return when(compares(p.left, t, receivers));
        if (ts.isBlock(p) || ts.isSourceFile(p)) {
          for (const st of p.statements) {
            if (st === c) break;
            // Code after `if (stale) return;` runs only while the token is current.
            if (ts.isIfStatement(st) && exitsBlock(st.thenStatement) && compares(st.expression, t, receivers)) return when(flip(compares(st.expression, t, receivers)));
          }
        }
      }
      return null;
    };
    /** Whether a write of `key` that empties it always runs before `exit`: an earlier statement in a block the exit sits in. */
    const clearedBefore = (exit: Node, key: string, w: Fn) => {
      for (let c: Node = exit, p: Node | undefined = exit.parent; p && c !== w; c = p, p = p.parent) {
        if (!ts.isBlock(p)) continue;
        for (const st of p.statements) {
          if (st === c) break;
          if (ts.isExpressionStatement(st) && (writesAt.get(unwrap(st.expression)) ?? []).some((x) => x.slot.key === key && resets(x.node))) return true;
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
    const byToken = new Map<string, { bumpers: Set<Fn>; receivers: Receiver[]; name: string }>();
    for (const b of bumps) {
      let entry = byToken.get(b.slot.key);
      if (!entry) byToken.set(b.slot.key, (entry = { bumpers: new Set(), receivers: [], name: b.slot.name }));
      entry.bumpers.add(b.fn!);
      if (!entry.receivers.some((r) => r.key === b.receiver.key)) entry.receivers.push(b.receiver);
    }
    for (const [t, { bumpers, receivers, name: tokenName }] of byToken) {
      type Use = { guarded: Map<string, { name: string; lines: number[] }>; sets: Map<string, Node[]>; staleClears: Set<string> };
      const users = new Map<Fn, Use>();
      // A bumper is a guard user too (`const id = ++version`): it is left out only of its own `missing` list.
      for (const { slot, node, fn } of inFile) {
        if (!fn || slot.key === t) continue;
        let u = users.get(fn);
        if (!u) users.set(fn, (u = { guarded: new Map(), sets: new Map(), staleClears: new Set() }));
        const when = guarded(node, t, receivers, fn);
        if (when === "current") {
          const g = u.guarded.get(slot.key) ?? { name: slot.name, lines: [] };
          g.lines.push(line(node));
          u.guarded.set(slot.key, g);
        } else if (when === "reset") u.staleClears.add(slot.key);
        else if (when === "stale") continue;
        else if (!resets(node)) u.sets.set(slot.key, [...(u.sets.get(slot.key) ?? []), node]);
      }
      /**
       * The superseded path always empties the slot: some stale branch clears it,
       * and every exit after the slot is set either runs only while the token is
       * current or follows a clear. An earlier `if (stale) return`, or another
       * early return (`if (this.disposed) return`), leaves it set.
       */
      const alwaysCleared = (f: Fn, key: string, u: Use) => {
        if (!u.staleClears.has(key)) return false;
        const from = Math.min(...(u.sets.get(key) ?? [f]).map((n) => n.getStart()));
        for (const exit of exits.get(f) ?? []) {
          if (exit.getStart() < from) continue;
          // An exit of a callback that never tests the token is that callback's, not the work's.
          const inner = ts.findAncestor(exit.parent, ts.isFunctionLike)!;
          if (inner !== f && !compares(inner, t, receivers)) continue;
          if (guarded(exit, t, receivers, f) === "current") continue;
          if (!clearedBefore(exit, key, f)) return false;
        }
        return true;
      };
      const guardUsers = [...users].filter(([, u]) => u.guarded.size);
      if (!guardUsers.length) continue;
      // A bumper's writes include those of the file's functions it calls.
      const bumperWrites = new Map(
        [...bumpers].map((b) => {
          const fns = reach(b);
          return [b, new Set(inFile.filter((x) => x.fn && fns.has(x.fn)).map((x) => x.slot.key))];
        }),
      );
      const findings: StateToken["findings"] = [];
      for (const [f, u] of guardUsers) {
        for (const [key, { name, lines }] of u.guarded) {
          if (alwaysCleared(f, key, u)) continue;
          const missing = [...bumpers].filter((b) => b !== f && !bumperWrites.get(b)!.has(key)).map((b) => fnOf(b));
          if (missing.length) findings.push({ slot: name, writer: fnOf(f), lines: unique(lines), stuck: u.sets.has(key), missing });
        }
      }
      tokens.push({ file, token: tokenName, bumpers: [...bumpers].map((b) => fnOf(b)), guardUsers: guardUsers.map(([f]) => fnOf(f)), findings });
    }
  }

  // ---- Rule C: one status cell, many values, many writers (in any file).
  const statuses: StateStatus[] = [];
  const byCell = new Map<string, { slot: Slot; values: Map<string, { writers: Map<string, StateFunction>; lines: number[] }> }>();
  for (const { slot, value, fn, node } of literalWrites) {
    let cell = byCell.get(slot.key);
    if (!cell) byCell.set(slot.key, (cell = { slot, values: new Map() }));
    let v = cell.values.get(value);
    if (!v) cell.values.set(value, (v = { writers: new Map(), lines: [] }));
    v.writers.set(keyOf(fn, node), fnOf(fn, slot.home, node));
    // Lines are in the cell's file; a writer in another file names its own file and line.
    if (rel(node.getSourceFile().fileName) === slot.home) v.lines.push(line(node));
  }
  for (const { slot, values } of byCell.values()) {
    const all = new Set([...values.values()].flatMap((v) => [...v.writers.keys()]));
    if (values.size >= 4 && all.size >= 4) {
      statuses.push({ file: slot.home, cell: slot.name, values: [...values].map(([value, v]) => ({ value, writers: [...v.writers.values()], lines: unique(v.lines) })), writers: all.size });
    }
  }
  return { clusters, tokens, statuses };
}
