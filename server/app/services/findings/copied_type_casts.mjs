// srcly's type-checked rules for one tsconfig, on one Program:
// `copied-type-cast` (a cast onto a same-name copy of the operand's type) and
// `dead-nullish-fallback` (a `??` or `?.` on a value whose type has no null or undefined).
// Run by copied_type_casts.py: node copied_type_casts.mjs <tsconfig> <scope dir>
// It loads the project's own `typescript` (resolved from the tsconfig), so the
// checker sees the project the way its tsc does. Prints one JSON object.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const realpath = (file) => {
  try {
    return fs.realpathSync(file);
  } catch {
    return path.resolve(file);
  }
};

const [configPath, scopeDir, ...flags] = process.argv.slice(2);
// The package checks with tsgo or a newer TypeScript: an option (TS5023, TS5025) or option value (TS6046)
// this TypeScript does not know is left out, as tsc leaves it out, and the rest of the config is read.
const unknownOptionCodes = flags.includes("--allow-unknown-options") ? new Set([5023, 5025, 6046]) : new Set();
let ts;
try {
  ts = createRequire(path.resolve(configPath))("typescript");
} catch {
  console.log(JSON.stringify({ error: "the project has no `typescript` package" }));
  process.exit(0);
}

const configError = [];
const config = ts.getParsedCommandLineOfConfigFile(configPath, {}, {
  ...ts.sys,
  onUnRecoverableConfigFileDiagnostic: (d) => configError.push(ts.flattenDiagnosticMessageText(d.messageText, " ")),
});
// A broken config (a missing `extends` base) changes what the checker sees: N/A, not a clean 0.
// TS18003 (no inputs) is an empty project, which checks nothing.
const fatal = config?.errors.find((d) => d.code !== 18003 && !unknownOptionCodes.has(d.code));
if (fatal) configError.push(ts.flattenDiagnosticMessageText(fatal.messageText, " "));
if (!config || configError.length) {
  console.log(JSON.stringify({ error: `tsconfig: ${configError[0] ?? "unreadable"}` }));
  process.exit(0);
}
const options = { ...config.options, noEmit: true, disableSourceOfProjectReferenceRedirect: false };
const host = ts.createCompilerHost(options);
// Read a project reference's sources, as editors do, not its built `.d.ts`:
// an unbuilt reference (TS6305) would otherwise leave its types unresolved and read as a clean 0.
host.useSourceOfProjectReferenceRedirect = () => true;
const program = ts.createProgram({ rootNames: config.fileNames, options, projectReferences: config.projectReferences, host });
const checker = program.getTypeChecker();
// The scan root: a folder, or one file.
const scope = path.resolve(scopeDir);
const inScope = (file) => file === scope || file.startsWith(scope + path.sep);
const inNodeModules = (file) => file.split(/[\\/]/).includes("node_modules");
const isProjectFile = (sf) =>
  !sf.isDeclarationFile && !inNodeModules(sf.fileName) && inScope(path.resolve(sf.fileName));
// A declaration the project wrote, as opposed to one from a library or lib.d.ts.
const isOwn = (sf) =>
  !program.isSourceFileDefaultLibrary(sf) && !program.isSourceFileFromExternalLibrary(sf) && !inNodeModules(sf.fileName);

function unwrapPromise(type) {
  if (type.getSymbol()?.getName() !== "Promise") return null;
  const args = checker.getTypeArguments(type);
  return args?.length === 1 ? args[0] : null;
}

const isLibPromise = (sym) =>
  sym?.getName() === "Promise" &&
  !!sym.declarations?.length &&
  sym.declarations.every((d) => program.isSourceFileDefaultLibrary(d.getSourceFile()));

// Only these declare a type with a name another file can copy.
const NAMED = ts.SymbolFlags.TypeAlias | ts.SymbolFlags.Interface | ts.SymbolFlags.Class | ts.SymbolFlags.Enum;

// The named declaration behind a type: its alias (`type X = …`) or its
// class/interface/enum symbol. An enum member (`Status.Ready`, or the one
// member of a one-member enum) stands for its enum. Anonymous object types,
// type parameters and anything else are left out.
function named(type) {
  if (type.flags & ts.TypeFlags.TypeParameter) return null;
  return declared(type.aliasSymbol ?? type.getSymbol());
}

// A type as written: `as Other` names `Other` even when `type Other = Doc`
// folds to `Doc` in the checker, and so does `as import("./view").Other`.
// Imports resolve to what they bind.
function written(typeNode) {
  while (ts.isParenthesizedTypeNode(typeNode)) typeNode = typeNode.type;
  let name;
  if (ts.isTypeReferenceNode(typeNode)) name = typeNode.typeName;
  else if (ts.isImportTypeNode(typeNode) && !typeNode.isTypeOf && typeNode.qualifier) name = typeNode.qualifier;
  else return null;
  if (ts.isQualifiedName(name)) name = name.right;
  let sym = checker.getSymbolAtLocation(name);
  if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym);
  return declared(sym);
}

// The operand's type as its producer wrote it: the annotation of the variable,
// parameter or property it reads, or the return type of the function it calls.
// `type Id = number` folds to a nameless `number`; the annotation still says `Id`.
// A receiver that names one value: `a`, `this`, `a.b`. `(flag ? a : b).id` may collapse two receivers into one.
const plain = (e) =>
  ts.isIdentifier(e) || e.kind === ts.SyntaxKind.ThisKeyword || (ts.isPropertyAccessExpression(e) && plain(e.expression));

// A receiver whose type is a union (`u: A | B`) has one producer per member; the checker's
// symbol for `u.id` carries only the first member's declaration.
const oneReceiver = (e) => plain(e) && !checker.getTypeAtLocation(e).isUnion();

function produced(expr, depth = 0) {
  while (ts.isParenthesizedExpression(expr) || ts.isNonNullExpression(expr)) expr = expr.expression;
  let decl;
  if (ts.isCallExpression(expr) || ts.isNewExpression(expr)) {
    // Only a callee that names one function: `(flag ? f : g)()` has two producers.
    decl = checker.getResolvedSignature(expr)?.declaration;
    if (ts.isPropertyAccessExpression(expr.expression) && !oneReceiver(expr.expression.expression)) return null;
    const callee = ts.isPropertyAccessExpression(expr.expression) ? expr.expression.name : expr.expression;
    let sym = ts.isIdentifier(callee) ? checker.getSymbolAtLocation(callee) : undefined;
    if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym);
    if (!decl || !sym?.declarations?.includes(decl)) return null;
  } else {
    const at = ts.isPropertyAccessExpression(expr) && oneReceiver(expr.expression) ? expr.name : ts.isIdentifier(expr) ? expr : null;
    let sym = at && checker.getSymbolAtLocation(at);
    if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym);
    decl = sym?.valueDeclaration;
    // An unannotated const (`const id = nextId()`) holds what its initializer produced.
    const constant = decl && ts.isVariableDeclaration(decl) && (ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const) !== 0;
    if (constant && !decl.type && decl.initializer && depth < 8) {
      if (checker.getTypeAtLocation(decl.initializer) !== checker.getTypeAtLocation(expr)) return null;
      return produced(decl.initializer, depth + 1);
    }
  }
  if (!decl?.type) return null;
  // An optional read (`row?.id`, `id?: Id`) or a narrowing gives the operand another type than the annotation's.
  if (checker.getTypeFromTypeNode(decl.type) !== checker.getTypeAtLocation(expr)) return null;
  return written(decl.type);
}

function declared(sym) {
  if (sym && sym.flags & ts.SymbolFlags.EnumMember) sym = sym.parent;
  const decl = sym?.declarations?.[0];
  if (!sym || !decl || !(sym.flags & NAMED)) return null;
  const sf = decl.getSourceFile();
  return {
    sym,
    name: sym.getName(),
    file: path.resolve(sf.fileName),
    real: realpath(sf.fileName),
    line: sf.getLineAndCharacterOfPosition(decl.getStart(sf)).line + 1,
    own: isOwn(sf),
  };
}

// -- dead-nullish-fallback ---------------------------------------------------

// A type that may hold null or undefined at run time, or that the checker cannot pin down.
const MAYBE =
  ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.Null | ts.TypeFlags.Undefined | ts.TypeFlags.Void |
  ts.TypeFlags.TypeParameter | ts.TypeFlags.IndexedAccess | ts.TypeFlags.Conditional | ts.TypeFlags.Never |
  ts.TypeFlags.Substitution;
const mayHold = (t, flags) => !!(t.flags & flags) || ((t.isUnion() || t.isIntersection()) && t.types.some((part) => mayHold(part, flags)));
const maybeNull = (t) => mayHold(t, MAYBE);

const unwrap = (e) => {
  while (ts.isParenthesizedExpression(e) || ts.isAwaitExpression(e)) e = e.expression;
  return e;
};
const isCast = (e) => ts.isAsExpression(e) || ts.isTypeAssertionExpression(e) || ts.isNonNullExpression(e) || ts.isSatisfiesExpression?.(e);

const symbolOf = (e) => {
  let sym = checker.getSymbolAtLocation(ts.isPropertyAccessExpression(e) ? e.name : e);
  if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym);
  return sym;
};
// A lib.d.ts member (`window.matchMedia`, `navigator.clipboard`) may be missing at run time: a feature check.
const fromLib = (sym) =>
  !!sym?.declarations?.length && sym.declarations.every((d) => program.isSourceFileDefaultLibrary(d.getSourceFile()));
const isDirective = (s) => ts.isExpressionStatement(s) && ts.isStringLiteral(s.expression) && s.expression.text === "use server";
// A parameter of a "use server" function arrives from the client with no check that it matches its type.
function serverInput(decl) {
  while (ts.isBindingElement(decl)) decl = decl.parent.parent; // `{ filter }: Input` is part of its parameter
  if (!ts.isParameter(decl)) return false;
  const fn = decl.parent;
  const body = fn.body && ts.isBlock(fn.body) ? fn.body.statements : [];
  return body.some(isDirective) || decl.getSourceFile().statements.some(isDirective);
}

// A declaration asserted with `!` (`let ref!: T`, `el!: T` in a class) can still be unset.
const asserted = (decl) => !!decl && (ts.isVariableDeclaration(decl) || ts.isPropertyDeclaration(decl)) && !!decl.exclamationToken;
// lib.d.ts calls whose declared result leaves out a value they can return: `JSON.stringify(undefined)` is undefined.
const LYING_LIB_CALLS = new Set(["JSON.stringify"]);
const OPTIONAL = (e) => !!e.questionDotToken;
// Matched by declaration, through `globalThis.JSON.stringify` and `const encode = JSON.stringify`.
function lyingCallee(callee, depth = 0) {
  const sym = symbolOf(callee);
  if (fromLib(sym) && LYING_LIB_CALLS.has(checker.getFullyQualifiedName(sym))) return true;
  const decl = ts.isIdentifier(callee) ? sym?.valueDeclaration : null;
  return !!decl && depth < 8 && ts.isVariableDeclaration(decl) && !!decl.initializer && lyingCallee(unwrap(decl.initializer), depth + 1);
}
// With `allowJs` and no `checkJs`, unchecked JavaScript can pass anything to an exported function.
const uncheckedCallers = !!options.allowJs && !options.checkJs;
// Exported with a modifier, by name (`export { read }`), or as a method of an exported class.
const exported = (fn) => {
  const owner = (ts.isMethodDeclaration(fn) || ts.isConstructorDeclaration(fn)) && ts.isClassLike(fn.parent) ? fn.parent : fn;
  const holder = ts.isVariableDeclaration(owner.parent) ? owner.parent.parent.parent : owner;
  if ((ts.getCombinedModifierFlags(holder) & ts.ModifierFlags.Export) !== 0) return true;
  const name = ts.isVariableDeclaration(owner.parent) ? owner.parent.name : owner.name;
  const sym = name && checker.getSymbolAtLocation(name);
  const mod = checker.getSymbolAtLocation(fn.getSourceFile());
  if (!sym || !mod) return false;
  return checker.getExportsOfModule(mod).some((e) => (e.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(e) : e) === sym);
};
const isFnExpr = (a) => ts.isArrowFunction(a) || ts.isFunctionExpression(a);
// The functions a call can run: a local function (every overload's implementation), the callbacks
// a local value was made from (`const group = createMemo(() => rows[0])`), an object property's
// function (`helpers.head`), and through an alias (`const pick = first`).
function bodiesOf(callee, depth = 0) {
  const out = [];
  for (const decl of symbolOf(callee)?.declarations ?? []) {
    if (!isOwn(decl.getSourceFile())) continue;
    if (ts.isFunctionLike(decl)) {
      if (decl.body) out.push(decl);
      continue;
    }
    const holds = ts.isVariableDeclaration(decl) || ts.isPropertyAssignment(decl) || ts.isPropertyDeclaration(decl);
    const init = holds && decl.initializer ? unwrap(decl.initializer) : null;
    if (!init) continue;
    if (ts.isFunctionLike(init)) out.push(init);
    else if (ts.isCallExpression(init)) out.push(...init.arguments.filter(isFnExpr));
    else if ((ts.isIdentifier(init) || ts.isPropertyAccessExpression(init)) && depth < 8) out.push(...bodiesOf(init, depth + 1));
  }
  return out;
}
// A call whose declared result is a type parameter that one of its callbacks returns
// (`untrack<T>(fn: () => T): T`, `batch`, `useMemo`): the result is what that callback returns.
function passedThrough(call) {
  const decl = checker.getResolvedSignature(call)?.declaration;
  const ret = decl?.type;
  if (!decl?.typeParameters || !ret || !ts.isTypeReferenceNode(ret) || !ts.isIdentifier(ret.typeName)) return [];
  const t = ret.typeName.text;
  if (!decl.typeParameters.some((p) => p.name.text === t)) return [];
  const out = [];
  decl.parameters.forEach((param, i) => {
    const fn = param.type && ts.isFunctionTypeNode(param.type) ? param.type : null;
    const r = fn?.type;
    if (!r || !ts.isTypeReferenceNode(r) || !ts.isIdentifier(r.typeName) || r.typeName.text !== t) return;
    const arg = call.arguments[i] && unwrap(call.arguments[i]);
    if (!arg) return;
    if (isFnExpr(arg)) out.push(arg);
    else if (ts.isIdentifier(arg) || ts.isPropertyAccessExpression(arg)) out.push(...bodiesOf(arg));
  });
  return out;
}
// The names that `[doc] = rows` and `({ doc } = src)` write.
function patternTargets(n) {
  if (ts.isBinaryExpression(n)) return patternTargets(n.left); // `[doc = fallback]`
  if (ts.isSpreadElement(n) || ts.isSpreadAssignment(n)) return patternTargets(n.expression);
  if (ts.isPropertyAssignment(n)) return patternTargets(n.initializer);
  if (ts.isArrayLiteralExpression(n)) return n.elements.flatMap(patternTargets);
  if (ts.isObjectLiteralExpression(n)) return n.properties.flatMap(patternTargets);
  return ts.isIdentifier(n) || ts.isShorthandPropertyAssignment(n) ? [n] : [];
}
// Every write to a `let` or `var` in its file: where it is, and the right-hand side (`doc = JSON.parse(text)`),
// or no value for a write through a pattern, which is a lookup.
const WRITES = new Set([ts.SyntaxKind.EqualsToken, ts.SyntaxKind.QuestionQuestionEqualsToken, ts.SyntaxKind.BarBarEqualsToken, ts.SyntaxKind.AmpersandAmpersandEqualsToken]);
const writesByFile = new Map();
function writesTo(sym, sf) {
  let byName = writesByFile.get(sf);
  if (!byName) {
    byName = new Map();
    const stack = [sf];
    while (stack.length) {
      const n = stack.pop();
      if (ts.isBinaryExpression(n) && WRITES.has(n.operatorToken.kind) && ts.isIdentifier(n.left)) {
        const target = symbolOf(n.left);
        if (target) byName.set(target, [...(byName.get(target) ?? []), { at: n, value: n.right }]);
      } else if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.EqualsToken) {
        for (const name of patternTargets(n.left)) {
          const target = ts.isShorthandPropertyAssignment(name) ? checker.getShorthandAssignmentValueSymbol(name) : symbolOf(name);
          if (target) byName.set(target, [...(byName.get(target) ?? []), { at: n, value: null }]);
        }
      }
      n.forEachChild((c) => { stack.push(c); });
    }
    writesByFile.set(sf, byName);
  }
  return byName.get(sym) ?? [];
}
// A member that only a module augmentation declares (`declare module "x" { interface Storage { image: … } }`
// in a module file) says a plugin's type is loaded, not that the plugin is installed.
function augmentationOnly(sym) {
  const inAugmentation = (d) => {
    for (let n = d.parent; n; n = n.parent)
      if (ts.isModuleDeclaration(n) && ts.isExternalModule(n.getSourceFile()) && (ts.isStringLiteral(n.name) || n.flags & ts.NodeFlags.GlobalAugmentation)) return true;
    return false;
  };
  return !!sym?.declarations?.length && sym.declarations.every(inAugmentation);
}
// An explicit stack and a work limit: a deep body (2,500 concatenated strings) must not overflow.
const RETURN_WORK = 5000;
function returnsUnproven(fn, depth) {
  if (!fn.body) return false;
  if (!ts.isBlock(fn.body)) return unproven(fn.body, depth);
  const stack = [fn.body];
  for (let work = 0; stack.length; work++) {
    if (work > RETURN_WORK) return true;
    const n = stack.pop();
    if (n !== fn.body && ts.isFunctionLike(n)) continue;
    if (ts.isReturnStatement(n) && n.expression && unproven(n.expression, depth)) return true;
    n.forEachChild((c) => { stack.push(c); });
  }
  return false;
}

// The value comes from an index or record lookup (the checker drops `undefined` there unless
// `noUncheckedIndexedAccess` is on), through a cast or an `any`, from a lib.d.ts member or a
// value an optional call on one returned, from a `!`-asserted declaration, or from a
// "use server" parameter. The walk is memoized per node and bounded: a cycle or a walk
// past the budget counts as unproven.
// `direct` asks about the guarded value itself; without it, about an object the guard reads through.
const proven = { true: new Map(), false: new Map() };
const BUDGET = 64;
// The folders `file_classes.py` calls tests.
const TEST_FILE = /(^|[\\/])(__tests__|tests?|e2e|specs?)[\\/]|\.(test|spec)\.[cm]?[jt]sx?$/;

// `rows[0]` on a tuple whose type has that element (`[Doc, ...Doc[]]`) is not a lookup that can miss.
function fixedElement(e) {
  while (ts.isParenthesizedExpression(e)) e = e.expression;
  if (!ts.isElementAccessExpression(e) || !ts.isNumericLiteral(e.argumentExpression)) return false;
  const t = checker.getTypeAtLocation(e.expression);
  return !!checker.isTupleType?.(t) && Number(e.argumentExpression.text) < (t.target?.minLength ?? 0);
}
// What the checks around a read prove about it. `proves(cond, e, truth)`: the part of `cond` that, once `cond` is
// `truth`, says that `e` holds a value; null when nothing does. A read through it (`e.kind`) says so whatever it
// gives, since a missing `e` throws. A check is proof when all three hold:
//   1. it leaves out every missing value `e` can have (`!== undefined` leaves null);
//   2. it does not rest on another value that may be missing (`rows[0] === other[0]`);
//   3. nothing that can change `e` runs between the part it returns and the read (`holdingCheck`, `staleCheck`).
const rootOf = (e) => {
  while (ts.isPropertyAccessExpression(e) || ts.isElementAccessExpression(e)) e = unwrap(e.expression);
  return ts.isIdentifier(e) ? symbolOf(e) : null;
};
const sameText = (n, e) => n.kind === e.kind && n.getText() === e.getText() && rootOf(n) === rootOf(e);
const isNothing = (n) => n.kind === ts.SyntaxKind.NullKeyword || (ts.isIdentifier(n) && n.text === "undefined");
function readsThrough(n, e) {
  for (let c = n; ts.isPropertyAccessExpression(c) || ts.isElementAccessExpression(c) || ts.isCallExpression(c); ) {
    const optional = !!c.questionDotToken;
    const read = c;
    c = unwrap(c.expression);
    if (sameText(c, e)) return { read, optional };
  }
  return null;
}
// The type before any check narrowed it; a lookup's is its list's element type.
function uncheckedType(e) {
  if (!ts.isElementAccessExpression(e)) return declaredType(e) ?? checker.getTypeAtLocation(e);
  const owner = checker.getTypeAtLocation(e.expression);
  const prop = ts.isStringLiteralLike(e.argumentExpression) || ts.isNumericLiteral(e.argumentExpression) ? owner.getProperty(e.argumentExpression.text) : null;
  return prop ? checker.getTypeOfSymbol(prop) : (owner.getNumberIndexType() ?? owner.getStringIndexType() ?? checker.getTypeAtLocation(e));
}
// With `trust`, an equality counts whatever its other side is, as TypeScript has it (`lostByTrust`).
function proves(cond, e, truth, depth = 0, trust = false) {
  const c = unwrap(cond);
  if (ts.isPrefixUnaryExpression(c) && c.operator === ts.SyntaxKind.ExclamationToken) return proves(c.operand, e, !truth, depth, trust);
  if (ts.isBinaryExpression(c)) {
    const K = ts.SyntaxKind;
    const op = c.operatorToken.kind;
    if (op === K.AmpersandAmpersandToken || op === K.BarBarToken) {
      const left = proves(c.left, e, truth, depth, trust), right = proves(c.right, e, truth, depth, trust);
      // Both sides ran: the right one is the later proof. Otherwise only one side may have decided it: both must prove it.
      return truth === (op === K.AmpersandAmpersandToken) ? right ?? left : right && left;
    }
    if (op === K.InstanceOfKeyword) return truth && sameText(unwrap(c.left), e) ? c.left : null;
    const same = [K.EqualsEqualsToken, K.EqualsEqualsEqualsToken].includes(op);
    if (!same && ![K.ExclamationEqualsToken, K.ExclamationEqualsEqualsToken].includes(op)) return null;
    const strict = [K.EqualsEqualsEqualsToken, K.ExclamationEqualsEqualsToken].includes(op);
    const [value, other] = isNothing(unwrap(c.left)) ? [unwrap(c.right), unwrap(c.left)] : [unwrap(c.left), unwrap(c.right)];
    if (isNothing(other)) {
      const through = readsThrough(value, e);
      // `!== null` leaves `undefined`, which is what a lookup that misses gives.
      if (same === truth || (strict && other.kind === K.NullKeyword)) return null;
      if (through?.optional) return through.read;
      return sameText(value, e) && !(strict && mayHold(uncheckedType(e), MAYBE & ~(ts.TypeFlags.Undefined | ts.TypeFlags.Void))) ? value : null;
    }
    return same === truth ? equals(value, other, e, strict, depth, trust) ?? equals(other, value, e, strict, depth, trust) : null;
  }
  if (sameText(c, e)) return truth ? c : null;
  // `const same = item?.from === id; if (same) …`: TypeScript reads the check through the name when the value cannot change.
  const named = ts.isIdentifier(c) ? symbolOf(c)?.valueDeclaration : null;
  if (named && ts.isVariableDeclaration(named) && !named.type && named.initializer && ts.getCombinedNodeFlags(named) & ts.NodeFlags.Const)
    return depth <= BUDGET && fixed(e) ? proves(named.initializer, e, truth, depth + 1, trust) : null;
  if (ts.isCallExpression(c) && truth) {
    const predicate = checker.getTypePredicateOfSignature?.(checker.getResolvedSignature(c));
    const arg = predicate?.type && !maybeNull(predicate.type) && c.arguments[predicate.parameterIndex];
    if (arg && sameText(unwrap(arg), e)) return c;
  }
  const through = readsThrough(c, e);
  return through && (truth || !through.optional) ? through.read : null;
}
// What `value === other` says about `e`, which `value` is or reads through.
function equals(value, other, e, strict, depth, trust) {
  const through = readsThrough(value, e);
  // A missing `e` gives `e?.x` undefined, which is never `=== null`.
  const missing = strict && through ? MAYBE & ~ts.TypeFlags.Null : MAYBE;
  if (!trust && mayHold(checker.getTypeAtLocation(other), missing)) return null;
  if (ts.isTypeOfExpression(value)) return sameText(unwrap(value.expression), e) && ts.isStringLiteralLike(other) && !["undefined", "object"].includes(other.text) ? value : null;
  if (through && !through.optional) return through.read;
  if (!through && !sameText(value, e)) return null;
  return trust || fixedElement(other) || (depth <= BUDGET && !unproven(other, depth, true)) ? through?.read ?? value : null;
}
// Nothing can write to the value after its first check: a name with no write, or a `readonly` property of one.
function fixed(e) {
  if (ts.isPropertyAccessExpression(e)) return !changeable(e) && fixed(unwrap(e.expression));
  return e.kind === ts.SyntaxKind.ThisKeyword || (ts.isIdentifier(e) && !writesTo(symbolOf(e), e.getSourceFile()).length);
}
const leaves = (s) => {
  const last = ts.isBlock(s) ? s.statements[s.statements.length - 1] : s;
  return !!last && (ts.isReturnStatement(last) || ts.isThrowStatement(last) || ts.isContinueStatement(last) || ts.isBreakStatement(last));
};
function writesText(node, e) {
  const stack = [node];
  while (stack.length) {
    const n = stack.pop();
    if (ts.isBinaryExpression(n) && n.operatorToken.kind >= ts.SyntaxKind.FirstAssignment && n.operatorToken.kind <= ts.SyntaxKind.LastAssignment) {
      const target = unwrap(n.left).getText();
      if (e.getText() === target || e.getText().startsWith(`${target}.`)) return true;
    }
    n.forEachChild((c) => { stack.push(c); });
  }
  return false;
}
// The proof in the nearest condition of this function that must hold for control to be at `e`; null when there is none.
function controllingCheck(e, depth = 0, trust = false) {
  for (let n = e, p = e.parent; p && !ts.isFunctionLike(n); n = p, p = p.parent) {
    let cond = null, truth = true;
    if (ts.isIfStatement(p) && n !== p.expression) [cond, truth] = [p.expression, n === p.thenStatement];
    else if (ts.isConditionalExpression(p) && n !== p.condition) [cond, truth] = [p.condition, n === p.whenTrue];
    else if (ts.isBinaryExpression(p) && n === p.right && p.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken) cond = p.left;
    else if (ts.isBinaryExpression(p) && n === p.right && p.operatorToken.kind === ts.SyntaxKind.BarBarToken) [cond, truth] = [p.left, false];
    else if (ts.isWhileStatement(p) && n === p.statement) cond = p.expression;
    else if (ts.isForStatement(p) && (n === p.statement || n === p.incrementor)) cond = p.condition ?? null;
    const proof = ts.isCaseClause(p) && n !== p.expression ? caseProof(p, e, depth, trust) : cond && proves(cond, e, truth, depth, trust);
    if (proof) return proof;
    if (!ts.isBlock(p) && !ts.isSourceFile(p) && !ts.isCaseOrDefaultClause(p)) continue;
    for (let i = p.statements.indexOf(n) - 1; i >= 0; i--) {
      const s = p.statements[i];
      if (writesText(s, e)) return null;
      if (!ts.isIfStatement(s)) continue;
      const after = (leaves(s.thenStatement) && proves(s.expression, e, false, depth, trust)) || (s.elseStatement && leaves(s.elseStatement) && proves(s.expression, e, true, depth, trust));
      if (after) return after;
    }
  }
  return null;
}
// `case "a":` proves what `subject === "a"` does, when each case that falls through to it does too.
function caseProof(clause, e, depth, trust) {
  const clauses = clause.parent.clauses;
  let proof = null;
  for (let i = clauses.indexOf(clause); i >= 0; i--) {
    const c = clauses[i];
    if (c !== clause && c.statements.length && leaves(c.statements[c.statements.length - 1])) break;
    const one = ts.isCaseClause(c) ? equals(unwrap(clause.parent.parent.expression), unwrap(c.expression), e, true, depth, trust) : null;
    if (!one) return null;
    proof ??= one;
  }
  return proof;
}
// Did `e` lose its null only by an equality that does not prove it? After `item?.from === ids[0]` the checker drops
// the null of `item`, though both sides can be missing. `e.x` (no `?.`) throws on a missing `e`, so what it gives is there.
function lostByTrust(e, depth) {
  const p = e.parent;
  if ((ts.isPropertyAccessExpression(p) || ts.isElementAccessExpression(p)) && p.expression === e && !OPTIONAL(p)) return false;
  const declaredAs = declaredType(e);
  if (!declaredAs || !maybeNull(declaredAs) || maybeNull(checker.getTypeAtLocation(e))) return false;
  if (depth > BUDGET) return true;
  const check = controllingCheck(e, depth, true);
  if (!check || controllingCheck(e, depth)) return false;
  // The check may name a value that was already known, by a check or a write that this walk does not see.
  let first = check;
  while (first && !sameText(first, e)) first = first.expression && unwrap(first.expression);
  return !first || maybeNull(checker.getTypeAtLocation(first)) || lostByTrust(first, depth + 1);
}
// The project's calls by the symbol they call, test files left out: a test's `{} as Doc` says nothing about the app.
let callsBySymbol = null;
function callsOf(sym) {
  if (!callsBySymbol) {
    callsBySymbol = new Map();
    for (const sf of program.getSourceFiles()) {
      if (sf.isDeclarationFile || !isOwn(sf) || TEST_FILE.test(sf.fileName)) continue;
      const stack = [sf];
      while (stack.length) {
        const n = stack.pop();
        if (ts.isCallExpression(n)) {
          const callee = symbolOf(unwrap(n.expression));
          if (callee) callsBySymbol.set(callee, [...(callsBySymbol.get(callee) ?? []), n]);
        }
        n.forEachChild((c) => { stack.push(c); });
      }
    }
  }
  return callsBySymbol.get(sym) ?? [];
}
// `select(rows[0])`: a parameter is as unproven as what a caller passes. A parameter reached again through
// its own recursion adds nothing, so answers found while a trace is open are not kept.
const TRACE_WORK = 2000;
const tracing = new Set();
const params = { true: new Map(), false: new Map() };
let traceWork = 0;
// A caller's check proves the value is there, not that it has the shape its type says: past the check a lookup
// (`rows[0]`) is as good as what it reads from, and a cast is still a cast.
function presentUnproven(arg, depth) {
  let e = arg;
  while (ts.isParenthesizedExpression(e)) e = e.expression;
  if (checker.getTypeAtLocation(e).flags & ts.TypeFlags.Any) return true; // an element of an `any[]`
  if (ts.isElementAccessExpression(e)) return unproven(e.expression, depth);
  const decl = ts.isIdentifier(e) ? symbolOf(e)?.valueDeclaration : null;
  if (decl && ts.isVariableDeclaration(decl) && ts.isIdentifier(decl.name) && decl.initializer && ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const && !fromLib(symbolOf(e)))
    return depth > BUDGET || presentUnproven(decl.initializer, depth + 1);
  return unproven(e, depth);
}
function argumentUnproven(param, depth, direct) {
  if (params[direct].has(param)) return params[direct].get(param);
  if (tracing.has(param) || param.dotDotDotToken) return false;
  const fn = param.parent;
  const holder = fn.name ?? ((ts.isVariableDeclaration(fn.parent) || ts.isPropertyAssignment(fn.parent) || ts.isPropertyDeclaration(fn.parent)) ? fn.parent.name : null);
  const sym = holder && checker.getSymbolAtLocation(holder);
  if (!sym) return false;
  if (!tracing.size) traceWork = 0;
  tracing.add(param);
  const at = fn.parameters.filter((p) => p.name.getText() !== "this").indexOf(param);
  const answer = callsOf(sym).some((call) => {
    if (++traceWork > TRACE_WORK) return true;
    if (call.arguments.slice(0, at + 1).some(ts.isSpreadElement)) return true;
    const arg = call.arguments[at];
    if (!arg || fixedElement(arg)) return false;
    if (holdingCheck(unwrap(arg), depth)) return !direct && presentUnproven(arg, depth);
    return unproven(arg, depth, direct) || (direct && staleCheck(arg, depth));
  });
  tracing.delete(param);
  if (answer || !tracing.size) params[direct].set(param, answer);
  return answer;
}
function unproven(expr, depth = 0, direct = false) {
  let top = expr;
  while (ts.isParenthesizedExpression(top)) top = top.expression;
  const known = proven[direct];
  if (known.has(top)) return known.get(top);
  if (depth > BUDGET) return true;
  known.set(top, true); // a cycle reads as unproven
  const answer = walk(top, depth + 1, direct);
  if (answer || !tracing.size) known.set(top, answer);
  else known.delete(top);
  return answer;
}

function walk(e, depth, direct) {
  // `a[i] ?? b ?? c`, `ok ? a[i] : b`: the value is one of the parts.
  const LOGICAL = [ts.SyntaxKind.QuestionQuestionToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.AmpersandAmpersandToken];
  if (ts.isBinaryExpression(e) && LOGICAL.includes(e.operatorToken.kind))
    return unproven(e.left, depth, direct) || unproven(e.right, depth, direct);
  if (ts.isConditionalExpression(e)) return unproven(e.whenTrue, depth, direct) || unproven(e.whenFalse, depth, direct);
  if (isCast(e) && !ts.isSatisfiesExpression?.(e)) return true;
  if (ts.isElementAccessExpression(e)) return true;
  if (checker.getTypeAtLocation(e).flags & ts.TypeFlags.Any) return true;
  if ((ts.isIdentifier(e) || ts.isPropertyAccessExpression(e)) && lostByTrust(e, depth)) return true;
  // Checked after the `any` test: `await response.json()` is `any`, its operand is `Promise<any>`.
  if (ts.isAwaitExpression(e)) return unproven(e.expression, depth);
  if (ts.isPropertyAccessExpression(e)) {
    const sym = symbolOf(e);
    if (fromLib(sym) || sym?.declarations?.some(asserted) || augmentationOnly(sym)) return true;
    // A class field reads its initializer: `data = JSON.parse(text)`.
    const field = sym?.valueDeclaration;
    if (field && ts.isPropertyDeclaration(field) && field.initializer && unproven(field.initializer, depth)) return true;
    const owner = checker.getTypeAtLocation(e.expression);
    const parts = owner.isUnion() ? owner.types : [owner];
    if (parts.some((t) => !t.getProperty(e.name.text) && (t.getStringIndexType() || t.getNumberIndexType()))) return true;
    return unproven(e.expression, depth);
  }
  if (ts.isCallExpression(e)) {
    const callee = unwrap(e.expression);
    if (lyingCallee(callee)) return true;
    // `window.matchMedia?.(q)`, `handlers[name]?.()`: the callee may be missing, so the result may be undefined.
    if ((OPTIONAL(e) || e.flags & ts.NodeFlags.OptionalChain) && unproven(callee, depth)) return true;
    // A local function, or a memo made from a callback, returns what its return statements give.
    if (bodiesOf(callee).some((fn) => returnsUnproven(fn, depth))) return true;
    if (passedThrough(e).some((fn) => returnsUnproven(fn, depth))) return true;
    // Otherwise the result comes from the function; only a receiver that came from a lookup or a cast
    // is in doubt. A lib receiver (`window.x()`, `Math.max()`) or method (`rows.map()`) is not.
    const receiver = ts.isPropertyAccessExpression(callee) ? unwrap(callee.expression) : null;
    if (!receiver || ((ts.isIdentifier(receiver) || ts.isPropertyAccessExpression(receiver)) && fromLib(symbolOf(receiver)))) return false;
    return unproven(receiver, depth);
  }
  if (ts.isNonNullExpression(e) || ts.isSatisfiesExpression?.(e)) return unproven(e.expression, depth);
  if (ts.isIdentifier(e)) {
    const sym = symbolOf(e);
    if (fromLib(sym)) return true;
    const decl = sym?.valueDeclaration;
    if (!decl) return false;
    if (asserted(decl) || serverInput(decl)) return true;
    let param = decl;
    while (ts.isBindingElement(param)) param = param.parent.parent;
    if (uncheckedCallers && ts.isParameter(param) && exported(param.parent)) return true;
    // `function read(name = env.NAME)`: the default is one of the values.
    if (ts.isParameter(decl) && decl.initializer && unproven(decl.initializer, depth)) return true;
    if (ts.isParameter(decl) && argumentUnproven(decl, depth, direct)) return true;
    // A `let` or `var` holds whatever was last written to it.
    if (ts.isVariableDeclaration(decl) && !(ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const) && writesTo(sym, decl.getSourceFile()).some((w) => !w.value || unproven(w.value, depth)))
      return true;
    if (ts.isBindingElement(decl)) {
      // `const [first] = rows` is an index lookup by another name; `const { a } = src` reads `src`.
      if (ts.isArrayBindingPattern(decl.parent)) return true;
      // `{ a = docs.missing }`: the default is one of the values.
      if (decl.initializer && unproven(decl.initializer, depth)) return true;
      // `const { title } = record` with `record: Record<string, string>` is a key lookup.
      const key = (decl.propertyName ?? decl.name).getText();
      const source = checker.getTypeAtLocation(decl.parent);
      const parts = source.isUnion() ? source.types : [source];
      if (parts.some((t) => !t.getProperty(key) && (t.getStringIndexType() || t.getNumberIndexType()))) return true;
      return ts.isVariableDeclaration(param) && !!param.initializer && unproven(param.initializer, depth);
    }
    // The initializer decides even under an annotation: `const p: Payload = JSON.parse(text)`.
    return ts.isVariableDeclaration(decl) && !!decl.initializer && unproven(decl.initializer, depth, direct);
  }
  return false;
}

// -- a null check that may no longer hold ------------------------------------
//
// `if (!diff.pr) return; await save(); diff.pr?.key`: the checker keeps the narrowing over the `await`, but
// other code can clear `diff.pr` meanwhile. So can a project function called in between.
const isSuspension = (n) => ts.isAwaitExpression(n) || ts.isYieldExpression(n) || (ts.isForOfStatement(n) && !!n.awaitModifier);
// A callback given to one of these runs after the current code is done, so it changes nothing before the next line.
const LATER = new Set(["queueMicrotask", "setTimeout", "setInterval", "setImmediate", "requestAnimationFrame", "requestIdleCallback"]);
const queues = (n) => {
  const callee = unwrap(n.expression);
  return LATER.has(ts.isPropertyAccessExpression(callee) ? callee.name.text : callee.getText()) && fromLib(symbolOf(callee));
};
const runsProjectCode = (n) =>
  !(ts.isCallExpression(n) && queues(n)) &&
  (ts.isCallExpression(n) || ts.isNewExpression(n)) &&
  (!fromLib(symbolOf(unwrap(n.expression))) || !!n.arguments?.some((a) => isFnExpr(unwrap(a)) || checker.getTypeAtLocation(a).getCallSignatures().length > 0));
const containerOf = (n) => {
  let c = n.parent;
  while (c.parent && !ts.isFunctionLike(c)) c = c.parent;
  return c;
};
const isLoop = (n) => ts.isIterationStatement(n, false);
// Can code outside this function write to the value? A `const` cannot change; a local that only its own
// function writes cannot either; a property can, unless its type says `readonly`.
function changeable(e) {
  const sym = symbolOf(e);
  if (ts.isPropertyAccessExpression(e) || ts.isElementAccessExpression(e))
    return !sym?.declarations?.length || !sym.declarations.every((d) => (ts.getCombinedModifierFlags(d) & ts.ModifierFlags.Readonly) !== 0);
  const decl = sym?.valueDeclaration;
  if (!decl || (ts.isVariableDeclaration(decl) && ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const)) return false;
  const home = containerOf(e);
  return writesTo(sym, decl.getSourceFile()).some((w) => containerOf(w.at) !== home);
}
// The type the declaration gives, before any check in this function narrowed it.
function declaredType(e) {
  const sym = symbolOf(e);
  if (!sym) return null;
  return ts.isIdentifier(e) && sym.valueDeclaration ? checker.getTypeOfSymbolAtLocation(sym, sym.valueDeclaration) : checker.getTypeOfSymbol(sym);
}
// The check that proves `e` where control is at `e`, unless something can have changed `e` since.
function holdingCheck(e, depth) {
  const check = controllingCheck(e, depth);
  return check && !(changeable(e) && mayHaveChanged(e, check)) ? check : null;
}
function mayHaveChanged(e, check) {
  const text = e.getText();
  const home = containerOf(e);
  const start = e.getStart();
  let first = null;
  const breaks = [];
  const stack = [home];
  while (stack.length) {
    const n = stack.pop();
    if (n !== home && ts.isFunctionLike(n)) continue;
    if (isSuspension(n) || runsProjectCode(n)) breaks.push(n);
    if (n !== e && n.kind === e.kind && n.getEnd() <= start && n.getText() === text && (!first || n.getEnd() < first.getEnd())) first = n;
    n.forEachChild((c) => { stack.push(c); });
  }
  // The check that lets control reach `e` is the proof: a call before it changes nothing. Without one, the first mention stands in.
  first = check ?? first;
  if (!first) return true; // narrowed where this walk cannot see
  let loop = null; // the outermost loop that runs `e` again after the check
  for (let n = e.parent; n && n !== home; n = n.parent) if (isLoop(n) && !(check && check.pos >= n.pos && check.end <= n.end)) loop = n;
  return breaks.some((n) => n.getEnd() > first.getEnd() && (n.getEnd() <= start || (loop && n.getStart() >= loop.getStart() && n.getEnd() <= loop.getEnd())));
}
function staleCheck(operand, depth = 0) {
  let e = operand;
  while (ts.isParenthesizedExpression(e)) e = e.expression;
  for (let outer = true; ts.isIdentifier(e) || ts.isPropertyAccessExpression(e); outer = false) {
    const declaredAs = declaredType(e);
    // The operand itself lost its null; an object it reads through lost a union member (`state.kind === "open"`).
    const narrowed = declaredAs && (outer
      ? maybeNull(declaredAs)
      : declaredAs.isUnion() && checker.getNonNullableType(declaredAs) !== checker.getNonNullableType(checker.getTypeAtLocation(e)));
    if (narrowed && changeable(e) && mayHaveChanged(e, outer ? controllingCheck(e, depth) : null)) return true;
    if (!ts.isPropertyAccessExpression(e)) return false;
    e = unwrap(e.expression);
  }
  return false;
}

const short = (text, n) => {
  const flat = text.replace(/\s+/g, " ");
  return flat.length > n ? `${flat.slice(0, n - 1)}…` : flat;
};

function checkNullish(sf, node) {
  let operand, kind;
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken) {
    operand = node.left;
    kind = "??";
  } else if ((ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node) || ts.isCallExpression(node)) && node.questionDotToken) {
    operand = node.expression;
    kind = "?.";
  } else return;
  const type = checker.getTypeAtLocation(operand);
  if (maybeNull(type) || unproven(operand, 0, true) || staleCheck(operand)) return;
  const start = sf.getLineAndCharacterOfPosition(node.getStart(sf));
  const end = sf.getLineAndCharacterOfPosition(node.getEnd());
  fallbacks.push({
    file: path.resolve(sf.fileName),
    line: start.line + 1,
    endLine: end.line + 1,
    column: start.character + 1,
    kind,
    access: ts.isCallExpression(node) ? "call" : ts.isElementAccessExpression(node) ? "element" : "property",
    operand: short(operand.getText(sf), 60),
    type: short(checker.typeToString(type), 60),
    fallback: kind === "??" ? short(node.right.getText(sf), 40) : "",
  });
  fallbackOperands.push(operand);
}

// -- untrusted types: the second check on dead-nullish-fallback ---------------
//
// `JSON.parse(raw) as Saved` and `const s: Saved = await res.json()` give data the
// checker never saw a type for. Every type reachable from `Saved` (its property types,
// array elements, union members) can then hold a value that does not match it, so a
// `??` on such a value may guard real data. A hit whose operand reads through one is
// low confidence; the source is named.
const SCALAR =
  ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.StringLike | ts.TypeFlags.NumberLike | ts.TypeFlags.BigIntLike |
  ts.TypeFlags.BooleanLike | ts.TypeFlags.EnumLike | ts.TypeFlags.ESSymbolLike | ts.TypeFlags.Null | ts.TypeFlags.Undefined |
  ts.TypeFlags.Void | ts.TypeFlags.Never | ts.TypeFlags.TypeParameter | ts.TypeFlags.NonPrimitive;
const TYPE_BUDGET = 20000;
const libSymbol = (sym) => !!sym?.declarations?.length && sym.declarations.every((d) => !isOwn(d.getSourceFile()));
// The calls whose result is data from outside the program.
function untrustedCall(node) {
  if (!ts.isCallExpression(node) || !ts.isPropertyAccessExpression(node.expression)) return null;
  const sym = symbolOf(node.expression);
  if (!fromLib(sym)) return null;
  const name = checker.getFullyQualifiedName(sym);
  // `JSON.parse(JSON.stringify(value))` is a deep copy of a typed value, not data from outside.
  const arg = node.arguments[0] && unwrap(node.arguments[0]);
  if (name === "JSON.parse" && arg && ts.isCallExpression(arg) && lyingCallee(unwrap(arg.expression))) return null;
  if (name === "JSON.parse") return "JSON.parse";
  if (node.expression.name.text === "json" && node.arguments.length === 0) return "a response's .json()";
  return null;
}
// The source behind an untyped value: `const body = await res.json()`, `body.pr`, and the parameter of the
// `.then` after `.then((res) => res.json())`. Null when the value has a type or another origin.
const carried = new Map();
function carriedCall(expr, depth = 0) {
  const e = unwrap(expr);
  if (depth > BUDGET) return null;
  if (carried.has(e)) return carried.get(e);
  carried.set(e, null); // a cycle has no source
  const answer = origin(e, depth + 1);
  carried.set(e, answer);
  return answer;
}
const promiseStep = (e) => (ts.isCallExpression(e) && ts.isPropertyAccessExpression(e.expression) ? e.expression.name.text : "");
function origin(e, depth) {
  if (untrustedCall(e)) return e;
  if (["catch", "finally"].includes(promiseStep(e))) return carriedCall(e.expression.expression, depth);
  if (promiseStep(e) === "then") {
    const fn = e.arguments[0] && unwrap(e.arguments[0]);
    if (!fn || !isFnExpr(fn)) return null;
    if (!ts.isBlock(fn.body)) return carriedCall(fn.body, depth);
    const stack = [fn.body];
    while (stack.length) {
      const n = stack.pop();
      if (ts.isFunctionLike(n)) continue;
      const found = ts.isReturnStatement(n) && n.expression ? carriedCall(n.expression, depth) : null;
      if (found) return found;
      n.forEachChild((c) => { stack.push(c); });
    }
    return null;
  }
  if (!(checker.getTypeAtLocation(e).flags & ts.TypeFlags.Any)) return null;
  if (ts.isPropertyAccessExpression(e) || ts.isElementAccessExpression(e)) return carriedCall(e.expression, depth);
  if (!ts.isIdentifier(e)) return null;
  let decl = symbolOf(e)?.valueDeclaration;
  while (decl && ts.isBindingElement(decl)) decl = decl.parent.parent;
  if (!decl || decl.type) return null;
  if (ts.isVariableDeclaration(decl)) return decl.initializer ? carriedCall(decl.initializer, depth) : null;
  const call = ts.isParameter(decl) && isFnExpr(decl.parent) && decl.parent.parameters[0] === decl ? decl.parent.parent : null;
  return call && promiseStep(call) === "then" && call.arguments[0] === decl.parent ? carriedCall(call.expression.expression, depth) : null;
}
// The type the program gives a source's value: a cast, else the type its place expects.
function claimedType(call) {
  let e = call;
  // `res.json().catch(() => ({}))` and `.finally(...)` keep the value.
  const keeps = (p) =>
    ts.isPropertyAccessExpression(p) && ["catch", "finally"].includes(p.name.text) && ts.isCallExpression(p.parent) && p.parent.expression === p;
  while (ts.isParenthesizedExpression(e.parent) || ts.isAwaitExpression(e.parent) || ts.isNonNullExpression(e.parent) || keeps(e.parent)) {
    e = keeps(e.parent) ? e.parent.parent : e.parent;
  }
  const p = e.parent;
  if ((ts.isAsExpression(p) || ts.isTypeAssertionExpression(p)) && p.expression === e) return checker.getTypeFromTypeNode(p.type);
  return checker.getContextualType(e) ?? null;
}
let untrusted = null;
function untrustedTypes() {
  if (untrusted) return untrusted;
  untrusted = { types: new Map(), symbols: new Map() };
  const queue = [];
  // A generic helper (`getJson<T>(url) { return (await res.json()) as T }`): the types are its callers' `T`s.
  const generic = new Map();
  const own = program.getSourceFiles().filter((sf) => !sf.isDeclarationFile && isOwn(sf) && !TEST_FILE.test(sf.fileName));
  for (const sf of own) {
    if (!sf.text.includes("JSON.parse") && !sf.text.includes(".json(")) continue;
    const stack = [sf];
    while (stack.length) {
      const node = stack.pop();
      const untyped = (ts.isIdentifier(node) || ts.isPropertyAccessExpression(node)) && ts.isExpression(node) && !(ts.isPropertyAccessExpression(node.parent) && node.parent.name === node);
      const call = untrustedCall(node) ? node : untyped ? carriedCall(node) : null;
      const kind = call && untrustedCall(call);
      const type = kind && claimedType(node);
      if (type) {
        const from = call.getSourceFile(); // an import can carry the value from another file
        const source = { kind, file: path.resolve(from.fileName), line: from.getLineAndCharacterOfPosition(call.getStart(from)).line + 1 };
        // `res.json() as Promise<T>` claims the same `T` as `(await res.json()) as T`.
        // An async function's `return body` is expected to give `T | PromiseLike<T>`: it claims `T` too.
        const claimed = (type.isUnion() && type.types.find((t) => t.flags & ts.TypeFlags.TypeParameter)) || unwrapPromise(type) || type;
        const param = claimed.flags & ts.TypeFlags.TypeParameter ? claimed.getSymbol()?.declarations?.[0] : null;
        const fn = param && ts.isTypeParameterDeclaration(param) && ts.isFunctionLike(param.parent) ? param.parent : null;
        if (fn && !generic.has(fn)) generic.set(fn, source);
        else if (!fn) queue.push([type, source]);
      }
      ts.forEachChild(node, (c) => { stack.push(c); });
    }
  }
  if (generic.size) {
    const names = [...generic.keys()].map((fn) => (fn.name ?? (ts.isVariableDeclaration(fn.parent) ? fn.parent.name : null))?.getText()).filter(Boolean);
    for (const sf of own) {
      if (!names.some((n) => sf.text.includes(n))) continue;
      const stack = [sf];
      while (stack.length) {
        const node = stack.pop();
        if (ts.isCallExpression(node)) {
          const source = generic.get(checker.getResolvedSignature(node)?.declaration);
          if (source) queue.push([checker.getTypeAtLocation(node), source]);
        }
        ts.forEachChild(node, (c) => { stack.push(c); });
      }
    }
  }
  for (let i = 0; i < queue.length && untrusted.types.size < TYPE_BUDGET; i++) {
    let [t, source] = queue[i];
    const promised = unwrapPromise(t);
    if (promised) t = promised;
    if (t.flags & SCALAR || untrusted.types.has(t)) continue;
    if (t.isUnion() || t.isIntersection()) {
      for (const part of t.types) queue.push([part, source]);
      continue;
    }
    const sym = t.aliasSymbol ?? t.getSymbol();
    // A library type (`string[]`, `Map`, `Date`) is shared by every value of it: it passes on its type
    // arguments and is never untrusted itself. Only a type the project declares is.
    const reference = t.flags & ts.TypeFlags.Object && t.objectFlags & ts.ObjectFlags.Reference;
    for (const arg of [...(reference ? checker.getTypeArguments(t) : []), ...(t.aliasTypeArguments ?? [])]) queue.push([arg, source]);
    untrusted.types.set(t, null);
    if (!sym || libSymbol(sym)) continue;
    untrusted.types.set(t, source);
    if (!untrusted.symbols.has(sym)) untrusted.symbols.set(sym, source);
    for (const prop of checker.getPropertiesOfType(t)) queue.push([checker.getTypeOfSymbol(prop), source]);
    for (const index of [t.getStringIndexType(), t.getNumberIndexType()]) if (index) queue.push([index, source]);
  }
  return untrusted;
}
function untrustedSource(type) {
  const { types, symbols } = untrustedTypes();
  const parts = type.isUnion() || type.isIntersection() ? type.types : [type];
  for (const t of parts) {
    if (t.flags & SCALAR) continue;
    const sym = t.aliasSymbol ?? t.getSymbol();
    const source = sym && !libSymbol(sym) ? (types.get(t) ?? symbols.get(sym)) : null;
    if (source) return source;
  }
  return null;
}
// The operand, then each object it reads through: `a.b.c ?? x` checks `a.b.c`, `a.b` and `a`.
function untrustedRead(operand) {
  for (let e = operand, n = 0; e && n < 32; n++) {
    e = unwrap(e);
    const source = untrustedSource(checker.getTypeAtLocation(e));
    if (source) return { ...source, type: short(checker.typeToString(checker.getTypeAtLocation(e)), 60), via: short(e.getText(), 60) };
    if (ts.isPropertyAccessExpression(e) || ts.isElementAccessExpression(e) || ts.isCallExpression(e) || ts.isNonNullExpression(e)) e = e.expression;
    else break;
  }
  return null;
}

const files = [];
const casts = [];
const fallbacks = [];
const fallbackOperands = [];
// Without strictNullChecks every type reads as non-null, so the nullish rule has nothing to go on.
const strictNulls = options.strictNullChecks ?? !!options.strict;
let nullishError = null;
const TS_SOURCE = /\.(ts|tsx|mts|cts)$/;
for (const sf of program.getSourceFiles()) {
  if (!isProjectFile(sf)) continue;
  files.push(path.resolve(sf.fileName));
  const nullish = strictNulls && TS_SOURCE.test(sf.fileName);
  // An explicit stack: a deep expression (2,500 concatenated strings) overflows a recursive walk.
  const stack = [sf];
  while (stack.length) {
    const node = stack.pop();
    if (ts.isAsExpression(node) || ts.isTypeAssertionExpression(node)) {
      const typeNode = node.type;
      const isConst = ts.isTypeReferenceNode(typeNode) && typeNode.typeName.getText(sf) === "const";
      if (!isConst) check(sf, node);
    }
    // A failure in the nullish walk must not cost the cast results: the rule reads as not checked.
    if (nullish && !nullishError) {
      try {
        checkNullish(sf, node);
      } catch (err) {
        nullishError = `the nullish walk failed: ${String(err?.message ?? err).slice(0, 120)}`;
      }
    }
    const kids = [];
    ts.forEachChild(node, (c) => { kids.push(c); });
    for (let i = kids.length - 1; i >= 0; i--) stack.push(kids[i]);
  }
}

function check(sf, node) {
  let src = checker.getTypeAtLocation(node.expression);
  let tgt = checker.getTypeFromTypeNode(node.type);
  let tgtNode = node.type;
  // `fetchDoc(id) as Promise<DocDetail>`: the copy hides in the payload.
  const ps = unwrapPromise(src), pt = unwrapPromise(tgt);
  if (ps && pt) {
    [src, tgt] = [ps, pt];
    // The written argument is the payload only for `Promise<X>` itself; an alias such as
    // `Wrapped<T> = Promise<{ data: T }>` may wrap or replace it, so the checker's payload decides.
    while (ts.isParenthesizedTypeNode(tgtNode)) tgtNode = tgtNode.type;
    const isPromise = ts.isTypeReferenceNode(tgtNode) && isLibPromise(checker.getSymbolAtLocation(tgtNode.typeName));
    const args = ts.isTypeReferenceNode(tgtNode) ? tgtNode.typeArguments : undefined;
    tgtNode = isPromise && args?.length === 1 ? args[0] : null;
  }
  // Only a bare operand (no promise unwrapped) has a producer annotation that is the operand's type.
  const a = named(src) ?? (src === checker.getTypeAtLocation(node.expression) ? produced(node.expression) : null);
  const b = (tgtNode && written(tgtNode)) ?? named(tgt);
  if (!a || !b || a.name !== b.name || a.sym === b.sym) return;
  // One declaration reached as a merged and an unmerged symbol (a global augmentation) is not a copy.
  if (a.sym.declarations.some((d) => b.sym.declarations.includes(d))) return;
  // One file loaded twice (`preserveSymlinks`, a workspace link and a relative path) is one declaration.
  if (a.real === b.real && a.line === b.line) return;
  // Two library declarations (DOM's and Node's `ReadableStream`) are not the project's copy.
  if (!a.own && !b.own) return;
  const start = sf.getLineAndCharacterOfPosition(node.getStart(sf));
  const end = sf.getLineAndCharacterOfPosition(node.getEnd());
  casts.push({
    file: path.resolve(sf.fileName),
    line: start.line + 1,
    endLine: end.line + 1,
    column: start.character + 1,
    text: node.getText(sf).replace(/\s+/g, " ").slice(0, 80),
    name: a.name,
    source: { file: a.file, line: a.line },
    target: { file: b.file, line: b.line },
  });
}

// The second check runs only when a fallback was found; a failure leaves the tier out, not the finding.
if (fallbacks.length) {
  try {
    fallbacks.forEach((fb, i) => { fb.untrusted = untrustedRead(fallbackOperands[i]); });
  } catch (err) {
    for (const fb of fallbacks) fb.untrustedError = String(err?.message ?? err).slice(0, 120);
  }
}

// Rules this run could not check, with why: `srcly findings` reads their count as N/A.
const unchecked = !strictNulls
  ? { "dead-nullish-fallback": "strictNullChecks is off, so every type reads as non-null" }
  : nullishError ? { "dead-nullish-fallback": nullishError } : {};
// What the answer read beyond the project's own files: declarations under node_modules (a regenerated Prisma
// client renames an enum there with no source edit), so a cached result can check them.
const inputs = program.getSourceFiles().map((sf) => path.resolve(sf.fileName)).filter(inNodeModules);
console.log(JSON.stringify({ files, casts, fallbacks, unchecked, inputs }));
