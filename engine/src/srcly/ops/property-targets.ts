import path from "node:path";
import type * as TypeScript from "typescript";
import type { AnalysisCancellationToken } from "../../analysis/cancellation";
import { analyzeFunctionEffects, describeCallable } from "../../analysis/effects/function-effects";
import { propertyTargetsResultSchema, type PropertyExclusion, type PropertyPlace, type PropertyCaller, type PropertyShape, type PropertyTarget, type PropertyTargetsResult } from "../contracts/property-targets";
import { checkGeneration, requireTypescript, type EngineSession } from "../session";

/**
 * Pure top-level functions whose shape implies a property (TASK-0115), in one
 * pass over the Program:
 *
 * - round trip: `decodeX` and `encodeX` in one file (parse/format, decode/encode,
 *   from/to, ...) whose types are inverse: `A → B` and `B → A`, where `B` may be
 *   spread over the encoder's parameters by name (`formatTitle(description, tags)`).
 * - comparator: two parameters of one type, a `number` return, and passed to a
 *   `.sort` or a compare call somewhere (directly, or called by a comparator that is).
 *   A comparator whose body is one expression (`a.x - b.x || a.y - b.y`) is a key
 *   chain whose laws hold by construction: it is no target.
 * - idempotent: a cleanup verb (`normalize`, `dedupe`, `clamp`, ...) whose first
 *   parameter's type is its return type.
 * - parser: a `string` first parameter that it splits or matches, and a return
 *   that is not only a string; or a loop that tests its characters by index in
 *   three or more places, and an object or array return.
 *
 * A function has at most one shape, in that order; a round-trip pair is one
 * target. Only shaped functions are walked for effects: a target has no
 * `functionEffects` fact and no frontier other than its own recursion.
 */
export function propertyTargetsOp(session: EngineSession, params: Record<string, unknown>, cancellation?: AnalysisCancellationToken): PropertyTargetsResult {
  const tier1 = requireTypescript(session.tier1(), "Property targets");
  checkGeneration(tier1, params.expectedGeneration);
  const { ts, program } = tier1;
  const root = path.resolve(tier1.args.root);
  const checker = program.getTypeChecker();
  const sources = program
    .getSourceFiles()
    .filter((source) => !source.isDeclarationFile && source.fileName.startsWith(root + path.sep) && !source.fileName.includes(`${path.sep}node_modules${path.sep}`))
    .sort((a, b) => (a.fileName < b.fileName ? -1 : a.fileName > b.fileName ? 1 : 0));
  const rel = (file: string) => path.relative(root, file).split(path.sep).join("/");

  const fns: Fn[] = [];
  const bySymbol = new Map<TypeScript.Symbol, Fn>();
  for (const source of sources) {
    cancellation?.throwIfCancelled();
    for (const fn of topLevelFunctions(ts, checker, source, rel(source.fileName))) {
      fns.push(fn);
      bySymbol.set(fn.symbol, fn);
    }
  }

  const uses = useIndex(ts, checker, sources, rel);

  const resolve = (node: TypeScript.Node): Fn | undefined => {
    let symbol = safeSymbol(checker, node);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    // `const cmp = byName`: one hop to the function.
    const declaration = symbol?.valueDeclaration;
    if (symbol && !bySymbol.has(symbol) && declaration && ts.isVariableDeclaration(declaration) && declaration.initializer && ts.isIdentifier(declaration.initializer)) {
      symbol = safeSymbol(checker, declaration.initializer);
      if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    }
    return symbol ? bySymbol.get(symbol) : undefined;
  };

  // Comparator uses: every function named inside the arguments of a sort or compare call.
  const comparators = new Set(fns.filter((fn) => comparatorTypes(ts, checker, fn)));
  const used = new Map<Fn, string>();
  // Module-level bindings some code writes (`TABLE.x = 1`, `CACHE.set(k, v)`): not constants.
  const written = new Set<TypeScript.Symbol>();
  const markWritten = (target: TypeScript.Expression) => {
    let root = target;
    while (ts.isPropertyAccessExpression(root) || ts.isElementAccessExpression(root) || ts.isParenthesizedExpression(root) || ts.isNonNullExpression(root)) root = root.expression;
    const symbol = ts.isIdentifier(root) ? aliased(ts, checker, root) : undefined;
    if (symbol) written.add(symbol);
  };
  // Module-level const names: a reference that hands the value on (an alias, an argument, a return) may be written there.
  const moduleConsts = new Set<string>();
  for (const source of sources) {
    for (const statement of source.statements) {
      if (!ts.isVariableStatement(statement) || !(statement.declarationList.flags & ts.NodeFlags.Const)) continue;
      for (const declaration of statement.declarationList.declarations) if (ts.isIdentifier(declaration.name)) moduleConsts.add(declaration.name.text);
    }
  }
  // And the names they are imported under (`import { TABLE as table }`).
  for (const source of sources) {
    for (const statement of source.statements) {
      const bindings = ts.isImportDeclaration(statement) ? statement.importClause?.namedBindings : undefined;
      if (!bindings || !ts.isNamedImports(bindings)) continue;
      for (const element of bindings.elements) if (moduleConsts.has((element.propertyName ?? element.name).text)) moduleConsts.add(element.name.text);
    }
  }
  for (const source of sources) {
    cancellation?.throwIfCancelled();
    const visit = (node: TypeScript.Node): void => {
      if (ts.isIdentifier(node) && moduleConsts.has(node.text) && handsOn(ts, checker, program, node)) markWritten(node);
      if (ts.isIdentifier(node)) uses.record(node);
      if (ts.isBinaryExpression(node) && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment && node.operatorToken.kind <= ts.SyntaxKind.LastAssignment && !ts.isIdentifier(node.left)) markWritten(node.left);
      if ((ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) && (node.operator === ts.SyntaxKind.PlusPlusToken || node.operator === ts.SyntaxKind.MinusMinusToken) && !ts.isIdentifier(node.operand)) markWritten(node.operand);
      if (ts.isDeleteExpression(node)) markWritten(node.expression);
      if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) && RECEIVER_WRITES.has(node.expression.name.text)) markWritten(node.expression.expression);
      if (ts.isCallExpression(node) && sortLike(ts, node)) {
        const where = `${rel(source.fileName)}:${source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1}`;
        const label = ts.isPropertyAccessExpression(node.expression) ? `.${node.expression.name.text}` : node.expression.getText(source);
        for (const argument of node.arguments) {
          forEachIdentifier(ts, argument, (id) => {
            const fn = resolve(id);
            if (fn && comparators.has(fn) && !used.has(fn)) used.set(fn, `passed to \`${clip(label, 40)}\` at ${where}`);
          });
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  // A comparator called by a used comparator is used too.
  for (let grew = true; grew; ) {
    grew = false;
    for (const [outer, why] of [...used]) {
      forEachIdentifier(ts, outer.node, (id) => {
        const fn = resolve(id);
        if (fn && fn !== outer && comparators.has(fn) && !used.has(fn)) {
          used.set(fn, `called by \`${outer.name}\`, which is ${why}`);
          grew = true;
        }
      });
    }
  }

  // Shapes, a round-trip pair first.
  const candidates: Candidate[] = [];
  const paired = new Set<Fn>();
  const byFile = new Map<string, Fn[]>();
  for (const fn of fns) byFile.set(fn.file, [...(byFile.get(fn.file) ?? []), fn]);
  for (const group of byFile.values()) {
    for (const decoder of group) {
      const [verb, noun] = verbNoun(decoder.name);
      const encoderVerb = INVERSE[verb];
      if (!encoderVerb || !noun || paired.has(decoder)) continue;
      for (const wanted of [encoderVerb, ...(ENCODER_ALIASES[encoderVerb] ?? [])]) {
        const encoder = group.find((other) => other !== decoder && !paired.has(other) && verbNoun(other.name)[0] === wanted && verbNoun(other.name)[1] === noun);
        const inverse = encoder ? inverseTypes(ts, checker, decoder, encoder) : null;
        if (!encoder || !inverse) continue;
        paired.add(decoder).add(encoder);
        candidates.push({ shape: "round-trip", fn: decoder, partner: encoder, evidence: inverse.evidence, call: `${encoder.name}(${inverse.args.join(", ")})` });
        break;
      }
    }
  }
  candidates.push(...typePairs(ts, checker, byFile, paired));
  for (const fn of fns) {
    if (paired.has(fn)) continue;
    const comparator = used.get(fn);
    if (comparator) {
      if (!oneExpression(ts, fn.node)) candidates.push({ shape: "comparator", fn, partner: null, evidence: comparator, call: null });
      continue;
    }
    if (CLEANUP_VERBS.has(verbNoun(fn.name)[0]) && fn.required === 1 && fn.params.length >= 1 && same(ts, checker, fn.params[0].type, fn.returns)) {
      candidates.push({ shape: "idempotent", fn, partner: null, evidence: `its first parameter and its result are both \`${clip(typeText(checker, fn.returns), 60)}\``, call: null });
      continue;
    }
    const split = parserEvidence(ts, checker, fn);
    if (split) candidates.push({ shape: "parser", fn, partner: null, evidence: split, call: null });
  }

  // Purity, for the shaped functions only.
  const targets: PropertyTarget[] = [];
  const excluded: PropertyExclusion[] = [];
  const impurity = new Map<Fn, { why: "effect" | "frontier"; detail: string } | null>();
  const impureOf = (fn: Fn) => {
    if (!impurity.has(fn)) {
      cancellation?.throwIfCancelled();
      const report = analyzeFunctionEffects(ts, program, root, describeCallable(ts, fn.node, root), cancellation);
      const fact = report.facts.find((f) => !(f.kind === "module-read" && constantRead(ts, checker, program, f.witness, written)));
      // Recursion adds nothing: the function's own effects are already the ones listed.
      const frontier = report.frontiers.find((f) => f.reason !== "recursion");
      impurity.set(
        fn,
        fact ? { why: "effect", detail: `${fact.kind} at ${fact.witness.file}:${fact.witness.line}` } : frontier ? { why: "frontier", detail: `${frontier.reason} at ${frontier.witness.file}:${frontier.witness.line}` } : null,
      );
    }
    return impurity.get(fn) ?? null;
  };
  for (const { shape, fn, partner, evidence, call } of candidates) {
    const impure = impureOf(fn) ?? (partner ? impureOf(partner) : null);
    if (impure) {
      excluded.push({ shape, ...place(fn), ...impure });
      continue;
    }
    const first = fn.params[0]?.type;
    targets.push({
      shape,
      ...place(fn),
      partner: partner ? place(partner) : null,
      call,
      signature: clip(fn.signature, 160),
      evidence,
      nullable: shape === "comparator" && !!first && nullish(ts, first),
      returns: clip(typeText(checker, fn.returns), 80),
      callers: uses.callers(partner ? [fn, partner] : [fn]),
    });
  }
  const order = (a: PropertyPlace, b: PropertyPlace) => (a.file < b.file ? -1 : a.file > b.file ? 1 : a.line - b.line);
  targets.sort(order);
  excluded.sort(order);
  const files = sources.map((source) => rel(source.fileName));
  return propertyTargetsResultSchema.parse({
    outcome: "ok",
    generation: tier1.generation.id,
    programHash: tier1.generation.programHash,
    tsconfig: tier1.generation.tsconfig,
    typescript: tier1.generation.typescript,
    nullProof: tier1.generation.nullProof,
    reason: null,
    targets,
    excluded,
    files,
    counts: { files: files.length, functions: fns.length, targets: targets.length, excluded: excluded.length },
  });
}

type Candidate = { shape: PropertyShape; fn: Fn; partner: Fn | null; evidence: string; call: string | null };
type Top = { name: string; file: string; line: number };

/**
 * Every top-level declaration and the top-level code that uses it, so a test
 * that names a caller can be found. `record` takes every identifier of the pass.
 */
function useIndex(ts: typeof TypeScript, checker: TypeScript.TypeChecker, sources: TypeScript.SourceFile[], rel: (file: string) => string) {
  const topOf = new Map<TypeScript.Node, Top>();
  const topBySymbol = new Map<TypeScript.Symbol, Top>();
  const names = new Set<string>();
  for (const source of sources) {
    for (const statement of source.statements) {
      const ids: TypeScript.Identifier[] = [];
      if ((ts.isFunctionDeclaration(statement) || ts.isClassDeclaration(statement) || ts.isEnumDeclaration(statement)) && statement.name) ids.push(statement.name);
      if (ts.isVariableStatement(statement)) for (const d of statement.declarationList.declarations) if (ts.isIdentifier(d.name)) ids.push(d.name);
      const line = source.getLineAndCharacterOfPosition(statement.getStart(source)).line + 1;
      const file = rel(source.fileName);
      topOf.set(statement, { name: ids.map((n) => n.text).join(", ") || "(module code)", file, line });
      for (const id of ids) {
        const symbol = safeSymbol(checker, id);
        if (symbol) topBySymbol.set(symbol, { name: id.text, file, line });
        names.add(id.text);
      }
    }
  }
  const usedBy = new Map<string, Map<string, Top>>();
  const key = (t: Top) => `${t.file}:${t.line}`;
  const record = (id: TypeScript.Identifier) => {
    if (!names.has(id.text)) return;
    const parent = id.parent;
    // Declarations, imports and re-exports name it without using it.
    if ((ts.isFunctionDeclaration(parent) || ts.isClassDeclaration(parent) || ts.isVariableDeclaration(parent) || ts.isEnumDeclaration(parent)) && parent.name === id) return;
    if (ts.isImportSpecifier(parent) || ts.isImportClause(parent) || ts.isExportSpecifier(parent) || ts.isExportAssignment(parent) || ts.isNamespaceImport(parent)) return;
    const symbol = aliased(ts, checker, id);
    const target = symbol && topBySymbol.get(symbol);
    if (!target) return;
    let statement: TypeScript.Node = id;
    while (statement.parent && !ts.isSourceFile(statement.parent)) statement = statement.parent;
    const holder = topOf.get(statement);
    if (!holder || key(holder) === key(target)) return;
    (usedBy.get(key(target)) ?? usedBy.set(key(target), new Map()).get(key(target))!).set(key(holder), holder);
  };
  /** The code that uses any of `parts`, then the code that uses that (depth 2), at most 40. */
  const callers = (parts: Fn[]): PropertyCaller[] => {
    const own = new Set(parts.map((part) => topBySymbol.get(part.symbol)).filter((t): t is Top => !!t).map(key));
    const found = new Map<string, { top: Top; depth: 1 | 2; via?: string }>();
    for (const k of own) for (const [hk, top] of usedBy.get(k) ?? []) if (!own.has(hk)) found.set(hk, { top, depth: 1 });
    for (const [k, { depth }] of [...found]) {
      if (depth !== 1) continue;
      for (const [hk, top] of usedBy.get(k) ?? []) if (!own.has(hk) && !found.has(hk)) found.set(hk, { top, depth: 2, via: k });
    }
    return [...found.values()]
      .map(({ top, depth, via }) => ({ name: clip(top.name, 80), file: top.file, line: top.line, depth, ...(via ? { via } : {}) }))
      .sort((a, b) => a.depth - b.depth || (a.file < b.file ? -1 : a.file > b.file ? 1 : a.line - b.line))
      .slice(0, 40);
  };
  return { record, callers };
}

/** Inverses with other names: in one file, text to a structured value and back (`parseNotes` and `format`). */
function typePairs(ts: typeof TypeScript, checker: TypeScript.TypeChecker, byFile: Map<string, Fn[]>, paired: Set<Fn>): Candidate[] {
  const out: Candidate[] = [];
  for (const group of byFile.values()) {
    for (const decoder of group) {
      const input = decoder.params[0]?.type;
      if (paired.has(decoder) || !input || !(input.flags & ts.TypeFlags.String) || !structured(ts, checker, decoder.returns)) continue;
      for (const encoder of group) {
        if (encoder === decoder || paired.has(encoder) || !(encoder.returns.flags & ts.TypeFlags.String)) continue;
        const inverse = inverseTypes(ts, checker, decoder, encoder);
        if (!inverse) continue;
        paired.add(decoder).add(encoder);
        out.push({ shape: "round-trip", fn: decoder, partner: encoder, evidence: inverse.evidence, call: `${encoder.name}(${inverse.args.join(", ")})` });
        break;
      }
    }
  }
  return out;
}

type Param = { name: string; type: TypeScript.Type };
type Fn = {
  node: TypeScript.SignatureDeclaration;
  symbol: TypeScript.Symbol;
  name: string;
  file: string;
  line: number;
  endLine: number;
  params: Param[];
  returns: TypeScript.Type;
  signature: string;
  /** Parameters with no `?`, default or rest. */
  required: number;
};

/** Decoder verb → encoder verb. The finding sits on the decoder. */
const INVERSE: Record<string, string> = {
  parse: "format",
  deserialize: "serialize",
  decode: "encode",
  from: "to",
  unpack: "pack",
  unescape: "escape",
  decompress: "compress",
  decrypt: "encrypt",
  unwrap: "wrap",
};
// `parseX` pairs with `serializeX` or `stringifyX` when there is no `formatX`.
const ENCODER_ALIASES: Record<string, string[]> = { format: ["serialize", "stringify"] };

/** First words of a cleanup: running it twice gives what running it once gives. */
const CLEANUP_VERBS = new Set([
  "normalize", "normalise", "sanitize", "sanitise", "canonicalize", "canonicalise", "canonical", "clean", "dedupe", "dedup",
  "unique", "uniq", "sort", "clamp", "collapse", "strip", "trim", "slugify", "squash", "compact", "tidy",
]);

/** String methods that split or match their receiver: they decode its structure. */
const SPLITS = new Set(["split", "match", "matchAll"]);
/** String methods that cut a piece of their receiver: still text, a parse only when a decoder reads it (`Number(text.slice(0, 2))`). */
const SLICES = new Set(["slice", "substring", "substr", "at", "charAt"]);
/** String methods that read one character at an index. */
const CHARACTER_READS = new Set(["charAt", "charCodeAt", "codePointAt", "at"]);
const COMPARISONS = new Set(["===", "!==", "==", "!=", "<", "<=", ">", ">="]);
/** Character tests in a loop that make it a scanner. One or two are a search for a delimiter. */
const SCAN_TESTS = 3;
/** Calls that decode text into a value. */
const DECODERS = new Set(["Number", "parseInt", "parseFloat", "BigInt", "JSON.parse", "Date.parse", "Number.parseInt", "Number.parseFloat"]);
/** String methods that pass their receiver on, cleaned (`text.trim().split(...)`). */
const PASSES = new Set(["trim", "trimStart", "trimEnd", "toLowerCase", "toUpperCase", "normalize", "replace", "replaceAll"]);

function topLevelFunctions(ts: typeof TypeScript, checker: TypeScript.TypeChecker, source: TypeScript.SourceFile, file: string): Fn[] {
  const out: Fn[] = [];
  const add = (statement: TypeScript.Statement, name: TypeScript.Identifier, node: TypeScript.SignatureDeclaration) => {
    const symbol = safeSymbol(checker, name);
    const signature = safe(() => checker.getSignatureFromDeclaration(node));
    if (!symbol || !signature) return;
    // Async and generator functions return a promise or an iterator: none of the shapes.
    if (ts.getCombinedModifierFlags(node as TypeScript.Declaration) & ts.ModifierFlags.Async) return;
    if ((node as TypeScript.FunctionLikeDeclarationBase).asteriskToken) return;
    if (!(node as TypeScript.FunctionLikeDeclarationBase).body) return;
    const params = signature.getParameters().map((p) => ({ name: p.name, type: checker.getTypeOfSymbolAtLocation(p, node) }));
    const start = source.getLineAndCharacterOfPosition(statement.getStart(source)).line + 1;
    const end = source.getLineAndCharacterOfPosition(statement.getEnd()).line + 1;
    const required = node.parameters.filter((p) => !p.questionToken && !p.initializer && !p.dotDotDotToken).length;
    out.push({ node, symbol, name: name.text, file, line: start, endLine: end, params, required, returns: checker.getReturnTypeOfSignature(signature), signature: checker.signatureToString(signature) });
  };
  for (const statement of source.statements) {
    if (ts.isFunctionDeclaration(statement) && statement.name) add(statement, statement.name, statement);
    if (!ts.isVariableStatement(statement)) continue;
    for (const declaration of statement.declarationList.declarations) {
      const init = declaration.initializer && skipParens(ts, declaration.initializer);
      if (ts.isIdentifier(declaration.name) && init && (ts.isArrowFunction(init) || ts.isFunctionExpression(init))) add(statement, declaration.name, init);
    }
  }
  return out;
}

/** `xs.sort(cmp)`, `xs.toSorted(cmp)`, `sortBy(xs, key)`, `compareBy(...)`: a call that orders by what it is given. */
function sortLike(ts: typeof TypeScript, call: TypeScript.CallExpression): boolean {
  const callee = call.expression;
  const name = ts.isPropertyAccessExpression(callee) ? callee.name.text : ts.isIdentifier(callee) ? callee.text : "";
  if (name === "localeCompare") return false;
  return name === "sort" || name === "toSorted" || /compar|sort/i.test(name);
}

/** A body that is one expression: an arrow's expression, or a block with only a `return`. */
function oneExpression(ts: typeof TypeScript, node: TypeScript.Node): boolean {
  const body = (node as TypeScript.FunctionLikeDeclarationBase).body;
  if (!body) return false;
  if (!ts.isBlock(body)) return true;
  return body.statements.length === 1 && ts.isReturnStatement(body.statements[0]!);
}

function comparatorTypes(ts: typeof TypeScript, checker: TypeScript.TypeChecker, fn: Fn): boolean {
  return fn.params.length === 2 && same(ts, checker, fn.params[0].type, fn.params[1].type) && numberLike(ts, fn.returns);
}

/** Why `decoder: A → B` and `encoder: B → A` are inverse, or null. */
/** The evidence for a round trip, and the encoder's arguments built from `p`, a decoded value. */
function inverseTypes(ts: typeof TypeScript, checker: TypeScript.TypeChecker, decoder: Fn, encoder: Fn): { evidence: string; args: string[] } | null {
  const input = decoder.params[0]?.type;
  const output = decoder.returns;
  if (!input || !encoder.params.length || !same(ts, checker, input, encoder.returns) || same(ts, checker, input, output)) return null;
  const a = clip(typeText(checker, input), 40);
  const b = clip(typeText(checker, output), 40);
  if (same(ts, checker, encoder.params[0].type, output)) return { evidence: `\`${decoder.name}\`: ${a} → ${b}; \`${encoder.name}\`: ${b} → ${a}`, args: ["p"] };
  // `formatTitle(description, tags)` against `parseTitle(text): { description; tags }`.
  if (encoder.params.length < 2) return null;
  const spread = encoder.params.every((p) => {
    const property = checker.getPropertyOfType(checker.getNonNullableType(output), p.name);
    return property !== undefined && checker.isTypeAssignableTo(checker.getTypeOfSymbol(property), p.type);
  });
  const fields = encoder.params.map((p) => p.name);
  return spread ? { evidence: `\`${decoder.name}\`: ${a} → ${b}; \`${encoder.name}\` takes ${b}'s fields (${fields.join(", ")}) → ${a}`, args: fields.map((f) => `p.${f}`) } : null;
}

/** How a parser splits, matches or scans its `string` first parameter, or null. */
function parserEvidence(ts: typeof TypeScript, checker: TypeScript.TypeChecker, fn: Fn): string | null {
  const first = fn.params[0];
  if (!first || !(checker.getNonNullableType(first.type).flags & ts.TypeFlags.String)) return null;
  const ret = fn.returns;
  if (ret.flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.Void | ts.TypeFlags.Undefined | ts.TypeFlags.Never | ts.TypeFlags.BooleanLike)) return null;
  // Text in, text out is a transform; a union of string literals (`"p1" | "p2"`) is a parse into a closed set.
  const wide = ts.TypeFlags.String | ts.TypeFlags.TemplateLiteral | ts.TypeFlags.StringMapping;
  if (ret.flags & wide || (ret.isUnion() && ret.types.every((t) => t.flags & (wide | ts.TypeFlags.BooleanLike)))) return null;
  // Markup is a view of the string, not a parse of it.
  if (/\bJSX\b|\bElement\b/.test(typeText(checker, ret))) return null;
  // One of a closed set of values (`"p1" | "p2"`, an enum) is a classification, not a decoded value.
  if (closed(ts, ret)) return null;
  const body = (fn.node as TypeScript.FunctionLikeDeclarationBase).body;
  // A body that catches every throw makes "never throws" true by construction.
  if (body && ts.isBlock(body) && body.statements.some((statement) => ts.isTryStatement(statement) && statement.catchClause && !containsThrow(ts, statement.catchClause.block))) return null;
  const parameter = fn.node.parameters[0];
  if (!parameter || !ts.isIdentifier(parameter.name)) return null;
  const symbol = safeSymbol(checker, parameter.name);
  if (!symbol) return null;
  const source = fn.node.getSourceFile();
  // The parameter, or a const in the function made from it (`const text = input.trim()`).
  const fromInput = new Set<TypeScript.Symbol>([symbol]);
  const rooted = (expression: TypeScript.Expression): boolean => {
    const node = skipParens(ts, expression);
    if (ts.isIdentifier(node)) {
      const s = safeSymbol(checker, node);
      return !!s && fromInput.has(s);
    }
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) && PASSES.has(node.expression.name.text)) return rooted(node.expression.expression);
    return false;
  };
  /** A piece cut from the input: `input.slice(0, 2)`, `text.trim().substring(3)`. */
  const piece = (expression: TypeScript.Expression): boolean => {
    const node = skipParens(ts, expression);
    if (!ts.isCallExpression(node) || !ts.isPropertyAccessExpression(node.expression)) return false;
    const method = node.expression.name.text;
    if (SLICES.has(method)) return rooted(node.expression.expression) || piece(node.expression.expression);
    return PASSES.has(method) && piece(node.expression.expression);
  };
  let found: string | null = null;
  const visit = (node: TypeScript.Node): void => {
    if (found) return;
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer && rooted(node.initializer)) {
      const s = safeSymbol(checker, node.name);
      if (s) fromInput.add(s);
    }
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)) {
      const method = node.expression.name.text;
      const line = source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1;
      if (SPLITS.has(method) && rooted(node.expression.expression)) found = `\`.${method}\` on \`${first.name}\` at line ${line}`;
      else if ((method === "exec" || method === "test") && node.arguments.some(rooted)) found = `a regular expression's \`.${method}\` on \`${first.name}\` at line ${line}`;
    }
    // A decoder over a piece of the input: `Number(text.slice(0, 2))`.
    if (!found && (ts.isCallExpression(node) || ts.isNewExpression(node)) && node.arguments?.some(piece)) {
      const callee = node.expression.getText(source);
      const line = source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1;
      if (DECODERS.has(callee) || (ts.isNewExpression(node) && callee === "Date")) found = `\`${callee}\` on a piece of \`${first.name}\` at line ${line}`;
    }
    ts.forEachChild(node, visit);
  };
  if (!body) return null;
  visit(body);
  // A position, a distance or a score is a search, not a parse.
  if (found || !structured(ts, checker, ret)) return found;
  const at = characterTests(ts, checker, body, rooted);
  return at.length >= SCAN_TESTS ? `reads \`${first.name}\` by index at line ${source.getLineAndCharacterOfPosition(at[0]!.getStart(source)).line + 1}` : null;
}

/**
 * The places in a loop that test a character read from the input by a moving
 * index (`text[i]`, `text.charCodeAt(i + 1)`, or a variable that holds one): a
 * comparison, a `case`, or an argument of a call that answers yes or no.
 */
function characterTests(ts: typeof TypeScript, checker: TypeScript.TypeChecker, body: TypeScript.Node, rooted: (expression: TypeScript.Expression) => boolean): TypeScript.Node[] {
  const held = new Set<TypeScript.Symbol>();
  const moving = (index: TypeScript.Expression | undefined) => !!index && !ts.isNumericLiteral(index) && !(ts.isPrefixUnaryExpression(index) && ts.isNumericLiteral(index.operand));
  const read = (expression: TypeScript.Expression): boolean => {
    const node = skipParens(ts, expression);
    if (ts.isIdentifier(node)) {
      const symbol = safeSymbol(checker, node);
      return !!symbol && held.has(symbol);
    }
    if (ts.isElementAccessExpression(node)) return rooted(node.expression) && moving(node.argumentExpression);
    return ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) && CHARACTER_READS.has(node.expression.name.text) && rooted(node.expression.expression) && moving(node.arguments[0]);
  };
  const out: TypeScript.Node[] = [];
  const visit = (node: TypeScript.Node, loop: boolean): void => {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer && read(node.initializer)) {
      const symbol = safeSymbol(checker, node.name);
      if (symbol) held.add(symbol);
    }
    if (loop) {
      if (ts.isBinaryExpression(node) && COMPARISONS.has(ts.tokenToString(node.operatorToken.kind) ?? "") && (read(node.left) || read(node.right))) out.push(node);
      if (ts.isCaseClause(node) && read(node.parent.parent.expression)) out.push(node);
      if (ts.isCallExpression(node) && node.arguments.some(read) && checker.getTypeAtLocation(node).flags & ts.TypeFlags.BooleanLike) out.push(node);
    }
    ts.forEachChild(node, (child) => visit(child, loop || ts.isIterationStatement(node, false)));
  };
  visit(body, false);
  return out;
}

/** `normalizeTitle` → [`normalize`, `title`]; `strip_optional` → [`strip`, `optional`]. */
export function verbNoun(name: string): [string, string] {
  const words = name.replace(/_/g, " ").match(/[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])/g) ?? [];
  const [head, ...rest] = words;
  if (!head || !rest.length) return [name.toLowerCase(), ""];
  return [head.toLowerCase(), rest.join("").toLowerCase()];
}

function same(ts: typeof TypeScript, checker: TypeScript.TypeChecker, a: TypeScript.Type, b: TypeScript.Type): boolean {
  const loose = ts.TypeFlags.Any | ts.TypeFlags.Unknown | ts.TypeFlags.Void | ts.TypeFlags.Undefined | ts.TypeFlags.Never;
  if (a.flags & loose || b.flags & loose) return false;
  return checker.isTypeAssignableTo(a, b) && checker.isTypeAssignableTo(b, a);
}

/** A union of literals (`"p1" | "p2"`, an enum, `1 | 2`), with or without null. */
function closed(ts: typeof TypeScript, type: TypeScript.Type): boolean {
  const value = ts.TypeFlags.EnumLike | ts.TypeFlags.StringLiteral | ts.TypeFlags.NumberLiteral | ts.TypeFlags.BooleanLiteral;
  const empty = ts.TypeFlags.Null | ts.TypeFlags.Undefined;
  const members = type.isUnion() ? type.types : [type];
  return members.some((t) => t.flags & value) && members.every((t) => t.flags & (value | empty));
}

/** An object or array value (not a primitive), with or without null. */
function structured(ts: typeof TypeScript, checker: TypeScript.TypeChecker, type: TypeScript.Type): boolean {
  const value = checker.getNonNullableType(type);
  const members = value.isUnion() ? value.types : [value];
  return members.every((t) => !!(t.flags & ts.TypeFlags.Object) || !!(t.flags & ts.TypeFlags.Intersection));
}

function containsThrow(ts: typeof TypeScript, node: TypeScript.Node): boolean {
  if (ts.isThrowStatement(node)) return true;
  if (ts.isFunctionLike(node)) return false;
  return ts.forEachChild(node, (child) => containsThrow(ts, child) || undefined) ?? false;
}

function numberLike(ts: typeof TypeScript, type: TypeScript.Type): boolean {
  if (type.flags & ts.TypeFlags.NumberLike) return true;
  return type.isUnion() && type.types.every((t) => t.flags & ts.TypeFlags.NumberLike);
}

function nullish(ts: typeof TypeScript, type: TypeScript.Type): boolean {
  const empty = ts.TypeFlags.Null | ts.TypeFlags.Undefined;
  return !!(type.flags & empty) || (type.isUnion() && type.types.some((t) => t.flags & empty));
}

/** Standard functions that write their first argument. */
const ARGUMENT_WRITES = new Set(["assign", "defineProperty", "defineProperties", "setPrototypeOf", "set", "deleteProperty"]);

/**
 * Whether a reference hands an object on: the value at the top of its access
 * chain (`T`, `T.rows`, `T[k]`) is not a primitive and becomes a variable's
 * value, an argument, a return value, an assigned value or a literal's element.
 * Code that receives it may write it, so the binding is not a constant. An
 * argument to a standard function (`Object.keys(T)`) is a read, except the
 * first argument of one that writes it (`Object.assign(T, …)`).
 */
function handsOn(ts: typeof TypeScript, checker: TypeScript.TypeChecker, program: TypeScript.Program, id: TypeScript.Identifier): boolean {
  let top: TypeScript.Node = id;
  for (;;) {
    const up: TypeScript.Node = top.parent;
    if ((ts.isPropertyAccessExpression(up) || ts.isElementAccessExpression(up)) && up.expression === top) top = up;
    else if (ts.isParenthesizedExpression(up) || ts.isNonNullExpression(up) || ts.isAsExpression(up) || ts.isSatisfiesExpression(up)) top = up;
    else break;
  }
  const parent = top.parent;
  let flows = (ts.isVariableDeclaration(parent) && parent.initializer === top)
    || (ts.isReturnStatement(parent))
    || (ts.isArrowFunction(parent) && parent.body === top)
    || (ts.isBinaryExpression(parent) && parent.operatorToken.kind === ts.SyntaxKind.EqualsToken && parent.right === top)
    || ts.isArrayLiteralExpression(parent)
    || (ts.isPropertyAssignment(parent) && parent.initializer === top) || ts.isShorthandPropertyAssignment(parent);
  if (!flows && (ts.isCallExpression(parent) || ts.isNewExpression(parent)) && parent.arguments?.includes(top as TypeScript.Expression)) {
    const declaration = safe(() => checker.getResolvedSignature(parent)?.declaration);
    const standard = declaration && program.isSourceFileDefaultLibrary(declaration.getSourceFile());
    const name = declaration && "name" in declaration && declaration.name && ts.isIdentifier(declaration.name as TypeScript.Node) ? (declaration.name as TypeScript.Identifier).text : "";
    flows = !standard || (ARGUMENT_WRITES.has(name) && parent.arguments[0] === top);
  }
  if (!flows) return false;
  const primitive = (type: TypeScript.Type): boolean => (type.isUnion() ? type.types.every(primitive) : Boolean(type.flags & (ts.TypeFlags.StringLike | ts.TypeFlags.NumberLike | ts.TypeFlags.BooleanLike | ts.TypeFlags.BigIntLike | ts.TypeFlags.EnumLike | ts.TypeFlags.Null | ts.TypeFlags.Undefined | ts.TypeFlags.Void)));
  const type = safe(() => checker.getTypeAtLocation(top));
  return !type || !primitive(type);
}

/** Mutating methods: the receiver is written (the effects walk's list, plus `Map`/`Set` methods). */
const RECEIVER_WRITES = new Set(["sort", "push", "splice", "pop", "shift", "unshift", "reverse", "fill", "copyWithin", "set", "delete", "clear", "add"]);

/**
 * A `module-read` of a constant: a module-level `const` holding data no code in
 * the Program writes (literals, a regular expression, arrays and objects of
 * them, `new Set`/`new Map` of them, `Object.freeze` of them). A `g` or `y`
 * regular expression read by `.exec` or `.test` keeps `lastIndex`: not a constant.
 */
function constantRead(ts: typeof TypeScript, checker: TypeScript.TypeChecker, program: TypeScript.Program, witness: { absPath: string; span: { startLine: number; startColumn: number } }, written: Set<TypeScript.Symbol>): boolean {
  const source = program.getSourceFile(witness.absPath);
  if (!source) return false;
  const position = source.getPositionOfLineAndCharacter(witness.span.startLine - 1, witness.span.startColumn - 1);
  const id = identifierAt(ts, source, position);
  const symbol = id && aliased(ts, checker, id);
  const declaration = symbol?.valueDeclaration;
  if (!symbol || !declaration || written.has(symbol) || !ts.isVariableDeclaration(declaration) || !declaration.initializer) return false;
  if (!ts.isVariableDeclarationList(declaration.parent) || !(declaration.parent.flags & ts.NodeFlags.Const)) return false;
  const init = skipParens(ts, declaration.initializer);
  if (ts.isRegularExpressionLiteral(init) && /\/[a-z]*[gy][a-z]*$/.test(init.text)) {
    const use = id.parent;
    return !(ts.isPropertyAccessExpression(use) && use.expression === id && ["exec", "test", "lastIndex"].includes(use.name.text));
  }
  return constantData(ts, init, 0);
}

function constantData(ts: typeof TypeScript, node: TypeScript.Expression, depth: number): boolean {
  if (depth > 6) return false;
  const value = skipParens(ts, node);
  if (ts.isStringLiteral(value) || ts.isNumericLiteral(value) || ts.isNoSubstitutionTemplateLiteral(value) || ts.isRegularExpressionLiteral(value) || ts.isBigIntLiteral(value)) return true;
  if (value.kind === ts.SyntaxKind.TrueKeyword || value.kind === ts.SyntaxKind.FalseKeyword || value.kind === ts.SyntaxKind.NullKeyword) return true;
  if (ts.isPrefixUnaryExpression(value) && ts.isNumericLiteral(value.operand)) return true;
  if (ts.isArrayLiteralExpression(value)) return value.elements.every((e) => !ts.isSpreadElement(e) && constantData(ts, e, depth + 1));
  if (ts.isObjectLiteralExpression(value)) return value.properties.every((p) => ts.isPropertyAssignment(p) && !ts.isComputedPropertyName(p.name) && constantData(ts, p.initializer, depth + 1));
  if (ts.isNewExpression(value) && ts.isIdentifier(value.expression) && ["Set", "Map"].includes(value.expression.text)) return (value.arguments ?? []).every((a) => constantData(ts, a, depth + 1));
  if (ts.isCallExpression(value) && value.expression.getText() === "Object.freeze") return value.arguments.length === 1 && constantData(ts, value.arguments[0]!, depth + 1);
  return false;
}

function identifierAt(ts: typeof TypeScript, source: TypeScript.SourceFile, position: number): TypeScript.Identifier | undefined {
  let found: TypeScript.Identifier | undefined;
  const visit = (node: TypeScript.Node): void => {
    if (found || position < node.getFullStart() || position >= node.getEnd()) return;
    if (ts.isIdentifier(node) && node.getStart(source) === position) found = node;
    else ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

function aliased(ts: typeof TypeScript, checker: TypeScript.TypeChecker, node: TypeScript.Node): TypeScript.Symbol | undefined {
  const symbol = safeSymbol(checker, node);
  return symbol && symbol.flags & ts.SymbolFlags.Alias ? safe(() => checker.getAliasedSymbol(symbol)) : symbol;
}

function forEachIdentifier(ts: typeof TypeScript, node: TypeScript.Node, each: (id: TypeScript.Identifier) => void): void {
  if (ts.isIdentifier(node)) each(node);
  ts.forEachChild(node, (child) => forEachIdentifier(ts, child, each));
}

function skipParens(ts: typeof TypeScript, node: TypeScript.Expression): TypeScript.Expression {
  let out = node;
  while (ts.isParenthesizedExpression(out) || ts.isAsExpression(out) || ts.isSatisfiesExpression(out) || ts.isNonNullExpression(out)) out = out.expression;
  return out;
}

function place(fn: Fn): PropertyPlace {
  return { name: fn.name, file: fn.file, line: fn.line, endLine: fn.endLine };
}

function typeText(checker: TypeScript.TypeChecker, type: TypeScript.Type): string {
  return checker.typeToString(type);
}

function safeSymbol(checker: TypeScript.TypeChecker, node: TypeScript.Node): TypeScript.Symbol | undefined {
  return safe(() => checker.getSymbolAtLocation(node));
}

function safe<T>(read: () => T): T | undefined {
  try {
    return read();
  } catch {
    return undefined;
  }
}

function clip(text: string, max: number): string {
  const one = text.replace(/\s+/g, " ").trim();
  return one.length > max ? `${one.slice(0, max - 1)}…` : one;
}
