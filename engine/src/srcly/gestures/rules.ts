import type * as TypeScript from "typescript";
import type { Code, Node } from "./code";

export type Modifier = "cmd" | "shift" | "alt";
/** One gesture's event: the key it presses and the one modifier it holds. */
export type Event = { key?: string; mod?: Modifier };

const MODIFIER_FIELDS: Record<string, Modifier | "ctrl"> = { metaKey: "cmd", ctrlKey: "ctrl", shiftKey: "shift", altKey: "alt" };

/** What a condition says for one event: true, false, or undefined when the event does not settle it. */
export function eventRules({ ts, checker, strip, declarationsOf, isFn }: Code) {
  const K = ts.SyntaxKind;

  /** `e.key`, `e.key.toLowerCase()`, `const key = e.key`, `({ key }) =>` on an event. */
  const isKey = (node: Node): boolean => {
    const n = strip(node);
    // `e.key.length === 1 ? e.key.toLowerCase() : e.key`
    if (ts.isConditionalExpression(n)) return isKey(n.whenTrue) && isKey(n.whenFalse);
    if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) && /^to(Lower|Upper)Case$/.test(n.expression.name.text)) return isKey(n.expression.expression);
    if (ts.isPropertyAccessExpression(n)) return (n.name.text === "key" || n.name.text === "code") && isKeyboardEvent(n.expression);
    if (!ts.isIdentifier(n)) return false;
    const d = declarationsOf(n)[0];
    if (d && ts.isBindingElement(d)) return (d.propertyName ?? d.name).getText() === "key" && isKeyboardEvent(d.parent);
    return !!d && ts.isVariableDeclaration(d) && isConst(d) && !!d.initializer && !isFn(strip(d.initializer)) && !ts.isIdentifier(strip(d.initializer)) && isKey(d.initializer);
  };
  /** Has the fields, or has no known type: an app whose JSX types do not resolve hands its handlers `any`. */
  const hasFields = (node: Node, ...fields: string[]) => {
    const type = checker.getNonNullableType(checker.getTypeAtLocation(node));
    return !!(type.flags & ts.TypeFlags.Any) || fields.every((f) => type.getProperty(f));
  };
  const isKeyboardEvent = (node: Node) => hasFields(node, "key", "metaKey");
  /** The event itself, a part of it with a modifier, or its key. */
  const isEvent = (node: Node) => isKey(node) || hasFields(node, "metaKey") || hasFields(node, "shiftKey");
  const isConst = (d: TypeScript.VariableDeclaration) => !!(ts.getCombinedNodeFlags(d) & ts.NodeFlags.Const);
  const sameKey = (a: string, b: string) => a === b || (a.length === 1 && a.toLowerCase() === b.toLowerCase());

  const keysIn = (list: Node): string[] | null => {
    const n = strip(list);
    if (!ts.isArrayLiteralExpression(n)) return null;
    const words = n.elements.map((e) => (ts.isStringLiteralLike(e) ? e.text : null));
    return words.every((w) => w !== null) ? (words as string[]) : null;
  };

  const settle = (node: Node, event: Event): boolean | undefined => {
    const n = strip(node);
    if (ts.isPrefixUnaryExpression(n) && n.operator === K.ExclamationToken) {
      const value = settle(n.operand, event);
      return value === undefined ? undefined : !value;
    }
    if (ts.isBinaryExpression(n)) {
      const op = n.operatorToken.kind;
      if (op === K.AmpersandAmpersandToken || op === K.BarBarToken) {
        const decides = op === K.BarBarToken;
        const left = settle(n.left, event);
        const right = settle(n.right, event);
        if (left === decides || right === decides) return decides;
        return left === undefined || right === undefined ? undefined : !decides;
      }
      const same = op === K.EqualsEqualsEqualsToken || op === K.EqualsEqualsToken;
      if (event.key === undefined || (!same && op !== K.ExclamationEqualsEqualsToken && op !== K.ExclamationEqualsToken)) return undefined;
      for (const [a, b] of [[n.left, n.right], [n.right, n.left]] as const) {
        const word = strip(b);
        if (ts.isStringLiteralLike(word) && isKey(a)) return same === sameKey(word.text, event.key);
      }
      return undefined;
    }
    if (ts.isPropertyAccessExpression(n) && Object.hasOwn(MODIFIER_FIELDS, n.name.text)) return MODIFIER_FIELDS[n.name.text] === event.mod;
    if (ts.isCallExpression(n) && event.key !== undefined && ts.isPropertyAccessExpression(n.expression) && n.expression.name.text === "includes" && n.arguments[0] && isKey(n.arguments[0])) {
      return keysIn(n.expression.expression)?.some((k) => sameKey(k, event.key!));
    }
    if (ts.isIdentifier(n)) {
      const d = declarationsOf(n)[0];
      if (d && ts.isVariableDeclaration(d) && isConst(d) && d.initializer && !isFn(strip(d.initializer))) return settle(d.initializer, event);
    }
    return undefined;
  };

  return { isKey, isEvent, sameKey, keysIn, settle, modifierFields: MODIFIER_FIELDS };
}
