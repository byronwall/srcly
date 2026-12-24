import type * as TypeScript from "typescript";

export type Ts = typeof TypeScript;
export type Node = TypeScript.Node;
export type Fn = TypeScript.FunctionLikeDeclaration & { body: TypeScript.ConciseBody };
export type JsxNode = TypeScript.JsxElement | TypeScript.JsxSelfClosingElement;
/** A state cell: `const [name, setName] = createSignal()`, `useState()`, or any pair whose second part is a function. */
export type Cell = { name: string };

/** Where each value goes: into props and object members, through state setters, and which JSX uses a component. */
export type Code = ReturnType<typeof readCode>;

const isComponentName = (name: string) => /^[A-Z]/.test(name);

/** Reads every source once and answers "which functions can this expression be?" across props, contexts and stores. */
export function readCode(ts: Ts, checker: TypeScript.TypeChecker, sources: TypeScript.SourceFile[], tick: () => void) {
  const own = new Set(sources);
  const isOwn = (node: Node) => own.has(node.getSourceFile());
  const isFn = (node: Node | undefined): node is Fn => !!node && ts.isFunctionLike(node) && !!(node as Fn).body;
  const isJsx = (node: Node): node is JsxNode => ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node);
  const opening = (node: JsxNode) => (ts.isJsxElement(node) ? node.openingElement : node);
  const tagOf = (node: JsxNode) => opening(node).tagName.getText();
  const isComponentTag = (tag: string) => isComponentName(tag) || tag.includes(".");
  const attributes = (node: JsxNode) => opening(node).attributes.properties.filter(ts.isJsxAttribute);
  const attribute = (node: JsxNode, name: string) => attributes(node).find((a) => a.name.getText() === name);
  const attributeValue = (a: TypeScript.JsxAttribute | undefined): TypeScript.Expression | undefined =>
    a?.initializer && (ts.isJsxExpression(a.initializer) ? a.initializer.expression : (a.initializer as TypeScript.Expression));

  function strip<T extends Node>(node: T): T {
    let n: Node = node;
    while (ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isNonNullExpression(n) || ts.isSatisfiesExpression(n)) n = n.expression;
    return n as T;
  }

  const symbolOf = (node: Node) => {
    const symbol = checker.getSymbolAtLocation(node);
    return symbol && symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol;
  };
  const declarationsOf = (node: Node): TypeScript.Declaration[] => {
    if (ts.isShorthandPropertyAssignment(node.parent)) return checker.getShorthandAssignmentValueSymbol(node.parent)?.declarations ?? [];
    return symbolOf(node)?.declarations ?? [];
  };
  const shorthandTarget = (node: TypeScript.ShorthandPropertyAssignment) => checker.getShorthandAssignmentValueSymbol(node)?.declarations?.[0];
  const nameNode = (node: TypeScript.Expression) => (ts.isPropertyAccessExpression(node) ? node.name : node);

  /** A function's own name, or that of the variable or property that holds it (through `memo(...)`, `useCallback(...)`). */
  const nameOf = (fn: Node): string | null => {
    let node: Node | undefined = fn;
    for (let hops = 0; hops < 4 && node; hops += 1, node = node.parent) {
      const name = (node as { name?: Node }).name;
      if (name && (ts.isIdentifier(name) || ts.isPrivateIdentifier(name))) return name.text;
      if (name && ts.isStringLiteralLike(name)) return name.text;
      if (ts.isBlock(node) || ts.isSourceFile(node) || (node !== fn && isFn(node))) return null;
    }
    return null;
  };
  const enclosingFn = (node: Node): Fn | undefined => {
    let at: Node | undefined = node.parent;
    while (at && !isFn(at)) at = at.parent;
    return at;
  };
  const componentOf = (node: Node): Fn | undefined => {
    for (let fn = enclosingFn(node); fn; fn = enclosingFn(fn)) if (isComponentName(nameOf(fn) ?? "")) return fn;
    return undefined;
  };

  const cells = new Map<Node, Cell>(); // the setter's and the getter's declaration
  const setters = new Set<Node>();
  const into = new Map<Node, TypeScript.Node[]>(); // a prop or member declaration → what is passed to it
  const uses = new Map<Fn, JsxNode[]>();
  const elements: JsxNode[] = [];
  const listeners: TypeScript.CallExpression[] = [];
  const assigned = new Map<Node, TypeScript.Node[]>(); // a variable or a ref → what `x = ` and `x.current = ` put in it
  const add = <K, V>(map: Map<K, V[]>, key: K, value: V) => {
    const list = map.get(key);
    if (list) list.push(value);
    else map.set(key, [value]);
  };
  const members = (type: TypeScript.Type | undefined, name: string) => (type && checker.getPropertyOfType(checker.getNonNullableType(type), name)?.declarations) || [];

  const componentFn = (tag: Node): Fn | undefined => {
    const declaration = symbolOf(tag)?.declarations?.[0];
    if (isFn(declaration)) return declaration;
    if (!declaration || !ts.isVariableDeclaration(declaration) || !declaration.initializer) return undefined;
    let value: Node | undefined = strip(declaration.initializer);
    while (value && ts.isCallExpression(value)) value = value.arguments[0] && strip(value.arguments[0]);
    return isFn(value) ? value : undefined;
  };

  /** The variable of `x` or `x.current`. */
  const held = (node: Node) => {
    const n = strip(node);
    const name = ts.isPropertyAccessExpression(n) && n.name.text === "current" ? strip(n.expression) : n;
    return ts.isIdentifier(name) ? declarationsOf(name)[0] : undefined;
  };

  const index = (node: Node): void => {
    if (isJsx(node)) {
      elements.push(node);
      if (isComponentTag(tagOf(node))) {
        const fn = componentFn(opening(node).tagName);
        if (fn) add(uses, fn, node);
        const type = checker.getContextualType(opening(node).attributes);
        for (const a of attributes(node)) {
          const value = attributeValue(a);
          if (value && !ts.isStringLiteral(value)) for (const d of members(type, a.name.getText())) add(into, d, value);
        }
      }
    } else if (ts.isObjectLiteralExpression(node)) {
      const type = checker.getContextualType(node);
      if (type) {
        for (const p of node.properties) {
          if (ts.isPropertyAssignment(p)) for (const d of members(type, p.name.getText())) add(into, d, p.initializer);
          else if (ts.isShorthandPropertyAssignment(p) || ts.isMethodDeclaration(p)) for (const d of members(type, p.name.getText())) add(into, d, ts.isMethodDeclaration(p) ? p : p.name);
        }
      }
    } else if (ts.isVariableDeclaration(node) && ts.isArrayBindingPattern(node.name) && node.initializer) {
      const [read, write] = node.name.elements;
      if (write && ts.isBindingElement(write) && checker.getTypeAtLocation(write).getCallSignatures().length) {
        const cell = { name: read && ts.isBindingElement(read) ? read.name.getText() : write.name.getText() };
        cells.set(write, cell);
        setters.add(write);
        if (read && ts.isBindingElement(read)) cells.set(read, cell);
      }
    } else if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken) {
      const d = held(node.left);
      if (d) add(assigned, d, node.right);
    } else if (ts.isCallExpression(node) && node.arguments.length >= 2 && ts.isStringLiteralLike(node.arguments[0]!) && nameNode(node.expression).getText() === "addEventListener") {
      listeners.push(node);
    }
    ts.forEachChild(node, index);
  };
  for (const source of sources) {
    tick();
    index(source);
  }

  /** The member declarations a destructured name reads: `const { open } = useMenu()`. */
  const boundMembers = (d: TypeScript.Declaration) =>
    ts.isBindingElement(d) && ts.isObjectBindingPattern(d.parent) ? members(checker.getTypeAtLocation(d.parent), (d.propertyName ?? d.name).getText()) : null;

  const returned = (fn: Fn): TypeScript.Expression[] => {
    if (!ts.isBlock(fn.body)) return [fn.body];
    const out: TypeScript.Expression[] = [];
    const visit = (node: Node): void => {
      if (ts.isReturnStatement(node) && node.expression) out.push(node.expression);
      else if (!isFn(node)) ts.forEachChild(node, visit);
    };
    ts.forEachChild(fn.body, visit);
    return out;
  };

  /** `useStore((s) => s.open)`: the selected member, or undefined. */
  const selected = (call: TypeScript.CallExpression): TypeScript.Expression | undefined => {
    const arg = call.arguments[0] && strip(call.arguments[0]);
    if (!arg || !ts.isArrowFunction(arg) || arg.parameters.length !== 1 || ts.isBlock(arg.body)) return undefined;
    const body = strip(arg.body);
    return ts.isPropertyAccessExpression(body) ? body : undefined;
  };

  /** `create((set) => ({ ... }))`: an object of members. A gesture that calls one member does not depend on the rest. */
  const isStore = (node: Node): boolean => {
    const d = ts.isIdentifier(node) ? declarationsOf(node)[0] : undefined;
    const made = d && ts.isVariableDeclaration(d) && d.initializer ? strip(d.initializer) : undefined;
    if (!made || !ts.isCallExpression(made)) return false;
    const builders = (call: TypeScript.CallExpression): Fn[] => call.arguments.flatMap((a) => (isFn(strip(a)) ? [strip(a) as Node as Fn] : ts.isCallExpression(strip(a)) ? builders(strip(a) as TypeScript.CallExpression) : []));
    return builders(made).some((fn) => returned(fn).some((e) => ts.isObjectLiteralExpression(strip(e))));
  };

  const known = new Map<Node, Fn[]>();
  /** The first-party and library functions an expression can be. */
  const functionsOf = (node: Node): Fn[] => {
    let found = known.get(node);
    if (!found) known.set(node, (found = [...new Set(search(node, new Set()))]));
    return found;
  };
  const search = (expression: Node, seen: Set<Node>): Fn[] => {
    const n = strip(expression);
    if (seen.has(n) || seen.size > 40) return [];
    seen.add(n);
    const next = (node: Node | undefined) => (node ? search(node, seen) : []);
    if (isFn(n)) return [n];
    if (ts.isConditionalExpression(n)) return [...next(n.whenTrue), ...next(n.whenFalse)];
    if (ts.isBinaryExpression(n)) {
      const op = n.operatorToken.kind;
      if (op === ts.SyntaxKind.AmpersandAmpersandToken) return next(n.right);
      if (op === ts.SyntaxKind.BarBarToken || op === ts.SyntaxKind.QuestionQuestionToken) return [...next(n.left), ...next(n.right)];
      return [];
    }
    if (ts.isCallExpression(n)) {
      const picked = next(selected(n));
      if (picked.length) return picked;
      const made = search(n.expression, seen).flatMap(returned).flatMap((e) => search(e, seen));
      // `useCallback(fn)`, `debounce(fn)`: the callback is what runs.
      return made.length ? made : n.arguments.map((a) => strip(a) as Node).filter(isFn);
    }
    if (!ts.isIdentifier(n) && !ts.isPropertyAccessExpression(n)) return [];
    const out: Fn[] = [];
    const fromDeclaration = (d: TypeScript.Declaration) => {
      if (setters.has(d)) return;
      if (isFn(d)) return void out.push(d);
      if ((ts.isVariableDeclaration(d) || ts.isPropertyAssignment(d)) && d.initializer) out.push(...next(d.initializer));
      if (ts.isShorthandPropertyAssignment(d)) {
        const target = shorthandTarget(d);
        if (target && !setters.has(target)) out.push(...(isFn(target) ? [target] : next((target as { name?: Node }).name)));
      }
      for (const value of into.get(d) ?? []) out.push(...next(value));
    };
    for (const d of declarationsOf(nameNode(n))) {
      for (const target of boundMembers(d) ?? [d]) fromDeclaration(target);
      // `({ onGo = goHome }) =>`: the default runs too.
      if ((ts.isBindingElement(d) || ts.isParameter(d)) && d.initializer) out.push(...next(d.initializer));
    }
    for (const value of assigned.get(held(n)!) ?? []) out.push(...next(value));
    return out;
  };

  /** The state cells an expression sets when called. */
  const setterCells = (expression: Node, seen = new Set<Node>()): Cell[] => {
    const n = strip(expression);
    if (seen.has(n)) return [];
    seen.add(n);
    if (ts.isCallExpression(n)) {
      const member = selected(n);
      return member ? setterCells(member, seen) : [];
    }
    if (!ts.isIdentifier(n) && !ts.isPropertyAccessExpression(n)) return [];
    const out = new Set<Cell>();
    for (const own of declarationsOf(nameNode(n))) {
      for (const d of boundMembers(own) ?? [own]) {
        if (setters.has(d)) out.add(cells.get(d)!);
        if (ts.isShorthandPropertyAssignment(d)) {
          const target = shorthandTarget(d);
          if (target && setters.has(target)) out.add(cells.get(target)!);
        }
        if (ts.isPropertyAssignment(d)) setterCells(d.initializer, seen).forEach((c) => out.add(c));
        for (const value of into.get(d) ?? []) setterCells(value, seen).forEach((c) => out.add(c));
      }
    }
    return [...out];
  };

  return {
    ts, checker, isOwn, isFn, isJsx, opening, tagOf, isComponentTag, attributes, attribute, attributeValue, strip, symbolOf, declarationsOf, nameNode, nameOf, enclosingFn, componentOf,
    componentFn, isComponentName, isStore, members, functionsOf, setterCells, assigned, cells, uses, elements, listeners,
  };
}
