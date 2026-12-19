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
 * One pass builds an index of state writes and tests; the rules only read it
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
/**
 * The object a field belongs to: `this`, a variable, a cell, or a value made
 * at one place. `local` when it dies with a call (a local, a parameter, a
 * fresh value): it is only ever itself. Two named variables are two objects;
 * `this` may be any object that is not local.
 */
type Receiver = { key: string; local?: boolean };
/** `variable` when the slot is a variable itself (`state`, `ns.state`), not a field path. */
type Access = { slot: Slot; life: Node; receiver: Receiver; variable?: boolean };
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
      variable: true,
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
  // Freeze a mutable source at the alias initializer. Index reassignments
  // once per file. A conditional assignment has no single known receiver.
  type Assignments = Map<Node, TypeScript.BinaryExpression[]>;
  const assignments = new Map<TypeScript.SourceFile, Assignments>();
  const sourceOf = (d: TypeScript.VariableDeclaration, use: Node) => {
    if (!ts.isVariableDeclarationList(d.parent)) return;
    if (d.parent.flags & ts.NodeFlags.Const) return d.initializer;
    const sf = d.getSourceFile();
    if (sf !== use.getSourceFile()) return;
    let index = assignments.get(sf);
    if (!index) {
      const writes: Assignments = new Map();
      index = writes;
      assignments.set(sf, writes);
      const visit = (n: Node) => {
        if (ts.isBinaryExpression(n) && ts.isIdentifier(n.left) && assignment(n.operatorToken.kind)) {
          const target = declarationOf(n.left);
          if (target) {
            const list = writes.get(target);
            if (list) list.push(n);
            else writes.set(target, [n]);
          }
        }
        ts.forEachChild(n, visit);
      };
      visit(sf);
    }
    let source = d.initializer;
    for (const write of index.get(d) ?? []) {
      if (write.end > use.pos) break;
      if (lifetime(write) !== lifetime(d)) continue;
      source = ts.isExpressionStatement(write.parent) && write.parent.parent === d.parent.parent.parent && write.operatorToken.kind === ts.SyntaxKind.EqualsToken ? write.right : undefined;
    }
    return source;
  };
  const resolving = new Set<Node>();
  /**
   * The object an expression names, as a receiver of fields: `this`; a
   * variable; a `const` alias of either, which is the object it copies (an
   * alias does not shorten the object's life); a field path (`this.state`),
   * whose own fields fold into it; or a value made here (`new X()`, a call),
   * which lives as long as the function that made it.
   */
  const object = (e: TypeScript.Expression): { receiver: Receiver; life: Node; slot: Slot | null; path: boolean } => {
    e = unwrap(e);
    if (e.kind === ts.SyntaxKind.ThisKeyword) {
      // One key for every class: a field declaration is shared only along one class chain, so a subclass's `this` is its base's.
      return { receiver: { key: "this" }, life: e.getSourceFile(), slot: null, path: false };
    }
    if (ts.isIdentifier(e)) {
      const d = declarationOf(e);
      // An alias that names itself (`const panel = panel.current`, an unfinished edit) is its own variable.
      if (d && ts.isVariableDeclaration(d) && ts.isIdentifier(d.name) && !resolving.has(d)) {
        const source = sourceOf(d, e);
        const init = source && unwrap(source);
        if (init && (init.kind === ts.SyntaxKind.ThisKeyword || ts.isIdentifier(init) || ts.isPropertyAccessExpression(init))) {
          resolving.add(d);
          try {
            return object(init);
          } finally {
            resolving.delete(d);
          }
        }
      }
      if (d && variableLike(d)) {
        const v = variable(d, e.text);
        return { ...v, path: false };
      }
    } else if (ts.isPropertyAccessExpression(e)) {
      const a = access(e);
      // A namespace member is a variable, whose fields stay apart; a field path's fields fold into it.
      if (a) return { ...a, path: !a.variable };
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
    if (obj.path && obj.slot && obj.receiver.key === "this") return { slot: obj.slot, life: obj.life, receiver: obj.receiver };
    const at0 = chain[next];
    const decl = declarationOf(at0.name);
    if (classField(decl)) {
      // A static field lives with its class; an instance field as long as its receiver.
      const isStatic = !!ts.getModifiers(decl)?.some((m) => m.kind === ts.SyntaxKind.StaticKeyword);
      return {
        slot: { key: at(decl), name: `this.${at0.name.text}`, home: rel(decl.getSourceFile().fileName), line: line(decl) },
        life: isStatic ? decl.getSourceFile() : obj.life,
        receiver: isStatic ? { key: `static@${at(decl)}` } : obj.receiver,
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

  /** Whether a method call changes its receiver, by its row: a standard-library member's (`Map.delete`), else a package member's. */
  const mutates = (callee: TypeScript.PropertyAccessExpression): boolean => {
    const standard = browserMember(ts, checker, callee);
    return standard ? standardMutation(models, standard) : changesReceiver(libraryMemberModel(models, ts, checker, callee));
  };

  // ---- The index: every write, bump, status literal, test and exit, over all files.
  const writes: Write[] = [];
  const writesAt = new Map<Node, Write[]>();
  const literalWrites: { slot: Slot; value: string; fn: Fn | null; node: Node }[] = [];
  /** Tests (for guards) with the file that binds them. */
  const conditions: { cond: Node; bound: BoundFile }[] = [];
  const callbackOwners = new Map<Fn, Fn>();
  const registrations = new Set<Node>();
  type Call = TypeScript.CallExpression;
  type Local = { calls: Map<Call, Fn>; sites: Map<Fn, Call[]>; params: Write[] };
  const perFile = new Map<TypeScript.SourceFile, Local>();
  const assignment = (k: TypeScript.SyntaxKind) => k >= ts.SyntaxKind.FirstAssignment && k <= ts.SyntaxKind.LastAssignment;
  const testAttributes = (el: TypeScript.JsxOpeningLikeElement): TypeScript.Expression[] => {
    const row = ts.isIdentifier(el.tagName) ? builtinTsModel(ts, checker, el.tagName) : null;
    if (!row) return [];
    return el.attributes.properties.flatMap((a) =>
      ts.isJsxAttribute(a) && ts.isIdentifier(a.name) && a.initializer && ts.isJsxExpression(a.initializer) && a.initializer.expression && testsProp(row, a.name.text) ? [a.initializer.expression] : [],
    );
  };
  const writesIn = new Map<string, Write[]>();
  const record = (x: Write) => {
    writes.push(x);
    const inFile = writesIn.get(x.file);
    if (inFile) inFile.push(x);
    else writesIn.set(x.file, [x]);
    const here = writesAt.get(x.node);
    if (here) here.push(x);
    else writesAt.set(x.node, [x]);
  };
  for (const bound of files) {
    bindWith(bound);
    const sf = bound.source;
    const file = rel(sf.fileName);
    const local: Local = { calls: new Map(), sites: new Map(), params: [] };
    perFile.set(sf, local);
    const push = (cond: Node) => conditions.push({ cond, bound });
    const visit = (n: Node) => {
      const w = owner(n);
      let target: TypeScript.Expression | null = null;
      let bump = false;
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
        const named = ts.isIdentifier(c) ? c : ts.isPropertyAccessExpression(c) ? c.name : null;
        const decl = named && declarationOf(named);
        const callee = decl && (ts.isVariableDeclaration(decl) || ts.isPropertyDeclaration(decl)) ? decl.initializer : decl;
        if (callee && isFn(callee) && callee.getSourceFile() === sf && fnName(callee)) {
          local.calls.set(n, callee);
          const sites = local.sites.get(callee);
          if (sites) sites.push(n);
          else local.sites.set(callee, [n]);
        }
        if (w && ts.isPropertyAccessExpression(c) && ["then", "catch", "finally"].includes(c.name.text)) {
          registrations.add(n);
          for (const arg of n.arguments) {
            if (!ts.isIdentifier(arg)) continue;
            const d = declarationOf(arg);
            const cb = d && ts.isVariableDeclaration(d) ? d.initializer : d;
            if (cb && isFn(cb) && owner(cb) === w) callbackOwners.set(cb, w);
          }
        }
        const p = pair(c);
        if (p?.role === "setter") {
          // A setter called in the body that makes its cell (an effect that loads a form) is a load, not a transition.
          record({ slot: p.slot, receiver: { key: p.slot.key }, node: n, fn: w, file, own: !!w && p.maker === w, bump: false });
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
        else if (ts.isPropertyAccessExpression(target)) {
          // Parameter writes are call effects, never slots living in the helper.
          const a = access(target);
          if (a && w.parameters.some((p) => at(p) === a.receiver.key)) {
            const effect = { slot: a.slot, receiver: a.receiver, node: n, fn: w, file, own: false, bump };
            local.params.push(effect);
            writesAt.set(n, [effect]);
          }
        }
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
  // A slot and a token are each one declaration on one receiver: `panel.busy` is not `preview.busy`.
  const tokens: StateToken[] = [];
  const EQ = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken]);
  const NE = new Set([ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken]);
  const keyOfWrite = (x: { slot: Slot; receiver: Receiver }) => `${x.slot.key}\n${x.receiver.key}`;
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
    const inFile = writesIn.get(file) ?? [];
    const { calls, sites, params } = perFile.get(sf)!;
    // Bind fields to the argument of this invocation. For a plain object the
    // slot key includes the variable. A class field keeps its declaration.
    const bindWrite = (w: Write, site?: Call): Write => {
      if (!site || !w.fn) return w;
      const key = w.receiver.key;
      const index = w.fn.parameters.findIndex((p) => at(p) === key);
      const arg = index >= 0 ? site.arguments[index] : key === "this" && ts.isPropertyAccessExpression(site.expression) ? site.expression.expression : null;
      if (!arg) return w;
      const obj = object(arg);
      const slot = obj.slot && w.slot.key.startsWith(key + ".")
        ? { ...obj.slot, key: obj.slot.key + w.slot.key.slice(key.length), name: obj.slot.name + w.slot.key.slice(key.length) }
        : w.slot;
      return { ...w, slot, receiver: obj.receiver };
    };
    const bumps: Write[] = [];
    for (const w of [...inFile, ...params]) {
      if (!w.bump || !w.fn) continue;
      const uses = sites.get(w.fn);
      if (uses && (w.receiver.key === "this" || params.includes(w))) {
        for (const site of uses) bumps.push(bindWrite(w, site));
      } else if (!params.includes(w)) bumps.push(w);
    }
    if (!bumps.length) continue;
    /** A token: one declaration on one receiver. */
    type Token = { slot: string; receiver: Receiver };
    /** Whether two receivers may be one object: the same key, or `this` and anything that is not local. */
    const mayAlias = (a: Receiver, b: Receiver) => a.key === b.key || (a.key === "this" && !b.local) || (b.key === "this" && !a.local);
    /** Whether an expression may be the token. */
    const isToken = (e: TypeScript.Expression, token: Token) => {
      const a = access(e);
      if (!a || a.slot.key !== token.slot) return false;
      if (mayAlias(a.receiver, token.receiver)) return true;
      // A local instance can be this when the call names that instance.
      const fn = owner(e);
      return a.receiver.key === "this" && !!fn && !!sites.get(fn)?.some((site) =>
        ts.isPropertyAccessExpression(site.expression) && object(site.expression.expression).receiver.key === token.receiver.key,
      );
    };
    /** An `await` or `yield` in a node, outside the functions in it. */
    const suspends = (n: Node): boolean => {
      let hit = false;
      (function v(x: Node) {
        if (hit || (x !== n && ts.isFunctionLike(x))) return;
        if (ts.isAwaitExpression(x) || ts.isYieldExpression(x)) hit = true;
        else ts.forEachChild(x, v);
      })(n);
      return hit;
    };
    const snapshotOf = (e: TypeScript.BinaryExpression, token: Token) => {
      const other = unwrap(isToken(e.left, token) ? e.right : e.left);
      return ts.isIdentifier(other) ? declarationOf(other) : null;
    };
    /**
     * How a test compares the token: `eq` (still current when true), `ne`
     * (superseded when true), or null. A function in the test runs later, or
     * not at all: its comparisons are not the test's.
     */
    const compares = (cond: Node, token: Token, snapshots: Set<Node | null>): "eq" | "ne" | null => {
      let hit: "eq" | "ne" | null = null;
      (function v(x: Node) {
        if (hit || (x !== cond && ts.isFunctionLike(x))) return;
        if (ts.isBinaryExpression(x) && EQ.has(x.operatorToken.kind) && (isToken(x.left, token) || isToken(x.right, token))) {
          snapshots.add(snapshotOf(x, token));
          hit = NE.has(x.operatorToken.kind) ? "ne" : "eq";
        }
        ts.forEachChild(x, v);
      })(cond);
      return hit;
    };
    /**
     * Whether a test that evaluated to `value` proves the token current:
     * `id === token` true, `id !== token` false, through `!`, `&&` and `||`.
     * A test that awaits may compare before the await: it proves nothing.
     */
    const provesCurrent = (cond: TypeScript.Expression, value: boolean, token: Token, snapshot: Node | null): boolean => {
      if (!snapshot || suspends(cond)) return false;
      const e = unwrap(cond);
      if (ts.isPrefixUnaryExpression(e) && e.operator === ts.SyntaxKind.ExclamationToken) return provesCurrent(e.operand, !value, token, snapshot);
      if (!ts.isBinaryExpression(e)) return false;
      const op = e.operatorToken.kind;
      if (EQ.has(op) && (isToken(e.left, token) || isToken(e.right, token))) return snapshotOf(e, token) === snapshot && (NE.has(op) ? !value : value);
      if (op === ts.SyntaxKind.AmpersandAmpersandToken) return value && (provesCurrent(e.left, true, token, snapshot) || provesCurrent(e.right, true, token, snapshot));
      if (op === ts.SyntaxKind.BarBarToken) return !value && (provesCurrent(e.left, false, token, snapshot) || provesCurrent(e.right, false, token, snapshot));
      return false;
    };
    /** Whether a write runs only while the token is current (`current`), only once it is superseded (`stale`), or either way (null). */
    const guarded = (n: Node, token: Token, w: Fn, snapshots: Set<Node | null>): "current" | "stale" | null => {
      const compare = (cond: Node) => compares(cond, token, snapshots);
      const when = (k: "eq" | "ne" | null) => (k === "eq" ? "current" : k === "ne" ? "stale" : null);
      for (let c: Node = n, p: Node | undefined = n.parent; p && c !== w; c = p, p = p.parent) {
        if (ts.isIfStatement(p) && c !== p.expression) {
          const test = compare(p.expression);
          if (test) return when(c === p.thenStatement ? test : flip(test));
        }
        if (ts.isConditionalExpression(p) && c !== p.condition) {
          const test = compare(p.condition);
          if (test) return when(c === p.whenTrue ? test : flip(test));
        }
        if (ts.isBinaryExpression(p) && p.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken && c === p.right) {
          const test = compare(p.left);
          if (test) return when(test);
        }
        if (ts.isBlock(p) || ts.isSourceFile(p)) {
          for (const st of p.statements) {
            if (st === c) break;
            // Code after `if (stale) return;` runs only while the token is current.
            if (ts.isIfStatement(st) && exitsBlock(st.thenStatement)) {
              const test = compare(st.expression);
              if (test) return when(flip(test));
            }
          }
        }
      }
      return null;
    };
    /** Whether a node runs only on some paths through `root`: the right of `&&`, `||` or `??`, or an arm of `?:`. */
    const conditional = (x: Node, root: Node) => {
      for (let c = x, p = x.parent; p && c !== root; c = p, p = p.parent) {
        if (ts.isBinaryExpression(p) && c === p.right && [ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.QuestionQuestionToken].includes(p.operatorToken.kind)) return true;
        if (ts.isConditionalExpression(p) && c !== p.condition) return true;
      }
      return false;
    };
    // Only prefix increment returns the new value, and only to the binding the guard reads.
    const captured = (n: Node, snapshot: Node | null) => {
      if (!snapshot || !ts.isPrefixUnaryExpression(n)) return false;
      let p = n.parent;
      while (ts.isParenthesizedExpression(p)) p = p.parent;
      if (ts.isVariableDeclaration(p)) return p === snapshot;
      return ts.isBinaryExpression(p) && p.operatorToken.kind === ts.SyntaxKind.EqualsToken && unwrap(p.right) === n && declarationOf(p.left) === snapshot;
    };

    /**
     * What one path through a body knows: whether the slot may be set or
     * clear by its last write, and whether the token is proven current. A
     * superseding call bumps the token at any `await`, so `await` drops the
     * proof; the body's own captured bump makes it.
     */
    type Flow = { set: boolean; current: boolean; bumped?: boolean };
    /** Ways a statement ends: on to the next one, `return`, `throw`, an unlabeled `break`/`continue`, or one to a label. */
    type Run = { normal: Flow[]; exits: Flow[]; throws: Flow[]; breaks: Flow[]; labeled: Map<string, Flow[]> };
    const dedupe = (flows: Flow[]) => [...new Map(flows.map((f) => [`${f.set}${f.current}${!!f.bumped}`, f])).values()];
    const none = (normal: Flow[] = []): Run => ({ normal, exits: [], throws: [], breaks: [], labeled: new Map() });
    const join = (runs: Run[]): Run => {
      const labeled = new Map<string, Flow[]>();
      for (const r of runs) for (const [k, v] of r.labeled) labeled.set(k, dedupe([...(labeled.get(k) ?? []), ...v]));
      return {
        normal: dedupe(runs.flatMap((r) => r.normal)),
        exits: dedupe(runs.flatMap((r) => r.exits)),
        throws: dedupe(runs.flatMap((r) => r.throws)),
        breaks: dedupe(runs.flatMap((r) => r.breaks)),
        labeled,
      };
    };
    // A superseding call has to take ownership on every exit after its
    // bump. Reuse the writer's control flow for helpers, with actual arguments.
    type Cancellation = { site?: Call; stack: Set<Fn>; busy: boolean };
    /** Can any exit after finally leave the flag set? Registering a callback
     * cannot prove cleanup. It may never run, even on the normal path. */
    const leaves = (body: Fn, slot: string, token: Token, entry: Flow, snapshot: Node | null, cancel?: Cancellation): boolean => {
      const actual = (e: TypeScript.Expression) => {
        if (!cancel?.site || !ts.isIdentifier(e)) return e;
        const d = declarationOf(e);
        const index = body.parameters.findIndex((p) => p === d);
        return cancel.site.arguments[index] ?? e;
      };
      // Route suspension failures to the nearest enclosing try. Its catch and
      // finally run outside that handler, so their failures propagate outward.
      const uncaught: Flow[] = [];
      let rejected = uncaught;
      const suspend = (f: Flow) => {
        const resumed = { ...f, current: false };
        rejected.push(resumed);
        return resumed;
      };
      const effects = (n: Node, f: Flow): Flow => {
        let out = f;
        (function v(x: Node) {
          if (ts.isFunctionLike(x)) return;
          ts.forEachChild(x, v);
          if (rejected !== uncaught && ts.isCallExpression(x) && !writesAt.has(x)) rejected.push(out);
          if (registrations.has(x)) out = { ...out, current: false };
          if (ts.isAwaitExpression(x) || ts.isYieldExpression(x)) out = suspend(out);
          if (cancel && ts.isCallExpression(x) && !x.questionDotToken && !conditional(x, n)) {
            const helper = calls.get(x);
            if (helper && !cancel.stack.has(helper) && !(ts.getCombinedModifierFlags(helper) & ts.ModifierFlags.Async) && !ts.isOptionalChain(x)) {
              const stack = new Set(cancel.stack).add(helper);
              const missing = leaves(helper, slot, token, { set: true, current: false, bumped: true }, null, { ...cancel, site: x, stack });
              if (!missing) out = { ...out, set: false };
            }
          }
          for (const raw of writesAt.get(x) ?? []) {
            const w = bindWrite(raw, cancel?.site);
            const maybe = conditional(x, n);
            if (w.slot.key === token.slot && w.bump && mayAlias(w.receiver, token.receiver)) out = { ...out, current: captured(w.node, snapshot) && !maybe, bumped: true };
            else if (keyOfWrite(w) === slot) {
              const cleared = (cancel && !cancel.busy) || resets(w.node);
              out = { ...out, set: !cleared || (maybe && out.set) };
            }
          }
        })(n);
        return out;
      };
      const seq = (stmts: readonly TypeScript.Statement[], f: Flow): Run => {
        let flows = [f];
        const rest: Run[] = [];
        for (const st of stmts) {
          const r = join(flows.map((x) => run(st, x)));
          rest.push({ ...r, normal: [] });
          flows = r.normal;
        }
        return join([none(flows), ...rest]);
      };
      const branch = (st: TypeScript.Statement | undefined, f: Flow): Run => (st ? run(st, f) : none([f]));
      const run = (st: TypeScript.Statement, f: Flow): Run => {
        if (ts.isBlock(st)) return seq(st.statements, f);
        if (ts.isIfStatement(st)) {
          const g = effects(st.expression, f);
          const condition = actual(unwrap(st.expression));
          if (condition.kind === ts.SyntaxKind.TrueKeyword) return branch(st.thenStatement, g);
          if (condition.kind === ts.SyntaxKind.FalseKeyword) return branch(st.elseStatement, g);
          return join([branch(st.thenStatement, { ...g, current: g.current || provesCurrent(st.expression, true, token, snapshot) }), branch(st.elseStatement, { ...g, current: g.current || provesCurrent(st.expression, false, token, snapshot) })]);
        }
        if (ts.isReturnStatement(st)) return { ...none(), exits: [st.expression ? effects(st.expression, f) : f] };
        if (ts.isThrowStatement(st)) return { ...none(), throws: [effects(st.expression, f)] };
        if (ts.isBreakStatement(st) || ts.isContinueStatement(st)) return st.label ? { ...none(), labeled: new Map([[st.label.text, [f]]]) } : { ...none(), breaks: [f] };
        if (ts.isTryStatement(st)) {
          const outer = rejected;
          rejected = [];
          const tried = run(st.tryBlock, f);
          tried.throws = dedupe([...tried.throws, ...rejected]);
          rejected = outer;
          const handler = st.catchClause?.block;
          const caught = handler ? join([{ ...tried, throws: [] }, ...tried.throws.map((x) => run(handler, x))]) : tried;
          if (!st.finallyBlock) return caught;
          const fin = st.finallyBlock;
          // A finally runs on every way out, then that way out goes on, unless the finally leaves itself.
          const after = (flows: Flow[], as: "normal" | "exits" | "throws" | "breaks"): Run => {
            const r = join(flows.map((x) => run(fin, x)));
            return { ...r, normal: [], [as]: dedupe([...r[as], ...r.normal]) };
          };
          const labels = [...caught.labeled].map(([k, v]) => {
            const r = join(v.map((x) => run(fin, x)));
            return { ...r, normal: [], labeled: new Map([...r.labeled, [k, dedupe([...(r.labeled.get(k) ?? []), ...r.normal])]]) };
          });
          return join([after(caught.normal, "normal"), after(caught.exits, "exits"), after(caught.throws, "throws"), after(caught.breaks, "breaks"), ...labels]);
        }
        if (ts.isIterationStatement(st, false)) {
          const head = ts.isForStatement(st) ? [st.initializer, st.condition, st.incrementor] : ts.isForInStatement(st) || ts.isForOfStatement(st) || ts.isWhileStatement(st) || ts.isDoStatement(st) ? [st.expression] : [];
          // `for await` suspends at each pass.
          const waits = ts.isForOfStatement(st) && !!st.awaitModifier;
          const initial = head.reduce((x, h) => (h ? effects(h, x) : x), f);
          const g = waits ? suspend(initial) : initial;
          const pass = run(st.statement, g);
          // Zero or more passes: the loop ends from the head, after a pass, or at a `break`.
          const ends = [g, ...pass.normal.map((x) => waits ? suspend(x) : x), ...pass.breaks.map((x) => waits ? suspend(x) : x)];
          return { ...pass, normal: dedupe(ends), breaks: [] };
        }
        if (ts.isSwitchStatement(st)) {
          const g = effects(st.expression, f);
          // A case falls through into the next one until a `break`.
          let into: Flow[] = [];
          const rest: Run[] = [];
          for (const clause of st.caseBlock.clauses) {
            const r = join(dedupe([g, ...into]).map((x) => seq(clause.statements, x)));
            rest.push({ ...r, normal: [], breaks: [] });
            into = dedupe([...r.normal]);
            rest.push(none(r.breaks));
          }
          return join([none(into), ...rest, none(st.caseBlock.clauses.some(ts.isDefaultClause) ? [] : [g])]);
        }
        if (ts.isLabeledStatement(st)) {
          const r = run(st.statement, f);
          const label = st.label.text;
          const labeled = new Map(r.labeled);
          labeled.delete(label);
          return { ...r, normal: dedupe([...r.normal, ...(r.labeled.get(label) ?? [])]), labeled };
        }
        if (ts.isFunctionDeclaration(st) || ts.isClassDeclaration(st)) return none([f]);
        return none([effects(st, f)]);
      };
      const code = (body as TypeScript.FunctionLikeDeclaration).body;
      const result = code ? (ts.isBlock(code) ? seq(code.statements, entry) : none([effects(code, entry)])) : none([entry]);
      return [...result.normal, ...result.exits, ...result.throws, ...rejected, ...result.breaks].some((x) => x.set && (cancel ? x.bumped : !x.current));
    };

    const byToken = new Map<string, { token: Token; bumpers: Map<Fn, Set<Fn>>; name: string }>();
    for (const b of bumps) {
      const k = keyOfWrite(b);
      let entry = byToken.get(k);
      if (!entry) byToken.set(k, (entry = { token: { slot: b.slot.key, receiver: b.receiver }, bumpers: new Map(), name: b.slot.name }));
      // Report the named owner, but check the body that actually increments
      // the token. A callback can run after its owner has returned.
      const body = lifetime(b.node);
      if (!isFn(body)) continue;
      const bodies = entry.bumpers.get(b.fn!);
      if (bodies) bodies.add(body);
      else entry.bumpers.set(b.fn!, new Set([body]));
    }
    for (const { token, bumpers, name: tokenName } of byToken.values()) {
      type Use = { guarded: Map<string, { name: string; nodes: Node[]; snapshots: Set<Node | null>; write: Write }>; sets: Map<string, Node[]> };
      const users = new Map<Fn, Use>();
      // A bumper is a guard user too (`const id = ++version`): it is left out only of its own `missing` list.
      for (const x of inFile) {
        if (!x.fn || x.slot.key === token.slot) continue;
        const k = keyOfWrite(x);
        const writer = callbackOwners.get(x.fn) ?? x.fn;
        let u = users.get(writer);
        if (!u) users.set(writer, (u = { guarded: new Map(), sets: new Map() }));
        const snapshots = new Set<Node | null>();
        const when = guarded(x.node, token, x.fn, snapshots);
        if (when && x.receiver.key === "this" && token.receiver.key !== "this") {
          const uses = sites.get(writer);
          if (uses && !uses.some((site) => mayAlias(bindWrite(x, site).receiver, token.receiver))) continue;
        }
        if (when === "current") {
          const g = u.guarded.get(k) ?? { name: x.slot.name, nodes: [], snapshots, write: x };
          for (const snapshot of snapshots) g.snapshots.add(snapshot);
          g.nodes.push(x.node);
          u.guarded.set(k, g);
        } else if (when === null && !resets(x.node)) u.sets.set(k, [...(u.sets.get(k) ?? []), x.node]);
      }
      const guardUsers = [...users].filter(([, u]) => u.guarded.size);
      if (!guardUsers.length) continue;
      const findings: StateToken["findings"] = [];
      for (const [f, u] of guardUsers) {
        for (const [key, { name, nodes, snapshots, write }] of u.guarded) {
          // Dropped only when no way out of the work leaves the slot set while the token may be
          // superseded. The work is the function and each callback it hands the guarded writes to;
          // a path through the function that leaves before it reaches that callback counts too.
          // A flag the function sets (stuck) is set from that write on; any other slot holds an
          // earlier call's value from the start.
          // Stuck: the function sets the flag before its first guarded write.
          const first = Math.min(...nodes.map((n) => n.getStart()));
          const stuck = (u.sets.get(key) ?? []).some((n) => n.getStart() < first);
          const callbacks = new Set(nodes.map((n) => ts.findAncestor(n.parent, ts.isFunctionLike) as Node).filter((b) => b !== f));
          const snapshot = snapshots.size === 1 ? [...snapshots][0] : null;
          const left =
            leaves(f, key, token, { set: !stuck, current: false }, snapshot) || [...callbacks].some((b) => leaves(b as Fn, key, token, { set: true, current: false }, snapshot));
          if (!left) continue;
          const target = write.receiver.key === "this" ? keyOfWrite({ slot: write.slot, receiver: token.receiver }) : key;
          const missing = [...bumpers].filter(([b, bodies]) => {
            if (b === f) return false;
            return [...bodies].some((body) => {
              const uses = sites.get(body) ?? [undefined];
              return uses.some((site) => leaves(body, target, token, { set: true, current: false }, null, { site, stack: new Set([body]), busy: stuck }));
            });
          }).map(([b]) => fnOf(b));
          if (missing.length) findings.push({ slot: name, writer: fnOf(f), lines: unique(nodes.map(line)), stuck, missing });
        }
      }
      tokens.push({ file, token: tokenName, bumpers: [...bumpers.keys()].map((b) => fnOf(b)), guardUsers: guardUsers.map(([f]) => fnOf(f)), findings });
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
