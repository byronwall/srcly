import path from "node:path";
import type * as TypeScript from "typescript";
import type { AnalysisCancellationToken } from "../../analysis/cancellation";
import { gesturesResultSchema, type Gesture, type GesturesResult } from "../contracts/gestures";
import { readCode, type Code, type JsxNode, type Node } from "../gestures/code";
import { clip, effectReader } from "../gestures/effects";
import { digest, fingerprinter } from "../gestures/fingerprint";
import { eventRules, type Event } from "../gestures/rules";
import { checkGeneration, requireTypescript, type EngineSession } from "../session";

/** JSX and DOM events by the gesture a person makes. */
const GESTURES: Record<string, string> = {
  click: "click", dblclick: "double-click", doubleclick: "double-click", contextmenu: "right-click", keydown: "key", keyup: "key", drop: "drop", dragstart: "drag", wheel: "scroll",
  input: "type", change: "change", submit: "submit", pointerdown: "press", mousedown: "press", pointermove: "move", mousemove: "move", pointerenter: "hover", mouseenter: "hover", mouseover: "hover",
  select: "choose", openchange: "toggle", valuechange: "change", checkedchange: "change",
};
/** Listeners on the window or a node: only the ones a person would call a gesture. */
const LISTENED = new Set(["keydown", "contextmenu", "dblclick", "click"]);
const TESTS = /\.(test|spec|stories)\.|(^|\/)(__tests__|tests?|e2e|fixtures?)\//;
const MAX_EFFECTS = 20;
/** Raise it when the same code would get another fingerprint. Syntax kinds are numbers, so the TypeScript version counts too. */
const FINGERPRINT_RULE = 1;

/**
 * Every gesture the first-party code handles, with what it does and a
 * fingerprint of the code it runs (`docs/journeys/README.md`, "Gestures in the code").
 * `components` limits the work to the named components' handlers.
 */
export function gesturesOp(session: EngineSession, params: Record<string, unknown>, cancellation?: AnalysisCancellationToken): GesturesResult {
  const tier1 = requireTypescript(session.tier1(), "Gestures");
  checkGeneration(tier1, params.expectedGeneration);
  const { ts, program } = tier1;
  const root = path.resolve(tier1.args.root);
  const only = Array.isArray(params.components) ? new Set(params.components.filter((c): c is string => typeof c === "string")) : null;
  const sources = program
    .getSourceFiles()
    .filter((s) => !s.isDeclarationFile && s.fileName.startsWith(root + path.sep) && !s.fileName.includes(`${path.sep}node_modules${path.sep}`) && !TESTS.test(path.relative(root, s.fileName).split(path.sep).join("/")))
    .sort((a, b) => (a.fileName < b.fileName ? -1 : 1));
  const tick = () => cancellation?.throwIfCancelled();
  const code = readCode(ts, program.getTypeChecker(), sources, tick);
  const rules = eventRules(code);
  const effects = effectReader(code, rules);
  const prints = fingerprinter(code, rules, root);
  const words = wordReader(code);
  const lineOf = (node: Node) => node.getSourceFile().getLineAndCharacterOfPosition(node.getStart()).line + 1;

  const gestures: Gesture[] = [];
  const componentName = (node: Node) => {
    const fn = code.componentOf(node);
    return (fn && code.nameOf(fn)) || path.basename(node.getSourceFile().fileName);
  };
  const emit = (handler: TypeScript.Expression, gesture: string, at: Node, about: Pick<Gesture, "element" | "global" | "words" | "item" | "hint">, extra: Node[]) => {
    const component = componentName(at);
    if (only && !only.has(component)) return;
    tick();
    const all = effects.read(handler);
    const { keys, modifiers } = effects.reads(handler);
    const own = code.strip(handler);
    const name = ts.isIdentifier(own) ? own.text : ts.isPropertyAccessExpression(own) ? own.name.text : null;
    const mods = [undefined, ...(gesture === "key" || gesture.endsWith("click") ? modifiers : [])];
    const events = gesture === "key" ? keys.flatMap((key) => mods.map((mod) => ({ key, mod }))) : mods.map((mod) => ({ key: undefined, mod }));
    let plain = "";
    for (const event of events) {
      // `cmd` stands for Command and Control, which a handler can treat apart.
      const held: Event[] = event.mod === "cmd" ? [event, { ...event, mod: "ctrl" }] : [event];
      const runs = held.map((e) => ({ event: e, ...prints.print([handler, ...extra], e) }));
      if (!event.mod) plain = runs[0]!.fingerprint;
      // A modifier that changes nothing for this key is the plain gesture again.
      const special = event.mod ? runs.filter((r) => r.fingerprint !== plain) : runs;
      if (!special.length) continue;
      const alike = runs.every((r) => r.fingerprint === runs[0]!.fingerprint);
      const fingerprint = alike ? runs[0]!.fingerprint : digest(runs.map((r) => r.fingerprint));
      const reached = runs.flatMap((r) => r.reached);
      const found = [...new Map(special.flatMap((r) => effects.under(all, r.event)).map((e) => [JSON.stringify([e.target, e.value, e.via, e.when]), e])).values()];
      gestures.push({
        file: prints.rel(at),
        line: lineOf(at),
        component,
        do: `${gesture === "key" ? "key " : ""}${event.mod ? `${event.mod}-` : ""}${event.key === " " ? "Space" : (event.key ?? gesture)}`,
        ...about,
        handler: name,
        modifiers,
        effects: found.slice(0, MAX_EFFECTS).map((e) => ({ target: e.target, value: e.value, via: e.via, when: e.when, at: `${prints.rel(e.node)}:${lineOf(e.node)}` })),
        effectCount: found.length,
        fingerprint,
        reaches: [...new Set(reached.map(prints.register))].sort((a, b) => a - b),
      });
    }
  };

  /** `(e) => props.onClick(e)` is `props.onClick`. */
  const forwarded = (handler: TypeScript.Expression): TypeScript.Expression => {
    const e = code.strip(handler);
    if (!ts.isArrowFunction(e)) return e;
    const only = ts.isBlock(e.body) ? (e.body.statements.length === 1 ? e.body.statements[0]! : null) : e.body;
    const call = only && code.strip(ts.isExpressionStatement(only) ? only.expression : only);
    return call && ts.isCallExpression(call) && call.arguments.every((a, i) => ts.isIdentifier(a) && a.text === e.parameters[i]?.name.getText()) ? code.strip(call.expression) : e;
  };
  /** A component that only passes a prop on (`Button`'s `onClick={props.onClick}`): the gesture belongs to each place that uses it. */
  const owners = (handler: TypeScript.Expression, element: JsxNode, depth = 0): { handler: TypeScript.Expression; element: JsxNode }[] => {
    const here = [{ handler, element }];
    const component = code.componentOf(element);
    const parameter = component?.parameters[0];
    const e = forwarded(handler);
    if (!component || !parameter || depth > 3) return here;
    let prop: string | null = null;
    if (ts.isIdentifier(e)) {
      const d = code.declarationsOf(e)[0];
      if (d && ts.isBindingElement(d) && d.parent.parent === parameter) prop = (d.propertyName ?? d.name).getText();
    } else if (ts.isPropertyAccessExpression(e) && ts.isIdentifier(parameter.name) && e.expression.getText() === parameter.name.text) prop = e.name.text;
    if (!prop) return here;
    const passed = (code.uses.get(component) ?? []).flatMap((use) => {
      const value = code.attributeValue(code.attribute(use, prop));
      return value ? owners(value, use, depth + 1) : [];
    });
    return passed.length ? passed : here;
  };

  const seen = new Set<Node>();
  for (const element of code.elements) {
    const tag = code.tagOf(element);
    const component = code.isComponentTag(tag) ? code.componentFn(code.opening(element).tagName) : undefined;
    for (const a of code.attributes(element)) {
      const name = a.name.getText();
      const gesture = /^on[:A-Z]/.test(name) ? GESTURES[name.replace(/^on:?/, "").replace(/Capture$/, "").toLowerCase()] : undefined;
      const value = code.attributeValue(a);
      if (!gesture || !value) continue;
      // A first-party component's own `onClick` prop is drawn where it puts the handler on an element.
      if (component && code.isOwn(component)) {
        const members = code.members(code.checker.getContextualType(code.opening(element).attributes), name);
        if (!members.length || !members.every((d) => d.getSourceFile().isDeclarationFile)) continue;
      }
      for (const owner of owners(value, element)) {
        const drawn = owner.element === element ? a : owner.element;
        if (owner.element !== element && seen.has(owner.handler)) continue;
        seen.add(owner.handler);
        const disabled = code.attributeValue(code.attribute(owner.element, "disabled"));
        emit(owner.handler, gesture, drawn, { element: code.tagOf(owner.element), global: false, words: words.on(owner.element) ?? words.on(element), item: words.item(owner.element), hint: words.hint(owner.element) ?? words.hint(element) }, disabled ? [disabled] : []);
      }
    }
  }
  for (const listener of code.listeners) {
    const type = (listener.arguments[0] as TypeScript.StringLiteralLike).text;
    if (!LISTENED.has(type)) continue;
    const target = ts.isPropertyAccessExpression(listener.expression) ? listener.expression.expression.getText() : "window";
    emit(listener.arguments[1]!, GESTURES[type]!, listener, { element: clip(target, 40), global: /^(window|document|globalThis)$/.test(target), words: null, item: null, hint: null }, []);
  }

  return gesturesResultSchema.parse({
    outcome: "ok",
    generation: tier1.generation.id,
    programHash: tier1.generation.programHash,
    tsconfig: tier1.generation.tsconfig,
    typescript: tier1.generation.typescript,
    nullProof: tier1.generation.nullProof,
    reason: null,
    fingerprints: `${FINGERPRINT_RULE}/${ts.versionMajorMinor}`,
    gestures,
    functions: prints.functions,
    counts: { files: sources.length, gestures: gestures.length, unread: gestures.filter((g) => !g.effectCount).length },
  });
}

/** The words, the list item and the hint around an element. */
function wordReader(code: Code) {
  const { ts, checker, strip, isJsx, isFn, attribute, attributeValue, tagOf, isComponentTag, componentOf, uses, nameOf, isComponentName } = code;
  const say = (e: TypeScript.Expression | undefined) => {
    if (!e) return null;
    const value = strip(e);
    return ts.isStringLiteralLike(value) ? value.text : `{${clip(value.getText(), 80)}}`;
  };
  const inside = (element: JsxNode) => {
    const out: string[] = [];
    const visit = (n: Node): void => {
      if (ts.isJsxText(n)) out.push(n.text);
      else if (ts.isJsxExpression(n) && n.expression) {
        const e = strip(n.expression);
        if (ts.isStringLiteralLike(e)) out.push(e.text);
        else if (ts.isConditionalExpression(e)) out.push([e.whenTrue, e.whenFalse].map((x) => strip(x)).filter((x) => ts.isStringLiteralLike(x)).map((x) => x.text).join("/"));
      } else if (isJsx(n) || ts.isJsxFragment(n)) ts.forEachChild(n, visit);
    };
    ts.forEachChild(element, visit);
    return clip(out.join(" "), 60) || null;
  };
  const isBoundary = (n: Node) => isFn(n) && isComponentName(nameOf(n) ?? "");

  /** The parameter of the `.map` callback or the `For` child an element is drawn in. */
  const item = (element: Node, depth = 0): string | null => {
    for (let n: Node = element; n.parent && !isBoundary(n); n = n.parent) {
      const first = isFn(n) ? n.parameters[0] : undefined;
      if (!first) continue;
      const call = n.parent;
      let list = ts.isCallExpression(call) && ts.isPropertyAccessExpression(call.expression) && /^(map|flatMap)$/.test(call.expression.name.text);
      if (!list && ts.isJsxExpression(call) && isJsx(call.parent)) list = !!attribute(call.parent, "each");
      if (list) return clip(checker.typeToString(checker.getTypeAtLocation(first)), 60);
    }
    const component = depth < 3 ? componentOf(element) : undefined;
    for (const use of component ? (uses.get(component) ?? []).slice(0, 5) : []) {
      const found = item(use, depth + 1);
      if (found) return found;
    }
    return null;
  };
  const hint = (element: JsxNode) => {
    let n: Node = element;
    for (let hops = 0; hops < 6 && n.parent && !isBoundary(n); hops += 1, n = n.parent) {
      if (!isJsx(n)) continue;
      const tag = tagOf(n);
      if (n !== element && isComponentTag(tag) && !/tip/i.test(tag)) continue;
      for (const key of ["title", "tooltip", "tip", "content"]) {
        const text = say(attributeValue(attribute(n, key)));
        if (text) return text;
      }
    }
    return null;
  };
  return { on: (e: JsxNode) => say(attributeValue(attribute(e, "aria-label"))) ?? inside(e) ?? say(attributeValue(attribute(e, "label"))), item, hint };
}
