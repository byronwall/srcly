import type * as TypeScript from "typescript";
import type { Code, Fn, Node } from "./code";
import type { Event, Modifier, eventRules } from "./rules";

type Guard = { node: Node; not: boolean; caseKey?: string };
/** `via`: the call on the way that says what is asked for, `go({ code })`, when the write itself is `location = next`. */
export type Effect = { target: string; value: string; via: string | null; guards: Guard[]; node: Node };

const MAX_EFFECTS = 500;
const MAX_VISITS = 1500;
const MAX_DEPTH = 7;
/** Functions one call can be (a prop passed at many places) that are followed. */
const MAX_TARGETS = 12;
/** Calls that leave the code, by the browser's and the routers' names. */
const OUTSIDE = new Set(["fetch", "open", "write", "writeText", "navigate", "pushState", "replaceState", "assign", "print", "setItem", "removeItem", "requestFullscreen", "scrollIntoView", "focus", "click", "showModal", "showPopover"]);
const STORE_WRITE = new Set(["set", "setState", "dispatch"]);
const KEYED = /^(Readonly)?(Weak)?(Map|Set)\b|^URLSearchParams\b/;

export const clip = (text: string, max: number) => {
  const line = text.replace(/\s+/g, " ").trim();
  return line.length > max ? `${line.slice(0, max - 1)}…` : line;
};

/** Follows a handler to the state it writes, with the conditions on the way. */
export function effectReader(code: Code, rules: ReturnType<typeof eventRules>) {
  const { ts, checker, isFn, isOwn, strip, functionsOf, setterCells } = code;

  const leaves = (s: TypeScript.Statement): boolean => {
    const last = ts.isBlock(s) ? s.statements.at(-1) : s;
    return !!last && (ts.isReturnStatement(last) || ts.isBreakStatement(last) || ts.isContinueStatement(last) || ts.isThrowStatement(last));
  };

  const read = (handler: Node): Effect[] => {
    const out: Effect[] = [];
    const open = new Set<Fn>();
    let visits = 0;
    let via: { text: string; object: boolean } | null = null;
    /** The outermost call with an object in it, else the outermost with a word in it. */
    const told = (n: TypeScript.CallExpression) => {
      const object = n.arguments.some((a) => ts.isObjectLiteralExpression(strip(a)));
      if (via ? via.object || !object : !object && !n.arguments.some((a) => ts.isStringLiteralLike(strip(a)))) return via;
      return { text: clip(n.getText(), 100), object };
    };
    const add = (target: string, value: string, guards: Guard[], node: Node) => void out.push({ target, value, via: via?.text ?? null, guards, node });
    const enter = (fn: Fn, guards: Guard[], depth: number) => {
      if (open.has(fn) || depth > MAX_DEPTH || out.length > MAX_EFFECTS || visits++ > MAX_VISITS) return;
      open.add(fn);
      walk(fn.body, guards, depth);
      open.delete(fn);
    };
    const walk = (n: Node, guards: Guard[], depth: number): void => {
      if (isFn(n)) return;
      if (ts.isBlock(n)) {
        let now = guards;
        for (const s of n.statements) {
          walk(s, now, depth);
          if (ts.isIfStatement(s) && !s.elseStatement && leaves(s.thenStatement)) now = [...now, { node: s.expression, not: true }];
        }
        return;
      }
      if (ts.isIfStatement(n) || ts.isConditionalExpression(n)) {
        const [test, yes, no] = ts.isIfStatement(n) ? [n.expression, n.thenStatement, n.elseStatement] : [n.condition, n.whenTrue, n.whenFalse];
        walk(test, guards, depth);
        walk(yes, [...guards, { node: test, not: false }], depth);
        if (no) walk(no, [...guards, { node: test, not: true }], depth);
        return;
      }
      if (ts.isBinaryExpression(n) && (n.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken || n.operatorToken.kind === ts.SyntaxKind.BarBarToken)) {
        walk(n.left, guards, depth);
        walk(n.right, [...guards, { node: n.left, not: n.operatorToken.kind === ts.SyntaxKind.BarBarToken }], depth);
        return;
      }
      if (ts.isSwitchStatement(n)) {
        const keyed = rules.isKey(n.expression);
        for (const clause of n.caseBlock.clauses) {
          const word = ts.isCaseClause(clause) ? strip(clause.expression) : null;
          const guard = word ? [{ node: word, not: false, caseKey: keyed && ts.isStringLiteralLike(word) ? word.text : undefined }] : [];
          for (const s of clause.statements) walk(s, [...guards, ...guard], depth);
        }
        return;
      }
      if (ts.isCallExpression(n)) return call(n, guards, depth);
      ts.forEachChild(n, (c) => walk(c, guards, depth));
    };
    const call = (n: TypeScript.CallExpression, guards: Guard[], depth: number) => {
      const name = ts.isPropertyAccessExpression(n.expression) ? n.expression.name.text : n.expression.getText();
      const cells = setterCells(n.expression);
      const value = n.arguments[0] ? clip(n.arguments[0].getText(), 100) : "";
      for (const cell of cells) add(cell.name, value, guards, n);
      if (!cells.length) {
        const targets = functionsOf(n.expression).filter(isOwn);
        const before = via;
        via = told(n);
        for (const fn of targets.slice(0, MAX_TARGETS)) enter(fn, guards, depth + 1);
        via = before;
        const on = ts.isPropertyAccessExpression(n.expression) ? n.expression.expression : null;
        const writes = STORE_WRITE.has(name) && !(on && KEYED.test(checker.typeToString(checker.getTypeAtLocation(on))));
        if (!targets.length && (OUTSIDE.has(name) || writes)) add(clip(n.expression.getText(), 50), value, guards, n);
      }
      for (const a of n.arguments) {
        const arg = strip(a) as Node;
        if (!isFn(arg)) walk(a, guards, depth);
        else if (!cells.length) enter(arg, guards, depth + 1);
      }
      walk(n.expression, guards, depth);
    };
    for (const fn of functionsOf(handler)) if (isOwn(fn)) enter(fn, [], 0);
    for (const cell of setterCells(handler)) add(cell.name, "(the event's value)", [], handler);
    return out;
  };

  const settle = (g: Guard, event: Event) => {
    if (g.caseKey !== undefined) return event.key === undefined ? undefined : rules.sameKey(g.caseKey, event.key);
    const value = rules.settle(g.node, event);
    return value === undefined ? undefined : value !== g.not;
  };

  /** The effects one event can have, each with the conditions the event leaves open, once each. */
  const under = (effects: Effect[], event: Event) => {
    const seen = new Map<string, { target: string; value: string; via: string | null; when: string[]; node: Node }>();
    for (const e of effects) {
      const settled = e.guards.map((g) => settle(g, event));
      if (settled.includes(false)) continue;
      const when = [...new Set(e.guards.filter((_, i) => settled[i] === undefined).map((g) => (g.not ? `not (${clip(g.node.getText(), 120)})` : clip(g.node.getText(), 120))))];
      const key = JSON.stringify([e.target, e.value, e.via, when]);
      if (!seen.has(key)) seen.set(key, { target: e.target, value: e.value, via: e.via, when, node: e.node });
    }
    return [...seen.values()];
  };

  /** The keys a handler names and the modifiers it reads, through the functions it hands the event to. */
  const reads = (handler: Node) => {
    const keys = new Set<string>();
    const modifiers = new Set<Modifier>();
    const seen = new Set<Fn>();
    const enter = (fn: Fn, depth: number) => {
      if (seen.has(fn) || depth > MAX_DEPTH) return;
      seen.add(fn);
      visit(fn, depth);
    };
    const visit = (n: Node, depth: number): void => {
      if (ts.isPropertyAccessExpression(n)) {
        const mod = Object.hasOwn(rules.modifierFields, n.name.text) ? rules.modifierFields[n.name.text] : undefined;
        if (mod) modifiers.add(mod === "ctrl" ? "cmd" : mod);
      }
      if (ts.isBinaryExpression(n)) {
        for (const [a, b] of [[n.left, n.right], [n.right, n.left]] as const) {
          const word = strip(b);
          if (ts.isStringLiteralLike(word) && word.text && rules.isKey(a)) keys.add(word.text);
        }
      }
      if (ts.isSwitchStatement(n) && rules.isKey(n.expression)) {
        for (const c of n.caseBlock.clauses) if (ts.isCaseClause(c) && ts.isStringLiteralLike(c.expression)) keys.add(c.expression.text);
      }
      rules.keysAsked(n)?.forEach((k) => keys.add(k));
      if (ts.isCallExpression(n)) {
        if (n.arguments.some(rules.isEvent)) for (const fn of functionsOf(n.expression)) if (isOwn(fn)) enter(fn, depth + 1);
      }
      ts.forEachChild(n, (c) => visit(c, depth));
    };
    for (const fn of functionsOf(handler)) if (isOwn(fn)) enter(fn, 0);
    return { keys: [...keys], modifiers: [...modifiers].sort() };
  };
  return { read, under, reads };
}
