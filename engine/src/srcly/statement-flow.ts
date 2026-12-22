import type * as TypeScript from "typescript";

type Node = TypeScript.Node;

/**
 * What a path through a body knows, stepped statement by statement. The rules
 * that ask "can this path reach there?" (`leaves`, `stale-writes.ts`) share
 * this walk and differ only in what a path knows (`F`).
 */
export type FlowRules<F> = {
  /** Two paths with one key are one path. */
  key: (flow: F) => string;
  /** The paths after an expression, or a statement with no control flow of its own. */
  effects: (node: Node, flow: F, reject: Reject<F>) => F[];
  /** A path once an `await` settles, either way. */
  suspend: (flow: F) => F;
  /** A path on which `cond` came out as `value`. */
  assume: (cond: TypeScript.Expression, value: boolean, flow: F) => F;
  /** What `cond` always is, when the caller knows. */
  known?: (cond: TypeScript.Expression) => boolean | null;
};
/** Sends a path to the nearest enclosing handler. `inTry` says there is one in this body. */
export type Reject<F> = { (flow: F): void; inTry: boolean };

/** Ways a statement ends: on to the next one, `return`, `throw`, an unlabeled `break`/`continue`, or one to a label. */
type Run<F> = { normal: F[]; exits: F[]; throws: F[]; breaks: F[]; labeled: Map<string, F[]> };
/** Ways a body ends. `rejected`: a failure no handler in the body catches. */
export type Ends<F> = { normal: F[]; exits: F[]; throws: F[]; breaks: F[]; rejected: F[] };

/** Every way out of `body`, from `entry`. */
export function flowThrough<F>(ts: typeof TypeScript, body: TypeScript.SignatureDeclaration, entry: F, rules: FlowRules<F>): Ends<F> {
  const { assume, key } = rules;
  const dedupe = (flows: F[]) => [...new Map(flows.map((f) => [key(f), f])).values()];
  const none = (normal: F[] = []): Run<F> => ({ normal, exits: [], throws: [], breaks: [], labeled: new Map() });
  const join = (runs: Run<F>[]): Run<F> => {
    const labeled = new Map<string, F[]>();
    for (const r of runs) for (const [k, v] of r.labeled) labeled.set(k, dedupe([...(labeled.get(k) ?? []), ...v]));
    return {
      normal: dedupe(runs.flatMap((r) => r.normal)),
      exits: dedupe(runs.flatMap((r) => r.exits)),
      throws: dedupe(runs.flatMap((r) => r.throws)),
      breaks: dedupe(runs.flatMap((r) => r.breaks)),
      labeled,
    };
  };
  // Route suspension failures to the nearest enclosing try. Its catch and
  // finally run outside that handler, so their failures propagate outward.
  const uncaught: F[] = [];
  let rejected = uncaught;
  const effects = (n: Node, f: F): F[] => {
    const reject = Object.assign((x: F) => void rejected.push(x), { inTry: rejected !== uncaught });
    return dedupe(rules.effects(n, f, reject));
  };
  const suspend = (f: F) => {
    const resumed = rules.suspend(f);
    rejected.push(resumed);
    return resumed;
  };
  const seq = (stmts: readonly TypeScript.Statement[], f: F): Run<F> => {
    let flows = [f];
    const rest: Run<F>[] = [];
    for (const st of stmts) {
      const r = join(flows.map((x) => run(st, x)));
      rest.push({ ...r, normal: [] });
      flows = r.normal;
    }
    return join([none(flows), ...rest]);
  };
  const branch = (st: TypeScript.Statement | undefined, f: F): Run<F> => (st ? run(st, f) : none([f]));
  const run = (st: TypeScript.Statement, f: F): Run<F> => {
    if (ts.isBlock(st)) return seq(st.statements, f);
    if (ts.isIfStatement(st)) {
      const known = rules.known?.(st.expression) ?? null;
      return join(
        effects(st.expression, f).flatMap((g) =>
          known === null ? [branch(st.thenStatement, assume(st.expression, true, g)), branch(st.elseStatement, assume(st.expression, false, g))] : [branch(known ? st.thenStatement : st.elseStatement, g)],
        ),
      );
    }
    if (ts.isReturnStatement(st)) return { ...none(), exits: st.expression ? effects(st.expression, f) : [f] };
    if (ts.isThrowStatement(st)) return { ...none(), throws: effects(st.expression, f) };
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
      const after = (flows: F[], as: "normal" | "exits" | "throws" | "breaks"): Run<F> => {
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
      const step = (x: F) => (waits ? suspend(x) : x);
      const heads = head.reduce<F[]>((xs, h) => (h ? dedupe(xs.flatMap((x) => effects(h, x))) : xs), [f]).map(step);
      const pass = join(heads.map((g) => run(st.statement, g)));
      // Zero or more passes: the loop ends from the head, after a pass, or at a `break`.
      return { ...pass, normal: dedupe([...heads, ...pass.normal.map(step), ...pass.breaks.map(step)]), breaks: [] };
    }
    if (ts.isSwitchStatement(st)) {
      const heads = effects(st.expression, f);
      // A case falls through into the next one until a `break`.
      let into: F[] = [];
      const rest: Run<F>[] = [];
      for (const clause of st.caseBlock.clauses) {
        const r = join(dedupe([...heads, ...into]).map((x) => seq(clause.statements, x)));
        rest.push({ ...r, normal: [], breaks: [] });
        into = r.normal;
        rest.push(none(r.breaks));
      }
      return join([none(into), ...rest, none(st.caseBlock.clauses.some(ts.isDefaultClause) ? [] : heads)]);
    }
    if (ts.isLabeledStatement(st)) {
      const r = run(st.statement, f);
      const label = st.label.text;
      const labeled = new Map(r.labeled);
      labeled.delete(label);
      return { ...r, normal: dedupe([...r.normal, ...(r.labeled.get(label) ?? [])]), labeled };
    }
    if (ts.isFunctionDeclaration(st) || ts.isClassDeclaration(st)) return none([f]);
    return none(effects(st, f));
  };
  const code = (body as TypeScript.FunctionLikeDeclaration).body;
  const { labeled: _, ...ends } = code ? (ts.isBlock(code) ? seq(code.statements, entry) : none(effects(code, entry))) : none([entry]);
  return { ...ends, rejected: uncaught };
}
