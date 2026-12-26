import type * as TypeScript from "typescript";
import type { DefenseRecord, SinkMetrics } from "../types";
import { locationOf } from "./graph";

export function isCertaintyBoundaryDefense(defense: DefenseRecord) {
  return /boundary|compatibility|optional|solid prop default|api-choice/i.test(
    defense.origin ?? "",
  );
}

export function defenseRecord(ts: typeof TypeScript, checker: TypeScript.TypeChecker, guardedExpression: TypeScript.Expression, node: TypeScript.Node, operation: string): DefenseRecord {
  const typeVerdict = getNullishStatus(ts, checker, guardedExpression);
  // A type that holds no null is a claim; "impossible" needs the code to prove it too.
  // The parser row names its origin whatever the type says, as it always has.
  const runtimeBoundary = typeVerdict === "impossible"
    ? unprovenNonNull(ts, checker, guardedExpression)
    : runtimeBoundaryFallback(ts, checker, guardedExpression);
  const verdict =
    typeVerdict === "impossible" && runtimeBoundary ? "possible" : typeVerdict;
  const sourceFile = node.getSourceFile();
  const location = locationOf(sourceFile, node);
  return {
    operation,
    expression: node.getText(),
    guardedExpression: guardedExpression.getText(),
    type: safeTypeText(
      checker.typeToString(checker.getTypeAtLocation(guardedExpression)),
    ),
    verdict,
    origin: fallbackOrigin(
      ts,
      checker,
      guardedExpression,
      node,
      verdict,
      runtimeBoundary,
    ),
    location,
    // Physical identity of this guard: the same `x ?? y` site reached through
    // several render sub-paths is one defensive operation, not many. Keyed by
    // file + position so dedupe survives cross-file helper inlining.
    key: `${sourceFile.fileName}:${location.line}:${location.column}`,
  };
}

// Phase 9 — distinguish stale defensive code from intentional compatibility
// guards, using only local signals: the guard's type/optionality and any
// leading comment on the AST node (no repo scanning).
function fallbackOrigin(
  ts: typeof TypeScript,
  checker: TypeScript.TypeChecker,
  guardedExpression: TypeScript.Expression,
  node: TypeScript.Node,
  verdict: string,
  runtimeBoundary: { origin: string } | null = null,
) {
  if (runtimeBoundary) return runtimeBoundary.origin;
  if (verdict === "impossible") return "stale (type-impossible)";
  if (verdict === "unknown") return "unknown";
  if (isApiChoiceFallback(ts, node)) return "api-choice fallback";
  if (isOptionalPropRead(ts, checker, guardedExpression)) {
    return "solid prop default (optional prop)";
  }
  const comment = leadingCommentText(ts, node);
  if (/persist|legacy|back[ -]?compat|compat|migrat|deprecat/i.test(comment)) {
    return "compatibility (documented)";
  }
  if (
    ts.isPropertyAccessExpression(guardedExpression) &&
    guardedExpression.questionDotToken
  ) {
    return "compatibility (optional)";
  }
  const type = checker.getTypeAtLocation(guardedExpression);
  const members = type.isUnion() ? type.types : [type];
  if (members.some((m) => (m.flags & ts.TypeFlags.Undefined) !== 0)) {
    return "compatibility (optional)";
  }
  return "defensive (review)";
}

function isOptionalPropRead(ts: typeof TypeScript, checker: TypeScript.TypeChecker, expression: TypeScript.Node) {
  const unwrapped = unwrapExpression(ts, expression);
  if (!ts.isPropertyAccessExpression(unwrapped)) return false;
  if (!ts.isIdentifier(unwrapped.expression)) return false;
  if (!isParameterIdentifier(ts, checker, unwrapped.expression)) return false;

  const receiverType = checker.getTypeAtLocation(unwrapped.expression);
  const property = checker.getPropertyOfType(receiverType, unwrapped.name.text);
  if (!property) return false;
  if ((property.flags & ts.SymbolFlags.Optional) !== 0) return true;

  const propertyType = checker.getTypeOfSymbolAtLocation(property, unwrapped);
  const members = propertyType.isUnion() ? propertyType.types : [propertyType];
  return members.some(
    (member) => (member.flags & ts.TypeFlags.Undefined) !== 0,
  );
}

function isParameterIdentifier(ts: typeof TypeScript, checker: TypeScript.TypeChecker, identifier: TypeScript.Identifier) {
  const symbol = checker.getSymbolAtLocation(identifier);
  const declaration = symbol?.valueDeclaration;
  return Boolean(declaration && ts.isParameter(declaration));
}

function isApiChoiceFallback(ts: typeof TypeScript, node: TypeScript.Node) {
  if (!ts.isBinaryExpression(node)) return false;
  const operator = node.operatorToken.kind;
  if (
    operator !== ts.SyntaxKind.QuestionQuestionToken &&
    operator !== ts.SyntaxKind.BarBarToken
  ) {
    return false;
  }
  const right = unwrapExpression(ts, node.right);
  if (
    ts.isStringLiteral(right) ||
    ts.isNoSubstitutionTemplateLiteral(right) ||
    ts.isNumericLiteral(right) ||
    right.kind === ts.SyntaxKind.TrueKeyword ||
    right.kind === ts.SyntaxKind.FalseKeyword ||
    right.kind === ts.SyntaxKind.NullKeyword
  ) {
    return false;
  }
  return expressionHasIdentifierOrPropertyRead(ts, right);
}

function expressionHasIdentifierOrPropertyRead(ts: typeof TypeScript, expression: TypeScript.Node) {
  let found = false;
  const visit = (node: TypeScript.Node) => {
    if (found) return;
    if (ts.isIdentifier(node) || ts.isPropertyAccessExpression(node)) {
      found = true;
      return;
    }
    ts.forEachChild(node, visit);
  };
  visit(expression);
  return found;
}

/**
 * Why a type with no null in it is a claim the code does not prove; null when
 * every step is on the trusted list. Closed by allow-list: a form the list does
 * not name is `unclassified`, so it never reads "impossible".
 *
 * A `presence` reason (the value may be missing at run time: an unchecked index
 * read, a `let`, a global, a host API) counts for the guarded value and for a
 * receiver inside an optional chain; outside a chain a missing receiver throws
 * before the guard runs. A `claim` reason (an asserted or untyped source: the
 * type itself may be wrong) counts for every receiver.
 *
 * Whether index reads are checked (`noUncheckedIndexedAccess`) is read from the
 * read's own type, so each checker answers with its own Program's options: a
 * read through an index signature whose type holds no null or undefined is
 * unchecked.
 */
export function unprovenNonNull(ts: typeof TypeScript, checker: TypeScript.TypeChecker, expression: TypeScript.Expression): { origin: string } | null {
  const parser = runtimeBoundaryFallback(ts, checker, expression);
  if (parser) return parser;
  const typeOf = (node: TypeScript.Node) => checker.getTypeAtLocation(node);
  const holdsNullish = (type: TypeScript.Type) =>
    (type.isUnion() ? type.types : [type]).some((member) => (member.flags & (ts.TypeFlags.Null | ts.TypeFlags.Undefined | ts.TypeFlags.Any | ts.TypeFlags.Unknown)) !== 0);
  const untyped = (node: TypeScript.Node) => (typeOf(node).flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown)) !== 0;
  const hostOnly = (symbol: TypeScript.Symbol | undefined) => {
    const declarations = symbol?.declarations ?? [];
    return declarations.length > 0 && declarations.every((d) => /[/\\]lib\.(?:dom|webworker)[^/\\]*\.d\.ts$/.test(d.getSourceFile().fileName));
  };
  const paren = (node: TypeScript.Expression): TypeScript.Expression => (ts.isParenthesizedExpression(node) ? paren(node.expression) : node);

  const reason = (expression: TypeScript.Expression, depth: number, claimOnly: boolean): string | null => {
    if (depth > 8) return "unclassified";
    const node = paren(expression);
    const presence = (why: string) => (claimOnly ? null : why);
    if (ts.isAsExpression(node) || ts.isTypeAssertionExpression(node) || ts.isNonNullExpression(node)) return "asserted-type";
    if (ts.isAwaitExpression(node) && ts.isCallExpression(paren(node.expression))) return callReason(paren(node.expression) as TypeScript.CallExpression, depth, claimOnly, true);
    if (ts.isSatisfiesExpression(node) || ts.isAwaitExpression(node)) return reason(node.expression, depth + 1, claimOnly);
    if (ts.isElementAccessExpression(node)) {
      // Inside an optional chain a missing receiver gives undefined instead of throwing, so its presence counts
      // too, unless only claims count here already.
      const claim = reason(node.expression, depth + 1, claimOnly || !ts.isOptionalChain(node));
      if (claim) return claim;
      const receiver = checker.getNonNullableType(typeOf(node.expression));
      const index = paren(node.argumentExpression);
      if (checker.isTupleType(receiver) && ts.isNumericLiteral(index)) return null;
      if (ts.isStringLiteralLike(index) && receiver.getProperty(index.text)) return null;
      return holdsNullish(typeOf(node)) ? null : presence("unchecked-index");
    }
    if (ts.isPropertyAccessExpression(node)) {
      if (ts.isIdentifier(node.expression) && ["globalThis", "window", "self"].includes(node.expression.text)) return presence("ambient-global");
      const claim = reason(node.expression, depth + 1, claimOnly || !ts.isOptionalChain(node));
      if (claim) return claim;
      const receiver = checker.getNonNullableType(typeOf(node.expression));
      const declared = receiver.isUnion() ? receiver.types.every((t) => t.getProperty(node.name.text)) : Boolean(receiver.getProperty(node.name.text));
      if (!declared) return holdsNullish(typeOf(node)) ? null : presence("unchecked-index");
      const property = checker.getSymbolAtLocation(node.name);
      if (hostOnly(property)) return presence("host-api");
      // `field!: T` asserts the field is set before any read.
      if (property?.valueDeclaration && ts.isPropertyDeclaration(property.valueDeclaration) && property.valueDeclaration.exclamationToken) return presence("asserted-type");
      // `if (!diff.pr) return; await post(); diff.pr?.key`: a check narrowed a nullable field, and other code ran
      // before this read, so the field can be null again.
      if (property && holdsNullish(checker.getTypeOfSymbol(property)) && !holdsNullish(typeOf(node)) && ranSinceCheck(node)) return presence("narrowed-field");
      return null;
    }
    if (ts.isCallExpression(node)) return callReason(node, depth, claimOnly, false);
    if (ts.isNewExpression(node)) return node.typeArguments?.length ? "asserted-type" : null;
    if (ts.isBinaryExpression(node)) {
      const operator = node.operatorToken.kind;
      if (operator === ts.SyntaxKind.BarBarToken || operator === ts.SyntaxKind.QuestionQuestionToken || operator === ts.SyntaxKind.AmpersandAmpersandToken) {
        return reason(node.left, depth + 1, claimOnly) ?? reason(node.right, depth + 1, claimOnly);
      }
      if (operator === ts.SyntaxKind.CommaToken || (operator >= ts.SyntaxKind.FirstAssignment && operator <= ts.SyntaxKind.LastAssignment)) return reason(node.right, depth + 1, claimOnly);
      return null; // arithmetic, comparison, `in`, `instanceof`: a primitive the operator makes
    }
    if (ts.isConditionalExpression(node)) return reason(node.whenTrue, depth + 1, claimOnly) ?? reason(node.whenFalse, depth + 1, claimOnly);
    if (ts.isLiteralExpression(node) || ts.isTemplateExpression(node) || ts.isObjectLiteralExpression(node) || ts.isArrayLiteralExpression(node) ||
        ts.isArrowFunction(node) || ts.isFunctionExpression(node) || ts.isClassExpression(node) || ts.isPrefixUnaryExpression(node) ||
        ts.isPostfixUnaryExpression(node) || ts.isTypeOfExpression(node) || ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node) || ts.isJsxFragment(node) ||
        node.kind === ts.SyntaxKind.ThisKeyword || node.kind === ts.SyntaxKind.TrueKeyword || node.kind === ts.SyntaxKind.FalseKeyword) return null;
    if (ts.isIdentifier(node)) return identifierReason(node, depth, claimOnly, presence);
    return "unclassified";
  };

  // A call is proven by its callee's return type, unless the callee is first-party code: then by what its body returns,
  // since `const at = (i: number) => rows[i]` returns an unchecked index read whatever its type says. An async or
  // generator function's call is a new promise or iterator; awaiting it reads what the body returns.
  const callReason = (call: TypeScript.CallExpression, depth: number, claimOnly: boolean, awaited: boolean): string | null => {
    if (call.typeArguments?.length) return "asserted-type";
    // A method's receiver is read as a property's is: `rows[i]?.trim()` gives undefined when `rows[i]` is missing.
    const callee = paren(call.expression);
    if (ts.isPropertyAccessExpression(callee) || ts.isElementAccessExpression(callee)) {
      const claim = reason(callee.expression, depth + 1, claimOnly || !ts.isOptionalChain(call));
      if (claim) return claim;
    }
    // `table[k]?.()` gives undefined when `table[k]` is missing, so its own `?.` reads the callee as a value.
    if (call.questionDotToken) {
      const missing = reason(callee, depth + 1, claimOnly);
      if (missing) return missing;
    }
    const accessor = accessorReason(callee, depth, claimOnly);
    if (accessor) return accessor;
    const declaration = checker.getResolvedSignature(call)?.declaration;
    if (!declaration || !ts.isFunctionLike(declaration) || ts.isJSDocSignature(declaration)) return null;
    const body = (declaration as TypeScript.FunctionLikeDeclaration).body;
    if (!body || !firstParty(declaration)) return claimOnly || !stringifyLib(declaration) ? null : stringifyReason(call, depth);
    const async = (ts.getCombinedModifierFlags(declaration as TypeScript.Declaration) & ts.ModifierFlags.Async) !== 0;
    if ((declaration as TypeScript.FunctionLikeDeclaration).asteriskToken || (async && !awaited)) return null;
    return returnsReason(body, depth, claimOnly);
  };

  // The lib types `JSON.stringify` as `string`, but it returns undefined for undefined, a function or a symbol, and
  // when its replacer returns one of those for the whole value. So its result is there only when its argument is.
  const stringifyLib = (declaration: TypeScript.Declaration) =>
    ts.isMethodSignature(declaration) && ts.isInterfaceDeclaration(declaration.parent) && declaration.parent.name.text === "JSON" &&
    declaration.name.getText() === "stringify" && /[/\\]lib\.[^/\\]*\.d\.ts$/.test(declaration.getSourceFile().fileName);
  const stringifyReason = (call: TypeScript.CallExpression, depth: number): string | null => {
    const [value, replacer] = call.arguments;
    if (!value || ts.isSpreadElement(value) || vanishes(typeOf(value))) return "host-api";
    if (replacer && members(typeOf(replacer)).some((type) => type.getCallSignatures().length > 0 || (type.flags & ts.TypeFlags.Any) !== 0)) return "host-api";
    return reason(value, depth + 1, false);
  };
  const members = (type: TypeScript.Type) => (type.isUnion() ? type.types : [type]);
  const vanishes = (type: TypeScript.Type): boolean =>
    members(checker.getBaseConstraintOfType(type) ?? type).some((member) =>
      (member.flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.Undefined | ts.TypeFlags.Void | ts.TypeFlags.ESSymbolLike | ts.TypeFlags.TypeParameter)) !== 0 ||
      member.getCallSignatures().length > 0);

  // True when an `await`, a `yield` or a call lies between the first read of this field in its function (the check
  // that narrowed it) and this read. Nested functions do not run here.
  const ranSinceCheck = (read: TypeScript.PropertyAccessExpression) => {
    const key = (node: TypeScript.Node) => node.getText().replace(/\s+|\?(?=\.)/g, "");
    const text = key(read);
    const start = read.getStart();
    let scope: TypeScript.Node = read.parent;
    while (!ts.isFunctionLike(scope) && !ts.isSourceFile(scope)) scope = scope.parent;
    let checked = -1;
    let ran = false;
    const visit = (node: TypeScript.Node) => {
      if (ran || node.getStart() >= start || (node !== scope && ts.isFunctionLike(node))) return;
      if (checked < 0 && ts.isPropertyAccessExpression(node) && node.end <= start && key(node) === text) checked = node.end;
      else if (checked >= 0 && (ts.isAwaitExpression(node) || ts.isYieldExpression(node) || ts.isCallExpression(node)) && node.getStart() >= checked && node.end <= start) ran = true;
      ts.forEachChild(node, visit);
    };
    visit(scope);
    return ran;
  };

  const firstParty = (node: TypeScript.Node) => {
    const file = node.getSourceFile();
    return !file.isDeclarationFile && !/[/\\]node_modules[/\\]/.test(file.fileName);
  };

  // The first reason among the values a body returns.
  const returnsReason = (body: TypeScript.ConciseBody, depth: number, claimOnly: boolean): string | null => {
    if (!ts.isBlock(body)) return reason(body, depth + 1, claimOnly);
    const returned: TypeScript.Expression[] = [];
    const collect = (node: TypeScript.Node) => {
      if (ts.isFunctionLike(node) || ts.isClassLike(node)) return;
      if (ts.isReturnStatement(node) && node.expression) returned.push(node.expression);
      ts.forEachChild(node, collect);
    };
    collect(body);
    for (const expression of returned) {
      const why = reason(expression, depth + 1, claimOnly);
      if (why) return why;
    }
    return null;
  };

  // `const preset = createMemo(() => list()[0]); preset()`: a library call that wraps a first-party function gives an
  // accessor whose type the library inferred from that function, so calling it reads what the function returns.
  const accessorReason = (callee: TypeScript.Expression, depth: number, claimOnly: boolean): string | null => {
    if (!ts.isIdentifier(callee)) return null;
    const declaration = checker.getSymbolAtLocation(callee)?.valueDeclaration;
    if (!declaration || !ts.isVariableDeclaration(declaration) || !declaration.initializer) return null;
    if (!ts.isVariableDeclarationList(declaration.parent) || !(declaration.parent.flags & ts.NodeFlags.Const)) return null;
    const wrapper = paren(declaration.initializer);
    if (!ts.isCallExpression(wrapper)) return null;
    const library = checker.getResolvedSignature(wrapper)?.declaration;
    if (!library || firstParty(library)) return null;
    for (const argument of wrapper.arguments) {
      const fn = paren(argument);
      if (!ts.isArrowFunction(fn) && !ts.isFunctionExpression(fn)) continue;
      if (fn.asteriskToken || (ts.getCombinedModifierFlags(fn) & ts.ModifierFlags.Async) !== 0) continue;
      const why = returnsReason(fn.body, depth + 1, claimOnly);
      if (why) return why;
    }
    return null;
  };

  const identifierReason = (node: TypeScript.Identifier, depth: number, claimOnly: boolean, presence: (why: string) => string | null): string | null => {
    let symbol = checker.getSymbolAtLocation(node);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    const declaration = symbol?.valueDeclaration;
    if (!declaration) return "unclassified";
    if (declaration.getSourceFile().isDeclarationFile) return presence("ambient-global");
    if (ts.isParameter(declaration) || ts.isFunctionDeclaration(declaration) || ts.isClassDeclaration(declaration) || ts.isEnumDeclaration(declaration) || ts.isModuleDeclaration(declaration)) return null;
    if (ts.isBindingElement(declaration)) {
      const pattern = declaration.parent;
      const array = ts.isArrayBindingPattern(pattern);
      let holder: TypeScript.Node = pattern.parent;
      while (ts.isBindingElement(holder)) holder = holder.parent.parent;
      // An array pattern reads by index: unchecked unless the source is a tuple or the binding's type holds undefined.
      const arrayRead = () => (checker.isTupleType(checker.getNonNullableType(typeOf(pattern))) || holdsNullish(typeOf(declaration)) ? null : presence("unchecked-index"));
      if (ts.isParameter(holder)) return array ? arrayRead() : null;
      if (!ts.isVariableDeclaration(holder) || !holder.initializer) return "unclassified";
      if (untyped(holder.initializer)) return "untyped-source";
      const claim = reason(holder.initializer, depth + 1, true);
      if (claim) return claim;
      if (array) return arrayRead();
      if (declaration.dotDotDotToken) return null;
      // An object pattern reads a declared property, or an index signature.
      const key = declaration.propertyName ?? declaration.name;
      if (!ts.isIdentifier(key) && !ts.isStringLiteralLike(key)) return "unclassified";
      const source = checker.getNonNullableType(typeOf(pattern));
      return source.getProperty(key.text) || holdsNullish(typeOf(declaration)) ? null : presence("unchecked-index");
    }
    if (ts.isVariableDeclaration(declaration)) {
      const list = declaration.parent;
      if (ts.isCatchClause(list)) return null;
      if (!ts.isVariableDeclarationList(list)) return "unclassified";
      if (ts.isForOfStatement(list.parent) || ts.isForInStatement(list.parent)) return null;
      if (!(list.flags & ts.NodeFlags.Const)) return presence("reassigned-binding");
      if (!declaration.initializer) return "unclassified";
      if (untyped(declaration.initializer)) return "untyped-source";
      return reason(declaration.initializer, depth + 1, claimOnly);
    }
    return "unclassified";
  };

  const why = reason(expression, 0, false);
  return why ? { origin: `${why} boundary` } : null;
}

// TypeScript usually reports `array[index]` as the element type unless the
// target enables noUncheckedIndexedAccess. Parser code often defaults indexed
// regex/extraction results precisely because a valid broad string may yield no
// token, so do not promote those fallbacks to "type-impossible".
function runtimeBoundaryFallback(ts: typeof TypeScript, checker: TypeScript.TypeChecker, expression: TypeScript.Node, seen: Set<TypeScript.Node> = new Set()) {
  const unwrapped = unwrapExpression(ts, expression);
  if (seen.has(unwrapped)) return null;
  seen.add(unwrapped);

  if (ts.isIdentifier(unwrapped)) {
    const initializer = declarationInitializer(ts, checker, unwrapped);
    if (initializer) {
      return runtimeBoundaryFallback(ts, checker, initializer, seen);
    }
  }

  if (!ts.isElementAccessExpression(unwrapped)) return null;
  if (!looksLikeNumericIndex(ts, unwrapped.argumentExpression)) return null;
  if (!isRuntimeOptionalSequence(ts, checker, unwrapped.expression, seen)) {
    return null;
  }
  return { origin: "parser-boundary fallback" };
}

function declarationInitializer(ts: typeof TypeScript, checker: TypeScript.TypeChecker, identifier: TypeScript.Identifier) {
  const symbol = checker.getSymbolAtLocation(identifier);
  const declaration = symbol?.valueDeclaration;
  if (!declaration || !ts.isVariableDeclaration(declaration)) return null;
  if (!ts.isIdentifier(declaration.name)) return null;
  return declaration.initializer ?? null;
}

function isRuntimeOptionalSequence(ts: typeof TypeScript, checker: TypeScript.TypeChecker, expression: TypeScript.Node, seen: Set<TypeScript.Node>): boolean {
  const unwrapped = unwrapExpression(ts, expression);
  if (seen.has(unwrapped)) return false;
  seen.add(unwrapped);

  if (ts.isCallExpression(unwrapped)) {
    return isParserLikeCall(ts, unwrapped);
  }
  if (ts.isBinaryExpression(unwrapped)) {
    return (
      unwrapped.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken &&
      isRuntimeOptionalSequence(ts, checker, unwrapped.left, seen)
    );
  }
  if (ts.isIdentifier(unwrapped)) {
    const initializer = declarationInitializer(ts, checker, unwrapped);
    if (initializer) {
      return isRuntimeOptionalSequence(ts, checker, initializer, seen);
    }
  }
  return isArrayLikeExtractionType(ts, checker, unwrapped);
}

function isParserLikeCall(ts: typeof TypeScript, call: TypeScript.CallExpression) {
  const callee = call.expression;
  if (ts.isPropertyAccessExpression(callee)) {
    return /^(exec|filter|flatMap|map|match|matchAll|split)$/u.test(
      callee.name.text,
    );
  }
  if (ts.isIdentifier(callee)) {
    return /(?:extract|find|match|parse|token|split)/iu.test(callee.text);
  }
  return false;
}

function isArrayLikeExtractionType(ts: typeof TypeScript, checker: TypeScript.TypeChecker, expression: TypeScript.Node) {
  const typeText = checker.typeToString(checker.getTypeAtLocation(expression));
  return /\b(?:Array|ReadonlyArray|RegExpMatchArray|string)\b|\[\]/u.test(
    typeText,
  );
}

function looksLikeNumericIndex(ts: typeof TypeScript, expression: TypeScript.Node) {
  if (!expression) return true;
  if (ts.isNumericLiteral(expression)) return true;
  return (
    ts.isPrefixUnaryExpression(expression) &&
    ts.isNumericLiteral(expression.operand)
  );
}

function unwrapExpression(ts: typeof TypeScript, expression: TypeScript.Node) {
  let current = expression;
  while (
    ts.isParenthesizedExpression(current) ||
    ts.isAsExpression(current) ||
    ts.isNonNullExpression(current)
  ) {
    current = current.expression;
  }
  return current;
}

function leadingCommentText(ts: typeof TypeScript, node: TypeScript.Node) {
  const sourceFile = node.getSourceFile();
  const fullText = sourceFile.getFullText();
  const ranges =
    ts.getLeadingCommentRanges(fullText, node.getFullStart()) ?? [];
  return ranges.map((range) => fullText.slice(range.pos, range.end)).join(" ");
}

/** What the type alone says about a guarded value: `impossible` when it holds no null or undefined. */
export function getNullishStatus(ts: typeof TypeScript, checker: TypeScript.TypeChecker, expression: TypeScript.Node) {
  const type = checker.getTypeAtLocation(expression);
  const members = type.isUnion() ? type.types : [type];
  const uncertain = members.some(
    (member) =>
      (member.flags &
        (ts.TypeFlags.Any |
          ts.TypeFlags.Unknown |
          ts.TypeFlags.TypeParameter)) !==
      0,
  );
  if (uncertain) return "unknown";
  const containsNullish = members.some(
    (member) =>
      (member.flags & (ts.TypeFlags.Null | ts.TypeFlags.Undefined)) !== 0,
  );
  return containsNullish ? "possible" : "impossible";
}

// Confidence as a score plus a plain-English reason and risk (Phase 4). The
// numeric `score` preserves the prior return value so ranking/queueing are
// unchanged; reason/risk explain it in human terms for the report.
export function confidenceFor(metrics: SinkMetrics, defenses: DefenseRecord[]) {
  if (metrics.unknownEdgeCount > 0) {
    return {
      score: 72,
      reason: "Path contains unresolved (dynamic or external) hops.",
      risk: "medium; verify the unknown edge before editing.",
    };
  }
  if (defenses.some((defense) => defense.verdict === "unknown")) {
    return {
      score: 80,
      reason: "A guard's type is too loose to evaluate statically.",
      risk: "low–medium; confirm the guard is still needed.",
    };
  }
  if (metrics.impossibleDefenseCount > 0) {
    return {
      score: 99,
      reason: "Single file, direct JSX sink, all hops statically resolved.",
      risk: "low; behavior-preserving extraction likely.",
    };
  }
  return {
    score: 88,
    reason: "All hops statically resolved within one file.",
    risk: "low.",
  };
}

export function safeTypeText(value: string = "") {
  return value || "unknown";
}
