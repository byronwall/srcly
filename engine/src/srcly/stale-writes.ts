import type * as TypeScript from "typescript";
import type { LibraryModelRow } from "../analysis/library-models";
import { bindingIdentifiers } from "../analysis/program-evidence-support";
import type { StateFunction, StateLateAnswer } from "./contracts/state-signals";
import { flowThrough, type Reject } from "./statement-flow";

type Ts = typeof TypeScript;
type Node = TypeScript.Node;
type Fn = TypeScript.SignatureDeclaration;
type Slot = { key: string; name: string; home: string; line: number };

/** What Rule D reads of the index and the checker (`state-signals.ts` makes it, bound to the file being read). */
export type StaleKit = {
  ts: Ts;
  isFn: (n: Node) => n is Fn;
  unwrap: (e: TypeScript.Expression) => TypeScript.Expression;
  /** The declaration a name binds to; for `{ q }`, the variable it copies. */
  declarationOf: (id: Node) => Node | null;
  /** The half of a state pair a callee or name is. */
  pair: (e: TypeScript.Expression) => { role: "getter" | "setter"; slot: Slot } | null;
  readSlot: (e: TypeScript.Expression) => Slot | null;
  /** Slots some code writes: what a run can compare its own copy against. */
  isWritten: (key: string) => boolean;
  /** The slots a node writes, with whether each write puts back an empty value. */
  writesOf: (n: Node) => { key: string; empty: boolean }[];
  row: (callee: TypeScript.Expression) => LibraryModelRow | null;
  exits: (st: TypeScript.Statement) => boolean;
  /** Whether a value is a promise, by its type. Null when the type does not say. */
  promise: (e: TypeScript.Expression) => boolean | null;
  writer: (n: Node) => StateFunction;
  line: (n: Node) => number;
};

/**
 * What one path of a run knows. `late`: a request that carries the run's
 * trigger has settled, so a newer run may have answered already. `current`: a
 * test since then proves that none has. `aborts`: what the run waits for next
 * took a signal that the next run aborts, so a superseded run rejects and
 * never gets past the wait. `response`: it holds the response of such a
 * request, whose body reads reject too.
 */
type Path = { late: boolean; current: boolean; aborts: boolean; response: boolean };
type Env = {
  /** Values that differ between runs, with the parts of the trigger each is made from. */
  carries: Map<Node, Set<string>>;
  /** A parameter and the function handed to it at this call. */
  handed: Map<Node, TypeScript.Expression>;
  /** The functions the run is in, outermost first. A callback is part of the function it is written in. */
  stack: Fn[];
  /** False in a function that runs later: what it reads starts no new run. */
  tracked: boolean;
};
type Hit = { node: Node; slot: Slot; frame: Fn; error: boolean };

const MAX_DEPTH = 6;
/** Reads of a response's body, which reject when its request is aborted. */
const BODY = new Set(["json", "text", "blob", "arrayBuffer", "bytes", "formData"]);
/** Calls that run a function after the work around it is done: what it reads starts no new run. */
const TIMER = new Set(["setTimeout", "setInterval", "queueMicrotask", "requestAnimationFrame", "requestIdleCallback"]);
const PROMISE = /^Promise\.(all|allSettled|race|any|resolve|reject)$/;
/** Array methods that call a function for each item. */
const LIST = new Set(["map", "flatMap", "forEach", "filter", "find", "some", "every"]);
/** Array methods that find one item, or where it is. */
const LOOKUP = new Set(["find", "findLast", "findIndex", "findLastIndex", "indexOf"]);
/**
 * Handlers of a choice, where the newest value replaces the one before
 * (`onInput`, `onValueChange`, `onSelect`). Every run of any other handler
 * counts (`onCreate`, `onDelete`), so no answer of theirs is an old one.
 */
const CHOICE = /^on:?\w*(input|change|select|search|commit)$/i;

/**
 * Rule D: a write that lets an older answer replace a newer one. Work that
 * runs again on a new value (an effect, a handler with a parameter) sends the
 * value in a request, and writes state once it settles with nothing on that
 * path to prove that no newer run has started.
 *
 * A trigger that never reaches the request asks one question once
 * (`[measured]`, `[files]` as a receiver): every answer is the same, so it is
 * not a hit. Neither is a constant, an entry under its own key, the text of
 * the error one action caught, or work that refuses to start twice.
 */
export function staleWrites(kit: StaleKit, source: TypeScript.SourceFile, file: string): StateLateAnswer[] {
  const { ts, isFn, unwrap, declarationOf, pair, readSlot, row } = kit;
  const found = new Map<string, StateLateAnswer>();
  const none: Env = { carries: new Map(), handed: new Map(), stack: [], tracked: true };

  const within = (n: Node, root: Node) => {
    for (let p: Node | undefined = n; p; p = p.parent) if (p === root) return true;
    return false;
  };
  const some = (root: Node, test: (n: Node) => boolean, intoFunctions = true): boolean => {
    let hit = false;
    (function v(n: Node) {
      if (hit || (!intoFunctions && n !== root && ts.isFunctionLike(n))) return;
      if (test(n)) hit = true;
      else ts.forEachChild(n, v);
    })(root);
    return hit;
  };
  const isLookup = (n: Node): n is TypeScript.CallExpression => ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) && LOOKUP.has(n.expression.name.text) && n.arguments.length > 0;
  const nameOf = (e: TypeScript.Expression) => (ts.isIdentifier(e) ? e : ts.isPropertyAccessExpression(e) ? e.name : null);
  /** The function an expression names in this file, through what this call was handed and a wrapper (`useCallback`, `debounce`). */
  const functionOf = (e: TypeScript.Expression, env: Env, depth = 0): Fn | null => {
    e = unwrap(e);
    if (isFn(e)) return e;
    if (depth > 4) return null;
    if (ts.isCallExpression(e)) return e.arguments[0] && row(e.expression)?.model === "wraps" ? functionOf(e.arguments[0], env, depth + 1) : null;
    const name = nameOf(e);
    const d = name && declarationOf(name);
    if (!d) return null;
    const handed = env.handed.get(d);
    if (handed) return functionOf(handed, env, depth + 1);
    if (d.getSourceFile() !== source) return null;
    // A signature with no body (`declare function`) is code outside this file.
    if (isFn(d)) return (d as TypeScript.FunctionLikeDeclaration).body ? d : null;
    return (ts.isVariableDeclaration(d) || ts.isPropertyDeclaration(d) || ts.isPropertyAssignment(d)) && d.initializer ? functionOf(d.initializer, env, depth + 1) : null;
  };
  const isAsync = (f: Fn) => !!(ts.getCombinedModifierFlags(f as TypeScript.Declaration) & ts.ModifierFlags.Async);
  /** The one expression a small function returns. */
  const returned = (f: Fn): TypeScript.Expression | null => {
    const body = (f as TypeScript.FunctionLikeDeclaration).body;
    if (!body) return null;
    if (!ts.isBlock(body)) return body;
    const only = body.statements.length === 1 ? body.statements[0] : null;
    return only && ts.isReturnStatement(only) ? (only.expression ?? null) : null;
  };
  /** The function a cleanup runs: given to `onCleanup`, returned by a React effect, or named or called by one of these. */
  const isCleanup = (f: Node | undefined, entry: Fn, returns: boolean, depth = 0): boolean => {
    if (!f || !isFn(f)) return false;
    const registered = (n: Node) => (ts.isCallExpression(n.parent) && n.parent.expression !== n ? !!row(n.parent.expression)?.cleanup : returns && ts.isReturnStatement(n.parent) && ts.findAncestor(n.parent, ts.isFunctionLike) === entry);
    if (registered(f)) return true;
    const named = ts.isFunctionDeclaration(f) ? f : ts.isVariableDeclaration(f.parent) ? f.parent : null;
    if (!named || depth > 2) return false;
    return some(entry, (n) => {
      if (!ts.isIdentifier(n) || n === named.name || declarationOf(n) !== named) return false;
      const around = ts.findAncestor(n, ts.isFunctionLike);
      return registered(n) || (ts.isCallExpression(n.parent) && n.parent.expression === n && around !== entry && around !== f && isCleanup(around, entry, returns, depth + 1));
    });
  };

  /** Walk one run of `entry`. The trigger: the values that start it, whether its own reads do, and whether it returns its cleanup. */
  const walk = (entry: Fn, trigger: { names: Node[]; paths: string[]; reads: boolean; source?: Node; returnsCleanup?: boolean }, label: StateFunction) => {
    const hits = new Map<Node, Hit>();
    /** Functions that prove a run current somewhere: their author says that runs overlap. */
    const checks = new Set<Fn>();
    /** Requests sent so far with something the trigger decides. */
    let asked = 0;
    /** How many of them took a signal. */
    let signalled = 0;
    const local = (d: Node, env: Env) => env.stack.some((f) => within(d, f));

    /** What a call of `callee` reads: a getter, or a memo or a local helper with everything that one reads. */
    const readsOfCall = (callee: TypeScript.Expression, depth: number): string[] => {
      const getter = pair(callee);
      if (getter?.role === "getter") return [getter.slot.key];
      const name = nameOf(callee);
      const d = name && declarationOf(name);
      if (!d || depth > 3) return [];
      const init = ts.isVariableDeclaration(d) && d.initializer ? unwrap(d.initializer) : null;
      const memo = !!init && ts.isCallExpression(init) && row(init.expression)?.state === "memo";
      const f = memo ? (init.arguments[0] ? functionOf(init.arguments[0], none) : null) : functionOf(callee, none);
      const body = f && !isAsync(f) ? (f as TypeScript.FunctionLikeDeclaration).body! : null;
      // `() => () => query()` only makes a function.
      const through = body && !ts.isFunctionLike(unwrap(body as TypeScript.Expression)) ? readsIn(body, depth + 1) : [];
      // Two memos of one signal can differ (`selection().id`, `selection().filter`), so a memo also stands for itself.
      return memo ? [`memo ${d.pos}`, ...through] : through;
    };
    /**
     * What a node reads that re-runs a tracked effect: a call, or a store or props field. The keys name the state, so
     * `hasQuery()` and `query()` meet.
     */
    const readsOf = (n: Node, depth = 0): string[] => {
      if (ts.isCallExpression(n)) return readsOfCall(n.expression, depth);
      if (!ts.isPropertyAccessExpression(n)) return [];
      let base: TypeScript.Expression = n;
      while (ts.isPropertyAccessExpression(base)) base = unwrap(base.expression);
      if (!ts.isIdentifier(base)) return [];
      const d = declarationOf(base);
      return pair(base)?.role === "getter" || (d && ts.isParameter(d) && !within(d, entry)) ? [`${d?.pos} ${n.getText()}`] : [];
    };
    /** Every read in a piece of code, without the functions it only makes. */
    const readsIn = (root: Node, depth = 0): string[] => {
      const keys: string[] = [];
      some(root, (n) => (keys.push(...readsOf(n, depth)), false), false);
      return keys;
    };
    const reactive = (n: Node) => readsOf(n).length > 0;
    /** What re-runs this work: the reads of the effect, or of the source `on` was given. Read again later, the same state still differs between runs. */
    const read = new Set(trigger.reads ? readsIn(entry) : []);
    if (trigger.source) {
      // `on(query, …)` and `on([query, page], …)` name what they read without a call.
      const source = unwrap(trigger.source as TypeScript.Expression);
      const named = (ts.isArrayLiteralExpression(source) ? [...source.elements] : [source]).map(unwrap);
      for (const e of named) for (const key of isFn(e) ? readsIn(e) : readsOfCall(e, 0)) read.add(key);
    }
    /** The parts of the trigger an expression is made from: the state it reads, the names it was given. */
    const partsOf = (root: Node, env: Env): Set<string> => {
      const parts = new Set<string>();
      const add = (more: Iterable<string>) => { for (const x of more) parts.add(x); };
      (function v(n: Node, tracked: boolean): void {
        if (n !== root && ts.isFunctionLike(n)) tracked = false;
        const reads = readsOf(n);
        if (reads.some((key) => tracked || read.has(key))) return add(reads);
        if (ts.isPropertyAccessExpression(n)) return trigger.paths.includes(n.getText()) ? add([n.getText()]) : v(n.expression, tracked);
        if (ts.isCallExpression(n) && row(n.expression)?.reruns === "never") return;
        if (ts.isPropertyAssignment(n)) return v(n.initializer, tracked);
        if (ts.isIdentifier(n)) {
          const d = declarationOf(n);
          return d ? add(env.carries.get(d) ?? element(d, env)) : undefined;
        }
        ts.forEachChild(n, (c) => v(c, tracked));
      })(root, trigger.reads && env.tracked);
      return parts;
    };
    /** Whether an expression holds something the trigger decides. */
    const carries = (root: Node, env: Env) => partsOf(root, env).size > 0;
    const carry = (d: Node, parts: Set<string>, env: Env) => void (parts.size && env.carries.set(d, new Set([...(env.carries.get(d) ?? []), ...parts])));
    /** The parts of the trigger that each request sent so far holds. */
    const askedFor: Set<string>[] = [];
    /** Names that hold a place found earlier, or what was selected when an answer came: neither belongs to this run for good. */
    const loose = new Set<Node>();
    const isLoose = (root: Node, late: boolean) =>
      some(root, (n) => isLookup(n) || (ts.isIdentifier(n) && loose.has(declarationOf(n)!)) || (late && (trigger.reads || !!trigger.source) && reactive(n)));
    const looking = new Set<Node>();
    /** An item of a list the trigger decides: `for (const f of files())`, `files().map((f) => …)`. */
    const element = (d: Node, env: Env): Set<string> => {
      const no = new Set<string>();
      if (looking.has(d)) return no;
      looking.add(d);
      try {
        const owner = d.parent;
        if (ts.isVariableDeclaration(d) && ts.isForOfStatement(owner.parent)) return partsOf(owner.parent.expression, env);
        return ts.isParameter(d) && ts.isCallExpression(owner.parent) && ts.isPropertyAccessExpression(owner.parent.expression) && owner.parent.arguments[0] === owner && LIST.has(owner.parent.expression.name.text)
          ? partsOf(owner.parent.expression.expression, env)
          : no;
      } finally {
        looking.delete(d);
      }
    };

    // ---- What a test proves.
    /** A value that outlives the run and changes: what the run compares its own copy with. */
    const outlives = (e: TypeScript.Expression, env: Env) =>
      some(e, (n) => {
        if (ts.isCallExpression(n)) return pair(n.expression)?.role === "getter" || !!functionOf(n.expression, env) || reactive(n);
        if (!ts.isIdentifier(n) && !ts.isPropertyAccessExpression(n)) return false;
        if (ts.isPropertyAccessExpression(n) && reactive(n)) return true;
        const slot = readSlot(n);
        // A ref's `current` holds what the last render or run put there.
        if (ts.isPropertyAccessExpression(n) && n.name.text === "current") {
          const ref = ts.isIdentifier(n.expression) ? declarationOf(n.expression) : null;
          return ref ? !local(ref, env) : n.expression.kind === ts.SyntaxKind.ThisKeyword || ts.isPropertyAccessExpression(n.expression);
        }
        const name = nameOf(n);
        const d = name && declarationOf(name);
        // A counter the component keeps (`let run = 0`) is written only by its own closures.
        if (ts.isIdentifier(n) && d) return !local(d, env) && ((ts.isVariableDeclaration(d) && d.getSourceFile() === source && !(d.parent.flags & ts.NodeFlags.Const)) || (!!slot && kit.isWritten(slot.key)));
        return !!slot && kit.isWritten(slot.key);
      }, false);
    /** Whether every name in an expression belongs to this run. */
    const own = (e: TypeScript.Expression, env: Env) => {
      let names = 0;
      let all = true;
      (function v(n: Node): void {
        // A value in an effect's list is the one its render held (`[props.id]`).
        if (ts.isPropertyAccessExpression(n)) return !trigger.source && trigger.paths.includes(n.getText()) ? void names++ : v(n.expression);
        if (ts.isCallExpression(n)) all = false;
        if (n.kind === ts.SyntaxKind.ThisKeyword) all = false;
        if (ts.isIdentifier(n)) {
          names++;
          const d = declarationOf(n);
          if (!d || !(local(d, env) || trigger.names.includes(d))) all = false;
        }
        ts.forEachChild(n, v);
      })(e);
      return all && names > 0;
    };
    /** A value the run puts in a variable outside it, for the next run to use. */
    const leftOutside = (value: Node, env: Env) => {
      const p = value.parent;
      if (!ts.isBinaryExpression(p) || p.right !== value || p.operatorToken.kind !== ts.SyntaxKind.EqualsToken) return false;
      let root: TypeScript.Expression = p.left;
      while (ts.isPropertyAccessExpression(root)) root = root.expression;
      const to = ts.isIdentifier(root) ? declarationOf(root) : null;
      return root.kind === ts.SyntaxKind.ThisKeyword || (!!to && !local(to, env));
    };
    /** Whether the next run aborts a signal. A timeout does not, and neither does a controller that only this run holds. */
    const superseded = (signal: TypeScript.Expression, env: Env, depth = 0): boolean => {
      const e = unwrap(signal);
      if (depth > 5) return true;
      if (ts.isPropertyAccessExpression(e)) return e.name.text !== "signal" || superseded(e.expression, env, depth + 1);
      if (ts.isCallExpression(e)) {
        const name = e.expression.getText();
        if (name === "AbortSignal.timeout") return false;
        const list = name === "AbortSignal.any" && e.arguments[0] ? unwrap(e.arguments[0]) : null;
        return !list || !ts.isArrayLiteralExpression(list) || list.elements.some((x) => superseded(x, env, depth + 1));
      }
      const d = ts.isIdentifier(e) ? declarationOf(e) : null;
      if (!d) return true;
      const handed = env.handed.get(d);
      if (handed) return handed === e || superseded(handed, env, depth + 1);
      if (!ts.isVariableDeclaration(d) || !d.initializer || !local(d, env)) return true;
      const made = unwrap(d.initializer);
      if (!ts.isNewExpression(made) || made.expression.getText() !== "AbortController") return superseded(made, env, depth + 1);
      return (
        leftOutside(made, env) ||
        some(env.stack.find((f) => within(d, f))!, (n) => {
          if (!ts.isIdentifier(n) || n === d.name || declarationOf(n) !== d) return false;
          if (leftOutside(n, env) || (ts.isCallExpression(n.parent) && n.parent.expression !== n)) return true;
          const at = n.parent;
          if (!ts.isPropertyAccessExpression(at) || at.name.text !== "abort") return false;
          const f = ts.findAncestor(n, ts.isFunctionLike);
          return isCleanup(f, entry, !!trigger.returnsCleanup) || (!!f && leftOutside(f, env));
        })
      );
    };
    /**
     * A flag of the run (`let live = true`, `const run = { live: true }`) that its cleanup turns over, or a function it
     * leaves outside for the next run to call (`cancel = () => (live = false)`): the value it starts with means the run is current.
     */
    const liveValue = (e: TypeScript.Expression, env: Env): boolean | null => {
      const field = ts.isPropertyAccessExpression(e) ? e.name.text : null;
      const id = ts.isPropertyAccessExpression(e) ? e.expression : e;
      const d = ts.isIdentifier(id) ? declarationOf(id) : null;
      if (!d || !ts.isVariableDeclaration(d) || !d.initializer || !local(d, env)) return null;
      const made = unwrap(d.initializer);
      const first = field === null ? made : ts.isObjectLiteralExpression(made) ? made.properties.find((p): p is TypeScript.PropertyAssignment => ts.isPropertyAssignment(p) && p.name.getText() === field)?.initializer : undefined;
      const start = first?.kind === ts.SyntaxKind.TrueKeyword ? true : first?.kind === ts.SyntaxKind.FalseKeyword ? false : null;
      if (start === null) return null;
      const isFlag = (x: TypeScript.Expression) => {
        const name = field === null ? x : ts.isPropertyAccessExpression(x) && x.name.text === field ? x.expression : null;
        return !!name && ts.isIdentifier(name) && declarationOf(name) === d;
      };
      const turned = some(entry, (n) => {
        if (!ts.isBinaryExpression(n) || n.operatorToken.kind !== ts.SyntaxKind.EqualsToken || !isFlag(n.left)) return false;
        const f = ts.findAncestor(n, ts.isFunctionLike);
        return n.right.kind === (start ? ts.SyntaxKind.FalseKeyword : ts.SyntaxKind.TrueKeyword) && (isCleanup(f, entry, !!trigger.returnsCleanup) || (!!f && leftOutside(f, env)));
      });
      return turned ? start : null;
    };
    const isAbortTest = (e: TypeScript.Expression) => ts.isBinaryExpression(e) && [e.left, e.right].some((x) => ts.isStringLiteral(x) && x.text === "AbortError");
    const proves = (cond: TypeScript.Expression, value: boolean, env: Env, depth = 0): boolean => {
      const e = unwrap(cond);
      if (ts.isPrefixUnaryExpression(e) && e.operator === ts.SyntaxKind.ExclamationToken) return proves(e.operand, !value, env, depth);
      if (ts.isBinaryExpression(e)) {
        const op = e.operatorToken.kind;
        // `e instanceof Error && e.name === "AbortError"`: false for any other failure.
        if (op === ts.SyntaxKind.AmpersandAmpersandToken && !value) return isAbortTest(e.right) && proves(e.right, false, env, depth);
        if (op === ts.SyntaxKind.AmpersandAmpersandToken) return proves(e.left, true, env, depth) || proves(e.right, true, env, depth);
        if (op === ts.SyntaxKind.BarBarToken) return !value && (proves(e.left, false, env, depth) || proves(e.right, false, env, depth));
        const eq = op === ts.SyntaxKind.EqualsEqualsEqualsToken || op === ts.SyntaxKind.EqualsEqualsToken;
        if (!eq && op !== ts.SyntaxKind.ExclamationEqualsEqualsToken && op !== ts.SyntaxKind.ExclamationEqualsToken) return false;
        // An aborted request rejects with this name: any other failure is the current run's.
        if (isAbortTest(e)) return value !== eq;
        return value === eq && ((own(e.left, env) && outlives(e.right, env)) || (own(e.right, env) && outlives(e.left, env)));
      }
      if (ts.isPropertyAccessExpression(e) && e.name.text === "aborted") return !value && superseded(e.expression, env);
      if (ts.isCallExpression(e) && depth < 3) {
        const f = functionOf(e.expression, env);
        const test = f && !isAsync(f) ? returned(f) : null;
        return !!f && !!test && proves(test, value, { ...env, stack: [...env.stack, f] }, depth + 1);
      }
      const live = liveValue(e, env);
      return live !== null && live === value;
    };
    const assume = (cond: TypeScript.Expression, value: boolean, path: Path, env: Env): Path => {
      if (path.current || !proves(cond, value, env)) return path;
      if (path.late) checks.add(env.stack.at(-1)!);
      return { ...path, current: true };
    };

    // ---- What a write puts there.
    const constant = (e: TypeScript.Expression | undefined): boolean => {
      if (!e) return true;
      e = unwrap(e);
      if (ts.isLiteralExpression(e) || [ts.SyntaxKind.TrueKeyword, ts.SyntaxKind.FalseKeyword, ts.SyntaxKind.NullKeyword].includes(e.kind) || (ts.isIdentifier(e) && e.text === "undefined")) return true;
      if (ts.isPrefixUnaryExpression(e)) return constant(e.operand);
      if (ts.isConditionalExpression(e)) return constant(e.condition) && constant(e.whenTrue) && constant(e.whenFalse);
      if (ts.isArrayLiteralExpression(e)) return e.elements.every(constant);
      if (ts.isObjectLiteralExpression(e)) return e.properties.every((p) => ts.isPropertyAssignment(p) && constant(p.initializer));
      if (ts.isNewExpression(e)) return !e.arguments?.length;
      // `(n) => n + 1`: a change to whatever is there, which holds nothing of this run.
      if (isFn(e)) return !some(e, (n) => ts.isIdentifier(n) && !!declarationOf(n) && !within(declarationOf(n)!, e));
      return false;
    };
    /** Whether a lookup finds one item by the value this run asked for: `(r) => r.id === key`. */
    const matchesOwn = (f: Fn, env: Env, at: Node): boolean => {
      const item = f.parameters[0];
      const ofItem = (x: Node) => some(x, (n) => ts.isIdentifier(n) && !!item && !!declarationOf(n) && within(declarationOf(n)!, item));
      const test = (e: TypeScript.Expression | null): boolean => {
        e = e && unwrap(e);
        if (!e || !ts.isBinaryExpression(e)) return false;
        const op = e.operatorToken.kind;
        if (op === ts.SyntaxKind.AmpersandAmpersandToken) return test(e.left) || test(e.right);
        if (op !== ts.SyntaxKind.EqualsEqualsEqualsToken && op !== ts.SyntaxKind.EqualsEqualsToken) return false;
        return (ofItem(e.left) && !ofItem(e.right) && ownKey(e.right, env, at)) || (ofItem(e.right) && !ofItem(e.left) && ownKey(e.left, env, at));
      };
      return test(returned(f));
    };
    /** Whether a name was set in the same step as the write `at`: a list can change order across a wait. */
    const sameStep = (d: Node, at: Node) => {
      if (within(d, at)) return true;
      const f = ts.findAncestor(d, ts.isFunctionLike);
      let to = ts.findAncestor(at, ts.isFunctionLike);
      // `batch(() => …)` runs its function at once.
      while (to && to !== f && ts.isCallExpression(to.parent) && row(to.parent.expression)?.model === "calls-back") to = ts.findAncestor(to.parent, ts.isFunctionLike);
      return !!f && f === to && !some(f, (n) => ts.isAwaitExpression(n) && n.end > d.end && n.pos < at.end, false);
    };
    /**
     * Whether a key, an index or a found row belongs to this run at the write `at`. The key holds all that one request
     * asked for: under `page` alone, two filters of one page still share an entry.
     */
    const ownKey = (e: TypeScript.Expression, env: Env, at: Node): boolean => {
      e = unwrap(e);
      const f = functionOf(e, env);
      if (f) return matchesOwn(f, env, at);
      if (isLookup(e)) return ownKey(e.arguments[0], env, at);
      const d = ts.isIdentifier(e) ? declarationOf(e) : null;
      const made = d && ts.isVariableDeclaration(d) && d.initializer && d.parent.flags & ts.NodeFlags.Const ? unwrap(d.initializer) : null;
      if (made && (isLookup(made) || ts.isElementAccessExpression(made) || ts.isPropertyAccessExpression(made)) && sameStep(d!, at) && (isLookup(made) ? ownKey(made, env, at) : ownPlace(made, env, at))) return true;
      const parts = partsOf(e, env);
      return parts.size > 0 && askedFor.some((asked) => [...asked].every((x) => parts.has(x))) && !isLoose(e, true);
    };
    /** Whether a place in the state lies in an entry of this run: `rows[at].text`, or a field of the row a `find` gave. */
    const ownPlace = (e: TypeScript.Expression, env: Env, at: Node): boolean => {
      for (e = unwrap(e); ts.isPropertyAccessExpression(e) || ts.isElementAccessExpression(e); e = unwrap(e.expression)) if (ts.isElementAccessExpression(e) && ownKey(e.argumentExpression, env, at)) return true;
      if (isLookup(e)) return ownKey(e, env, at);
      const d = ts.isIdentifier(e) ? declarationOf(e) : null;
      return !!d && ts.isVariableDeclaration(d) && !!d.initializer && some(d.initializer, (n) => isLookup(n) || ts.isElementAccessExpression(n)) && ownKey(e as TypeScript.Expression, env, at);
    };
    /** An updater that tests what is there, sets one entry of a collection, or adds to it: other runs' entries stay. */
    const keyed = (args: readonly TypeScript.Expression[], env: Env, at: Node): boolean => {
      if (args.length > 1) return !ts.isStringLiteralLike(unwrap(args[0])) || args.slice(1, -1).some((a) => ownKey(a, env, at));
      let e = args[0] && unwrap(args[0]);
      // `produce((state) => …)` makes the updater.
      if (e && ts.isCallExpression(e) && e.arguments.length === 1) e = unwrap(e.arguments[0]);
      if (!e || !isFn(e)) return false;
      // It tests what is there before it changes it.
      const old = e.parameters[0];
      const isOld = (x: TypeScript.Expression) => !!old && ts.isIdentifier(unwrap(x)) && declarationOf(unwrap(x)) === old;
      /** Made from what is there: the old value, a part of it, or a copy. */
      const fromOld = (x: Node, depth = 0): boolean =>
        some(x, (n) => {
          const d = ts.isIdentifier(n) ? declarationOf(n) : null;
          return !!d && !!old && (d === old || within(d, old) || (depth < 3 && ts.isVariableDeclaration(d) && within(d, e) && !!d.initializer && fromOld(d.initializer, depth + 1)));
        });
      /** Holds something this run brought: its answer, or its key. */
      const fromRun = (x: Node, depth = 0): boolean =>
        some(x, (n) => {
          const d = ts.isIdentifier(n) ? declarationOf(n) : null;
          if (!d || !local(d, env)) return false;
          return !within(d, e) || (depth < 3 && ts.isVariableDeclaration(d) && !!d.initializer && fromRun(d.initializer, depth + 1));
        });
      /** `rows[i] = …`, `rows[i].text = …`, `state.total = …`: whether the place it sets is this run's own. */
      const entry = (n: Node): { own: boolean } | null => {
        if (!ts.isBinaryExpression(n) || n.operatorToken.kind !== ts.SyntaxKind.EqualsToken) return null;
        let base = unwrap(n.left);
        let indexed = false;
        for (; ts.isPropertyAccessExpression(base) || ts.isElementAccessExpression(base); base = unwrap(base.expression)) indexed ||= ts.isElementAccessExpression(base);
        if (base === unwrap(n.left) || !fromOld(base)) return null;
        if (ownPlace(n.left, env, at)) return { own: true };
        return indexed || fromRun(n.right) ? { own: false } : null;
      };
      // `rows[i] = answer`: every run writes the same entries, whatever else it adds.
      if (some(e, (n) => (entry(n) || { own: true }).own === false)) return false;
      return some(e, (n) => {
        if (entry(n)) return true;
        if (ts.isBinaryExpression(n) && [ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(n.operatorToken.kind) && (isOld(n.left) || isOld(n.right))) return true;
        if (ts.isComputedPropertyName(n)) return true;
        if (ts.isSpreadElement(n)) return ts.isArrayLiteralExpression(n.parent) && fromOld(n.expression);
        return ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) && ["map", "filter", "set", "add", "push"].includes(n.expression.name.text) && fromOld(n.expression.expression);
      });
    };
    /** Whether a value is made from what a `catch` caught. */
    const fromError = (e: Node, depth = 0): boolean =>
      some(e, (n) => {
        const d = ts.isIdentifier(n) ? declarationOf(n) : null;
        if (!d) return false;
        if (ts.isVariableDeclaration(d)) return ts.isCatchClause(d.parent) || (depth < 3 && !!d.initializer && fromError(d.initializer, depth + 1));
        const at = ts.isParameter(d) && ts.isCallExpression(d.parent.parent) ? d.parent.parent : null;
        const method = at && ts.isPropertyAccessExpression(at.expression) ? at.expression.name.text : null;
        const arg = at ? at.arguments.indexOf(d.parent as unknown as TypeScript.Expression) : -1;
        return (method === "catch" && arg === 0) || (method === "then" && arg === 1);
      });
    const write = (node: Node, slot: Slot, args: readonly TypeScript.Expression[] | null, path: Path, env: Env) => {
      if (!path.late || path.current || hits.has(node)) return;
      if (args && (constant(args.at(-1)) || keyed(args, env, node))) return;
      hits.set(node, { node, slot, frame: env.stack.at(-1)!, error: !!args && fromError(args.at(-1)!) });
    };

    // ---- Expressions.
    /** `settled`: the paths once the value is awaited. `waited`: they already include that wait. */
    type Value = { now: Path[]; settled: Path[]; waited?: boolean };
    const settle = (p: Path): Path => ({ ...p, current: p.aborts, aborts: false, response: p.aborts });
    const wait = (v: Value) => (v.waited ? v.settled : v.settled.map(settle));
    /** A wait that failed: an aborted run gets here too. */
    const failed = (p: Path): Path => ({ ...p, current: false, aborts: false, response: false });
    /** The paths once a returned promise settles; its caller waits for it. */
    const handedBack = (e: TypeScript.Expression, v: Value) => {
      const promise = kit.promise(e);
      return promise === false ? v.now : promise ? wait(v) : v.settled;
    };
    /** The paths once every request sent since `before` settles. */
    const answered = (paths: Path[], before: { asked: number; signalled: number }) =>
      asked > before.asked ? paths.map((p) => ({ ...p, late: true, aborts: asked - before.asked === signalled - before.signalled })) : paths;
    const both = (paths: Path[]): Value => ({ now: paths, settled: paths });
    const each = (paths: Path[], f: (p: Path) => Value): Value => {
      const all = paths.map(f);
      return { now: all.flatMap((v) => v.now), settled: all.flatMap((v) => (v.waited ? v.settled : all.some((x) => x.waited) ? wait(v) : v.settled)), waited: all.some((x) => x.waited) };
    };
    const takesSignal = (args: readonly TypeScript.Expression[], env: Env) =>
      args.some((a) =>
        some(a, (n) => {
          if (ts.isPropertyAssignment(n)) return n.name.getText() === "signal" && superseded(n.initializer, env);
          if (ts.isPropertyAccessExpression(n)) return n.name.text === "signal" && superseded(n, env);
          return ts.isIdentifier(n) && n.text === "signal" && !ts.isPropertyAssignment(n.parent) && !ts.isPropertyAccessExpression(n.parent) && superseded(n, env);
        }, false),
      );
    /** Run a function's body from a path. Null when it is too deep, already running, or refuses to overlap. */
    const enter = (f: Fn, path: Path, env: Env, args: readonly TypeScript.Expression[] = [], callback = false, later = false) => {
      if (env.stack.length > MAX_DEPTH || running.has(f) || (!path.late && refusesOverlap(f))) return null;
      const inner: Env = { carries: new Map(env.carries), handed: new Map(env.handed), stack: callback ? [...env.stack.slice(0, -1), env.stack.at(-1)!] : [...env.stack, f], tracked: env.tracked && !later };
      f.parameters.forEach((p, i) => {
        const arg = args[i] ?? p.initializer;
        if (!arg) return;
        inner.handed.set(p, arg);
        const parts = partsOf(arg, env);
        for (const n of names(p)) carry(n, parts, inner);
        if (isLoose(arg, path.late)) for (const n of names(p)) loose.add(n);
      });
      running.add(f);
      const ends = flowThrough<Path>(ts, f, path, {
        key: (p) => `${p.late}${p.current}${p.aborts}${p.response}`,
        effects: (n, p, reject) => {
          const v = evaluate(n, p, inner, reject);
          const back = ts.isReturnStatement(n.parent) || n === (f as TypeScript.FunctionLikeDeclaration).body;
          return back && (callback || isAsync(f)) ? handedBack(n as TypeScript.Expression, v) : v.now;
        },
        suspend: settle,
        assume: (cond, value, p) => assume(cond, value, p, inner),
      });
      running.delete(f);
      return ends;
    };
    const running = new Set<Fn>();
    const call = (n: TypeScript.CallExpression, from: Path, env: Env, reject: Reject<Path>): Value => {
      const c = unwrap(n.expression);
      const method = ts.isPropertyAccessExpression(c) ? c.name.text : "";
      if (ts.isPropertyAccessExpression(c) && ["then", "catch", "finally"].includes(method)) {
        const base = evaluate(c.expression, from, env, reject);
        const answers = wait(base);
        const after: Path[] = method === "then" ? [] : [...answers];
        for (const [i, arg] of n.arguments.entries()) {
          const starts = method === "then" && i === 0 ? answers : answers.map(failed);
          const slot = pair(arg);
          if (slot?.role === "setter") for (const p of starts) write(arg, slot.slot, null, p, env);
          const f = slot ? null : functionOf(arg, env);
          for (const p of starts) {
            const ends = f && enter(f, p, env, [], true, true);
            after.push(...(ends ? [...ends.normal, ...ends.exits] : [p]));
          }
        }
        return { now: base.now, settled: after, waited: true };
      }
      const setter = pair(c);
      const callee = setter || (ts.isPropertyAccessExpression(c) && pair(c)) ? null : functionOf(c, env);
      const before = { asked, signalled };
      // Arguments run first: `setX(await load())` writes after the wait.
      let paths = ts.isPropertyAccessExpression(c) ? evaluate(c.expression, from, env, reject).now : [from];
      for (const arg of n.arguments) if (!functionOf(arg, env)) paths = paths.flatMap((p) => evaluate(arg, p, env, reject).now);
      if (setter?.role === "setter") {
        for (const p of paths) write(n, setter.slot, n.arguments, p, env);
        return both(paths);
      }
      // `url.searchParams.set("q", q())` puts the trigger in a value the run made.
      if (!callee && method && n.arguments.some((a) => carries(a, env))) {
        let root: TypeScript.Expression = c;
        while (ts.isPropertyAccessExpression(root)) root = unwrap(root.expression);
        const d = ts.isIdentifier(root) ? declarationOf(root) : null;
        if (d && ts.isVariableDeclaration(d) && local(d, env)) for (const a of n.arguments) carry(d, partsOf(a, env), env);
      }
      if (reject.inTry) paths.forEach(reject);
      if (callee) {
        return each(paths, (p) => {
          const before = { asked, signalled };
          const ends = enter(callee, p, env, n.arguments);
          if (!ends) return both([p]);
          const out = [...ends.normal, ...ends.exits];
          const thrown = [...ends.throws, ...ends.rejected];
          if (isAsync(callee)) {
            failures.set(n, thrown);
            return { now: [p], settled: out, waited: true };
          }
          thrown.forEach(reject);
          // It hands back the promise of what it asked for.
          return { now: out, settled: answered(out, before) };
        });
      }
      // Code outside this file runs a function it is given once, now or later (`batch`, `setTimeout`), or for each
      // item of a list. One that takes a value from it is a subscription: its events start it, not the trigger.
      const known = row(c);
      if (!known?.cleanup) {
        for (const arg of n.arguments) {
          const f = functionOf(arg, env);
          if (f && (!f.parameters.length || element(f.parameters[0], env).size)) for (const p of paths) enter(f, p, env, [], isFn(unwrap(arg)), TIMER.has(nameOf(c)?.text ?? ""));
        }
      }
      // `Promise.all([…])` asks nothing itself: it settles as the requests in it do.
      const passes = known?.model === "passes-through" || PROMISE.test(c.getText());
      if (!passes && n.arguments.some((a) => carries(a, env))) {
        asked++;
        // `String(key)` and `produce(…)` ask nothing.
        if (kit.promise(n) !== false) askedFor.push(new Set(n.arguments.flatMap((a) => [...partsOf(a, env)])));
        if (takesSignal(n.arguments, env)) signalled++;
      }
      const settled = answered(paths, before);
      return { now: paths, settled: BODY.has(method) && !n.arguments.length ? settled.map((p) => ({ ...p, aborts: p.response })) : settled };
    };
    const failures = new Map<Node, Path[]>();
    /** A promise kept in a name, and how it settles. */
    const promises = new Map<Node, Path[]>();
    const evaluate = (n: Node, from: Path, env: Env, reject: Reject<Path>): Value => {
      if (ts.isFunctionLike(n)) return both([from]);
      if (ts.isAwaitExpression(n)) {
        const inner = unwrap(n.expression);
        const value = evaluate(inner, from, env, reject);
        const out = wait(value);
        [...out.map(failed), ...(failures.get(inner) ?? [])].forEach(reject);
        return both(out);
      }
      if (ts.isCallExpression(n)) {
        // `(async () => { … })()` is part of the function around it.
        const target = unwrap(n.expression);
        if (isFn(target)) {
          const ends = enter(target, from, env, n.arguments, true);
          const out = ends ? [...ends.normal, ...ends.exits] : [from];
          if (ends) failures.set(n, [...ends.throws, ...ends.rejected]);
          return isAsync(target) ? { now: [from], settled: out, waited: true } : both(out);
        }
        return call(n, from, env, reject);
      }
      if (ts.isBinaryExpression(n)) {
        const op = n.operatorToken.kind;
        if (op === ts.SyntaxKind.AmpersandAmpersandToken || op === ts.SyntaxKind.BarBarToken || op === ts.SyntaxKind.QuestionQuestionToken) {
          const and = op === ts.SyntaxKind.AmpersandAmpersandToken;
          const logic = op !== ts.SyntaxKind.QuestionQuestionToken;
          return each(evaluate(n.left, from, env, reject).now, (p) => {
            const right = evaluate(n.right, logic ? assume(n.left, and, p, env) : p, env, reject);
            const skipped = logic ? assume(n.left, !and, p, env) : p;
            return { now: [skipped, ...right.now], settled: [skipped, ...wait(right)], waited: true };
          });
        }
        if (op === ts.SyntaxKind.EqualsToken && ts.isIdentifier(n.left)) {
          const d = declarationOf(n.left);
          if (d) return keep([d], n.right, from, env, reject);
        }
      }
      if (ts.isConditionalExpression(n)) {
        return each(evaluate(n.condition, from, env, reject).now, (p) => {
          const yes = evaluate(n.whenTrue, assume(n.condition, true, p, env), env, reject);
          const no = evaluate(n.whenFalse, assume(n.condition, false, p, env), env, reject);
          return { now: [...yes.now, ...no.now], settled: [...wait(yes), ...wait(no)], waited: true };
        });
      }
      if (ts.isVariableDeclaration(n)) return n.initializer ? keep(names(n), n.initializer, from, env, reject) : both([from]);
      if (ts.isIdentifier(n)) {
        const d = promises.size ? declarationOf(n) : null;
        const kept = d && promises.get(d);
        return kept ? { now: [from], settled: kept.map((p) => ({ ...p, late: p.late || from.late })), waited: true } : both([from]);
      }
      let now = [from];
      let last: Value | null = null;
      ts.forEachChild(n, (child) => {
        const value = each(now, (p) => evaluate(child, p, env, reject));
        now = value.now;
        last = value;
      });
      // Parentheses, casts and `void` hand their value on; anything else is no promise.
      const hands = ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isNonNullExpression(n) || ts.isReturnStatement(n);
      return hands && last ? { ...(last as Value), now } : { now, settled: now };
    };
    const names = (d: TypeScript.VariableDeclaration | TypeScript.ParameterDeclaration): Node[] => [d, ...bindingIdentifiers(ts, d.name).map((id) => id.parent)];
    const keep = (to: Node[], value: TypeScript.Expression, from: Path, env: Env, reject: Reject<Path>): Value => {
      const v = evaluate(value, from, env, reject);
      if (!ts.isAwaitExpression(unwrap(value))) {
        const parts = partsOf(value, env);
        for (const d of to) carry(d, parts, env);
        if (isLoose(value, from.late)) for (const d of to) loose.add(d);
        if (v.settled.some((p) => p.late) && !v.now.some((p) => p.late)) promises.set(to[0], wait(v));
      }
      return both(v.now);
    };
    /** `if (busy()) return; setBusy(true); await …`: a second run never starts while one is out. */
    const refusesOverlap = (f: Fn): boolean => {
      const body = (f as TypeScript.FunctionLikeDeclaration).body;
      if (!body || !ts.isBlock(body)) return false;
      const tested = new Set<string>();
      const clear = (e: TypeScript.Expression) => {
        e = unwrap(e);
        if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.BarBarToken) {
          clear(e.left);
          clear(e.right);
        } else {
          const slot = readSlot(e);
          if (slot) tested.add(slot.key);
        }
      };
      let answer: boolean | null = null;
      const visit = (n: Node) => {
        if (answer !== null || ts.isFunctionLike(n)) return;
        if (ts.isIfStatement(n) && kit.exits(n.thenStatement)) clear(n.expression);
        ts.forEachChild(n, visit);
        if (answer !== null) return;
        if (kit.writesOf(n).some((w) => !w.empty && [...tested].some((k) => k === w.key || k.startsWith(`${w.key}.`)))) answer = true;
        else if (ts.isAwaitExpression(n) || (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) && n.expression.name.text === "then")) answer = false;
      };
      ts.forEachChild(body, visit);
      return answer === true;
    };

    enter(entry, { late: false, current: false, aborts: false, response: false }, { carries: new Map(trigger.names.map((d) => [d, new Set([`name ${d.pos}`])])), handed: new Map(), stack: [], tracked: true });
    for (const h of hits.values()) {
      // The error of one action is not an answer, unless the function checks its other writes and missed this one.
      if (h.error && !checks.has(h.frame)) continue;
      const writer = kit.writer(h.node);
      const key = `${h.slot.key}\n${h.frame.pos}`;
      let hit = found.get(key);
      if (!hit) found.set(key, (hit = { file, slot: h.slot.name, ...(h.slot.home === file ? {} : { home: h.slot.home }), writer, lines: [], runs: [], checked: false }));
      hit.lines = [...new Set([...hit.lines, kit.line(h.node)])].sort((a, b) => a - b);
      if (!hit.runs.some((r) => r.line === label.line)) hit.runs.push(label);
      if (checks.has(h.frame)) hit.checked = true;
    }
  };

  (function visit(n: Node) {
    if (ts.isCallExpression(n) && n.arguments[0]) {
      const reruns = row(n.expression)?.reruns;
      const label = { name: (nameOf(n.expression) ?? n.expression).getText(), line: kit.line(n) };
      const first = unwrap(n.arguments[0]);
      if (reruns === "Argument[1]") {
        const f = functionOf(first, none);
        const deps = n.arguments[1] && unwrap(n.arguments[1]);
        // With no list it runs after every render, and with an empty one once: no value starts it.
        if (f && deps && ts.isArrayLiteralExpression(deps)) {
          // A function from a `useCallback` changes with its own list: `[load]` stands for what `load` lists.
          const values = [...deps.elements];
          for (let i = 0; i < values.length && i < 50; i++) {
            const d = ts.isIdentifier(values[i]) ? declarationOf(values[i]) : null;
            const made = d && ts.isVariableDeclaration(d) && d.initializer ? unwrap(d.initializer) : null;
            const list = made && ts.isCallExpression(made) && row(made.expression)?.model === "wraps" && made.arguments[1] ? unwrap(made.arguments[1]) : null;
            if (list && ts.isArrayLiteralExpression(list)) values.push(...list.elements);
          }
          const names = values.flatMap((e) => (ts.isIdentifier(e) ? (declarationOf(e) ?? []) : []));
          walk(f, { names, paths: values.filter((e) => ts.isPropertyAccessExpression(e)).map((e) => e.getText()), reads: false, returnsCleanup: true }, label);
        }
      } else if (reruns === "reads") {
        // `on(source, (value) => …)`: only the source re-runs it, and hands its value over.
        const wrapped = ts.isCallExpression(first) && first.arguments[1] && row(first.expression)?.flows?.some((x) => x === "Argument[0].ReturnValue -> Argument[1].Parameter[0]");
        const f = wrapped ? functionOf(first.arguments[1], none) : functionOf(first, none);
        if (f && !wrapped) walk(f, { names: [], paths: [], reads: true }, label);
        else if (f) walk(f, { names: f.parameters.slice(0, 1).flatMap((p) => [p, ...bindingIdentifiers(ts, p.name).map((id) => id.parent)]), paths: [], reads: false, source: (first as TypeScript.CallExpression).arguments[0] }, label);
      }
    }
    if (ts.isJsxAttribute(n) && CHOICE.test(n.name.getText()) && n.initializer && ts.isJsxExpression(n.initializer) && n.initializer.expression) {
      const f = functionOf(n.initializer.expression, none);
      if (f?.parameters.length) walk(f, { names: f.parameters.flatMap((p) => [p, ...bindingIdentifiers(ts, p.name).map((id) => id.parent)]), paths: [], reads: false }, { name: `<${n.name.getText()}>`, line: kit.line(n) });
    }
    ts.forEachChild(n, visit);
  })(source);
  return [...found.values()];
}
