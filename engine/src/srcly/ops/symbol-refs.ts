import fs from "node:fs";
import path from "node:path";
import type * as TypeScript from "typescript";
import type { AnalysisCancellationToken } from "../../analysis/cancellation";
import { symbolRefsResultSchema, type SymbolRef, type SymbolRefTarget, type SymbolRefsResult } from "../contracts/symbol-refs";
import { nestedConfigs, type TsconfigInfo } from "../../project/tsconfig";
import { EngineError } from "../protocol";
import { checkGeneration, requireTypescript, type EngineSession, type TsTier1 } from "../session";

/** Names whose binding may throw before the op fails. */
const MAX_FAILED = 20;

type Ts = typeof TypeScript;
type Kind = SymbolRef["kind"];

/**
 * Every identifier of the Program's own files under the root, with the
 * declaration the checker binds it to (docs/dataflow-engine.md, Symbol binding).
 * srcly's symbol index joins each target to its own ids, so this op answers
 * binding only: no ids, no source symbol. `params.files` narrows it to some
 * files (relative to the root); absent means all of them.
 */
export function symbolRefsOp(session: EngineSession, params: { files?: unknown; expectedGeneration?: unknown }, cancellation?: AnalysisCancellationToken): SymbolRefsResult {
  const tier1 = requireTypescript(session.tier1(), "symbolRefs");
  checkGeneration(tier1, params.expectedGeneration);
  if (params.files !== undefined && !(Array.isArray(params.files) && params.files.every((f) => typeof f === "string"))) {
    throw new EngineError("invalid-request", "symbolRefs params.files must be a list of paths");
  }
  const { ts, program } = tier1;
  const primaryChecker = program.getTypeChecker();
  // TypeScript spells every file name with "/", on Windows too: compare in that spelling.
  const root = slash(path.resolve(tier1.root));
  const rel = (file: string) => path.posix.relative(root, slash(file));
  const own = (source: TypeScript.SourceFile) => slash(source.fileName).startsWith(`${root}/`) && !source.fileName.includes("/node_modules/") && !source.isDeclarationFile;
  const wanted = params.files ? new Set((params.files as string[]).map((f) => f.split(path.sep).join("/"))) : null;
  const sources = program
    .getSourceFiles()
    .filter((source) => own(source) && (!wanted || wanted.has(rel(source.fileName))))
    .sort((a, b) => (a.fileName < b.fileName ? -1 : a.fileName > b.fileName ? 1 : 0));

  const counts = { files: sources.length, bound: 0, unbound: 0, external: 0 };
  const targets: SymbolRefTarget[] = [];
  const implementations: SymbolRefsResult["implementations"] = [];
  const indexOf = new Map<TypeScript.Node, number>();
  const intern = (decl: TypeScript.Declaration, home: TypeScript.SourceFile) => {
    let index = indexOf.get(decl);
    if (index === undefined) {
      index = targets.push(targetOf(ts, decl, home, rel)) - 1;
      indexOf.set(decl, index);
    }
    return index;
  };
  const ownerOf = owners(tier1);
  const toSource = builtSources(tier1, root);
  let failed = 0;
  // A TypeScript assertion on one name must not lose the whole answer. Many mean the checker is broken.
  const guarded = <T>(node: TypeScript.Node, ask: () => T): T | undefined => {
    try {
      return ask();
    } catch (error) {
      if (++failed > MAX_FAILED) throw error;
      const source = node.getSourceFile();
      const { line, character } = source.getLineAndCharacterOfPosition(node.getStart(source));
      console.error(`symbolRefs: ${rel(source.fileName)}:${line + 1}:${character + 1} not bound: ${String(error)}`);
      return undefined;
    }
  };
  // Each reference to a known object's member, with the places of the members that it was found by.
  const found: [SymbolRef, Set<string>][] = [];
  const files = sources.map((primary) => {
    cancellation?.throwIfCancelled();
    // A file whose own tsconfig resolves imports differently binds in that config's Program.
    const routed = ownerOf(primary.fileName);
    const source: TypeScript.SourceFile = routed?.program.getSourceFile(primary.fileName) ?? primary;
    const checker: TypeScript.TypeChecker = routed?.checker ?? primaryChecker;
    const refs: SymbolRef[] = [];
    const place = (node: TypeScript.Node) => {
      const at = source.getLineAndCharacterOfPosition(node.getStart(source));
      return { line: at.line + 1, column: at.character + 1 };
    };
    const unresolved = (node: TypeScript.Node): SymbolRef => ({ source: null, ...place(node), endColumn: place(node).column + node.getWidth(source), kind: "read", target: null, unbound: "unresolved" });
    const visit = (node: TypeScript.Node) => {
      // `x["run"]()` names a member as a string: the same reference as `x.run()`.
      // `T["limits"]` in a type names the member `limits` of T as well (#741).
      const keyed =
        ts.isStringLiteralLike(node) &&
        ((ts.isElementAccessExpression(node.parent) && node.parent.argumentExpression === node) ||
          (ts.isLiteralTypeNode(node.parent) && ts.isIndexedAccessTypeNode(node.parent.parent) && node.parent.parent.indexType === node.parent));
      // `super(…)` in a constructor constructs the base class: it binds to the class, as `new Base()` does.
      const superCall = node.kind === ts.SyntaxKind.SuperKeyword && ts.isCallExpression(node.parent) && node.parent.expression === node;
      if (ts.isIdentifier(node) || ts.isPrivateIdentifier(node) || keyed || superCall) {
        const ref = guarded(node, () => bind(ts, checker, source, node as BoundNode, own, intern, toSource, found)) ?? unresolved(node);
        if (ref === "skip") return;
        if (ref !== "external") ref.source = enclosing(ts, node, source, intern);
        if (ref === "external") counts.external += 1;
        else {
          if (ref.target !== null) counts.bound += 1;
          else counts.unbound += 1;
          refs.push(ref);
        }
        return;
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
    return { file: rel(primary.fileName), refs };
  });
  // The rest asks the checker for types, so it comes after the binding: which of two equal types the checker keeps
  // depends on what it was asked first, and a name must bind as it does without these questions.
  // A member that the program replaces may not be the one that runs: every file is read, also when only some are asked for.
  const replaced = new Set<string>();
  const asked = new Set(sources);
  for (const primary of program.getSourceFiles()) {
    if (!own(primary)) continue;
    cancellation?.throwIfCancelled();
    const routed = ownerOf(primary.fileName);
    const source = routed?.program.getSourceFile(primary.fileName) ?? primary;
    const checker = routed?.checker ?? primaryChecker;
    const visit = (node: TypeScript.Node) => {
      guarded(node, () => replacedBy(ts, checker, node).forEach((decl) => replaced.add(placeOf(decl))));
      if (asked.has(primary))
        guarded(node, () => {
          for (const [member, of] of standsFor(ts, checker, node)) {
            // A workspace package's built `.d.ts` is followed to its source, as a reference to it is.
            const known = of.flatMap((s) => (s.declarations?.[0]?.getSourceFile().isDeclarationFile ? toSource(checker, s, undefined) : s)?.declarations ?? []).filter((d) => d !== member && own(d.getSourceFile()));
            if (known.length) implementations.push({ member: intern(member, member.getSourceFile()), of: [...new Set(known.map((d) => intern(d, d.getSourceFile())))] });
          }
        });
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  for (const [ref, places] of found) if ([...places].some((place) => replaced.has(place))) delete ref.own;

  return symbolRefsResultSchema.parse({
    outcome: "ok",
    generation: tier1.generation.id,
    programHash: tier1.generation.programHash,
    tsconfig: tier1.generation.tsconfig,
    typescript: tier1.generation.typescript,
    nullProof: tier1.generation.nullProof,
    reason: null,
    targets,
    implementations,
    files,
    counts,
  });
}

const slash = (file: string) => file.split(path.sep).join("/");

export type Routed = { program: TypeScript.Program; checker: TypeScript.TypeChecker };
const routedByTier = new WeakMap<TsTier1, Map<string, Routed>>();
const nestedByTier = new WeakMap<TsTier1, TsconfigInfo[]>();

/**
 * The Program a file binds in, when it is not the primary. The primary Program uses one
 * config's options, so a file whose nearest config resolves modules differently (other
 * `paths`, `baseUrl`, `moduleResolution`, conditions; a monorepo app beside the package)
 * would resolve `@/x` or `pkg` against the wrong target.
 * Such a config gets its own Program, built on first use and kept with the tier.
 */
export function owners(tier1: TsTier1): (file: string) => Routed | undefined {
  const { ts, resolution } = tier1;
  const primary = resolution.primary;
  // Every option that changes where an import resolves, or which JSX runtime a tag binds to.
  const resolves = (o: TypeScript.CompilerOptions) =>
    JSON.stringify([
      o.paths ?? null,
      // TypeScript resolves `paths` against `baseUrl` when one is set, else against the config that declared them.
      o.baseUrl ?? (o.paths ? (o.pathsBasePath ?? null) : null),
      o.moduleResolution ?? null,
      o.module ?? null,
      o.customConditions ?? null,
      o.resolvePackageJsonExports ?? null,
      o.resolvePackageJsonImports ?? null,
      o.rootDirs ?? null,
      o.allowJs ?? null,
      o.jsx ?? null,
      o.jsxImportSource ?? null,
      o.types ?? null,
    ]);
  // A config below the root that discovery never read (a root config with files of its own hides it) can
  // still own files of the primary: the deepest config holding a file decides how its imports resolve.
  let nested = nestedByTier.get(tier1);
  if (!nested) nestedByTier.set(tier1, (nested = nestedConfigs(ts, tier1.args.root, resolution.configs.map((c) => c.file), primary.fileNames)));
  const differs = [...resolution.configs, ...nested].filter((c) => c.file !== primary.file && c.fileNames.length > 0 && resolves(c.options) !== resolves(primary.options));
  if (!differs.length) return () => undefined;
  const nearest = new Map<string, (typeof differs)[number]>();
  for (const config of [primary, ...differs]) {
    const dir = path.dirname(config.file);
    for (const file of config.fileNames) {
      const seen = nearest.get(file);
      if (!seen || dir.length > path.dirname(seen.file).length) nearest.set(file, config);
    }
  }
  let built = routedByTier.get(tier1);
  if (!built) routedByTier.set(tier1, (built = new Map()));
  const cache = built;
  return (file) => {
    const config = nearest.get(file);
    if (!config || config.file === primary.file) return undefined;
    let routed = cache.get(config.file);
    if (!routed) {
      const program = ts.createProgram(config.fileNames, config.options);
      routed = { program, checker: program.getTypeChecker() };
      cache.set(config.file, routed);
    }
    return routed;
  };
}

/**
 * A declaration in a built `.d.ts` under the root (a workspace package another project imports
 * through its `dist`), followed to its source: the file its declaration map names, else the
 * declaration file the checker resolved with its output folder swapped for `src`
 * (`dist/readers.d.ts` → `src/readers.ts`, the convention a bundled build without maps leaves), and the same
 * export path looked up there by the checker (`tick`, `Runner.run`, `default`). Each alias hop
 * is tried first, so a named import reaches the module it was imported from, not a bundle chunk.
 * Nothing found means the reference stays external: no guessed module.
 */
const OUTPUT_FOLDERS = new Set(["dist", "build", "lib", "out", "types"]);

function builtSources(tier1: TsTier1, root: string) {
  const { ts, program } = tier1;
  // The package's source is in the primary Program, whichever Program bound the reference.
  const checker = program.getTypeChecker();
  const built = (file: TypeScript.SourceFile) => file.isDeclarationFile && slash(file.fileName).startsWith(`${root}/`) && !file.fileName.includes("/node_modules/");
  const sourceOf = (file: TypeScript.SourceFile): TypeScript.SourceFile | undefined => {
    // A declaration map names the source the build read: that, when there is one.
    const map = `${file.fileName}.map`;
    if (fs.existsSync(map)) {
      try {
        const parsed = JSON.parse(fs.readFileSync(map, "utf8")) as { sources?: unknown; sourceRoot?: unknown };
        const base = typeof parsed.sourceRoot === "string" ? path.resolve(path.dirname(map), parsed.sourceRoot) : path.dirname(map);
        const first = Array.isArray(parsed.sources) && typeof parsed.sources[0] === "string" ? path.resolve(base, parsed.sources[0]) : undefined;
        const hit = first ? program.getSourceFile(first.split(path.sep).join("/")) : undefined;
        return hit && !hit.isDeclarationFile ? hit : undefined;
      } catch {
        return undefined;
      }
    }
    // Else the build's convention: the output folder swapped for `src`.
    const stem = file.fileName.replace(/\.d\.[mc]?ts$/, "");
    // The last output folder in the path is the one the build wrote (`packages/lib/dist/x`: `dist`).
    const parts = stem.split("/");
    let out = parts.length - 2;
    while (out >= 0 && !OUTPUT_FOLDERS.has(parts[out])) out -= 1;
    if (out < 0) return undefined;
    const swapped = [...parts.slice(0, out), "src", ...parts.slice(out + 1)].join("/");
    for (const ext of [".ts", ".tsx", ".mts", "/index.ts", "/index.tsx"]) {
      const hit = program.getSourceFile(swapped + ext);
      if (hit && !hit.isDeclarationFile) return hit;
    }
    return undefined;
  };
  /** The names from the module down to the declaration: `["Runner", "run"]`; undefined inside a body. */
  const pathOf = (decl: TypeScript.Declaration): string[] | undefined => {
    const own = ts.isExportAssignment(decl) ? "default" : ts.isExportSpecifier(decl) ? decl.name.text : (() => {
      const name = ts.getNameOfDeclaration(decl);
      return name && (ts.isIdentifier(name) || ts.isStringLiteral(name)) ? name.text : undefined;
    })();
    if (!own) return undefined;
    const names = [own];
    for (let at = decl.parent; at && !ts.isSourceFile(at); at = at.parent) {
      if (ts.isClassDeclaration(at) || ts.isInterfaceDeclaration(at) || ts.isEnumDeclaration(at) || ts.isModuleDeclaration(at)) {
        if (!at.name || !ts.isIdentifier(at.name)) return undefined;
        names.unshift(at.name.text);
      } else if (ts.isModuleBlock(at) || ts.isVariableDeclaration(at) || ts.isVariableDeclarationList(at) || ts.isVariableStatement(at) || ts.isExportDeclaration(at) || ts.isNamedExports(at)) {
        continue;
      } else if (!ts.isClassElement(decl) && !ts.isTypeElement(decl) && !ts.isEnumMember(decl)) {
        return undefined;
      }
    }
    return names;
  };
  const follow = (symbol: TypeScript.Symbol | undefined) => (symbol && symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol);
  const lookup = (module: TypeScript.SourceFile, names: string[]): TypeScript.Symbol | undefined => {
    const moduleSymbol = checker.getSymbolAtLocation(module);
    if (!moduleSymbol) return undefined;
    let found = follow(checker.tryGetMemberInModuleExports(names[0], moduleSymbol));
    for (const name of names.slice(1)) {
      const key = ts.escapeLeadingUnderscores(name);
      found = found && (found.members?.get(key) ?? found.exports?.get(key));
    }
    return found;
  };
  return (bound: TypeScript.TypeChecker, symbol: TypeScript.Symbol, alias: TypeScript.Symbol | undefined): TypeScript.Symbol | undefined => {
    const hops: TypeScript.Declaration[] = [];
    // `const { default: x } = await import("cjs")` names an alias TypeScript made up, with no declaration
    // to step through: `getImmediateAliasedSymbol` asserts on it.
    for (let at: TypeScript.Symbol | undefined = alias; at && at.flags & ts.SymbolFlags.Alias && at.declarations?.length; ) {
      const next = bound.getImmediateAliasedSymbol(at);
      if (next?.declarations?.[0]) hops.push(next.declarations[0]);
      at = next;
    }
    hops.push(...(symbol.declarations ?? []));
    for (const decl of hops) {
      const file = decl.getSourceFile();
      if (!built(file)) continue;
      const module = sourceOf(file);
      const names = module && pathOf(decl);
      const found = module && names ? lookup(module, names) : undefined;
      if (found?.declarations?.length) return found;
    }
    return undefined;
  };
}

type BoundNode = TypeScript.Identifier | TypeScript.PrivateIdentifier | TypeScript.StringLiteralLike | TypeScript.SuperExpression;

function bind(
  ts: Ts,
  checker: TypeScript.TypeChecker,
  source: TypeScript.SourceFile,
  node: BoundNode,
  own: (source: TypeScript.SourceFile) => boolean,
  intern: (decl: TypeScript.Declaration, home: TypeScript.SourceFile) => number,
  toSource: (bound: TypeScript.TypeChecker, symbol: TypeScript.Symbol, alias: TypeScript.Symbol | undefined) => TypeScript.Symbol | undefined,
  found: [SymbolRef, Set<string>][],
): SymbolRef | "external" | "skip" {
  const parent = node.parent;
  if (!parent || skipped(ts, node, parent)) return "skip";
  // An import or export clause's name locates the symbol it binds, but is not a use.
  const clause = ts.isImportSpecifier(parent) || ts.isImportClause(parent) || ts.isNamespaceImport(parent) || ts.isExportSpecifier(parent) || ts.isNamespaceExport(parent);
  // `import type { A }` and `export type { A }` name the type side of a split name.
  const typeOnly = clause && typeOnlyClause(ts, parent);
  const shorthand = ts.isShorthandPropertyAssignment(parent) && parent.name === node;
  // A declaration's own name is not a reference; `{ action }` is the one name that is both.
  if (!clause && !shorthand && (parent as { name?: TypeScript.Node }).name === node && isDeclaration(ts, parent)) return "skip";
  const position = typePosition(ts, node);
  const inType = position !== "code";
  let symbol = shorthand
    ? checker.getShorthandAssignmentValueSymbol(parent)
    : ts.isExportSpecifier(parent) && ts.isIdentifier(node)
      ? (checker.getExportSpecifierLocalTargetSymbol(parent) ?? checker.getSymbolAtLocation(node))
      : checker.getSymbolAtLocation(node);
  const alias = symbol && symbol.flags & ts.SymbolFlags.Alias ? symbol : undefined;
  if (alias) symbol = checker.getAliasedSymbol(alias);
  const start = source.getLineAndCharacterOfPosition(node.getStart(source));
  const syntactic = kindOf(ts, node);
  // A heritage clause keeps its own kind, whichever side of a name it binds.
  // `super(…)` constructs the base class, as `new Base()` does.
  const kind: Kind = node.kind === ts.SyntaxKind.SuperKeyword ? "instantiate" : syntactic === "extends" || syntactic === "implements" ? syntactic : inType ? "type" : syntactic;
  const ref: SymbolRef = { source: null, line: start.line + 1, column: start.character + 1, endColumn: start.character + 1 + node.getWidth(source), kind, target: null, unbound: null, ...(clause ? { clause: true as const } : {}) };
  // `typeof x` in a type names the value x.
  let decl = symbol ? pick(ts, symbol, position === "type" || typeOnly) : undefined;
  // A workspace package imported through its built `.d.ts`: the same declaration in its source.
  if (symbol && decl?.getSourceFile().isDeclarationFile) {
    const fromSource = toSource(checker, symbol, alias);
    const sourceDecl = fromSource ? pick(ts, fromSource, position === "type") : undefined;
    if (sourceDecl) decl = sourceDecl;
  }
  // The receiver's own member stands alone when its declared type names none of the program's own: a library's type, `Record<string, F>`.
  const places = new Set<string>();
  const held = heldMember(ts, checker, node, decl, places);
  const mine = held && own(held.getSourceFile()) ? held : undefined;
  decl ??= mine;
  if (!decl) {
    const receiver = (ts.isPropertyAccessExpression(parent) && parent.name === node) || (ts.isElementAccessExpression(parent) && parent.argumentExpression === node) ? parent.expression : null;
    const any = receiver ? (checker.getTypeAtLocation(receiver).flags & ts.TypeFlags.Any) !== 0 : false;
    return { ...ref, target: null, unbound: any ? "any" : "unresolved" };
  }
  // A member of a union means each class's own member: every one is a target, the program's own only.
  const all = [decl, ...(symbol && !alias ? siblings(ts, symbol, decl) : [])].filter((d) => own(d.getSourceFile()));
  if (!all.length && mine) all.push(mine);
  if (!all.length) return "external";
  const [first, ...rest] = all.map((d) => intern(d, d.getSourceFile()));
  const bound: SymbolRef = { ...ref, target: first, unbound: null, ...(rest.length ? { also: rest } : {}), ...(mine ? { own: intern(mine, mine.getSourceFile()) } : {}) };
  // The write that replaces a member names that member.
  if (mine) found.push([bound, kind === "write" ? places : places.add(placeOf(mine))]);
  return bound;
}

/**
 * The member that a known object itself has, for a name that its declared type binds. In
 * `const X: T = { run() {} }` the checker binds `X.run` to `T.run`, and the program runs X's own `run`.
 * Known means a `const` that holds an object literal or a `new C()`, or a property that such a literal
 * holds; `super.run` is the base class's. A receiver that only its type names (a parameter, `this`, an
 * entry of a list) has no known member.
 */
function heldMember(ts: Ts, checker: TypeScript.TypeChecker, node: BoundNode, bound: TypeScript.Declaration | undefined, places: Set<string>): TypeScript.Declaration | undefined {
  const parent = node.parent;
  if (!(ts.isPropertyAccessExpression(parent) && parent.name === node) && !(ts.isElementAccessExpression(parent) && parent.argumentExpression === node)) return undefined;
  if (parent.expression.kind === ts.SyntaxKind.SuperKeyword) return bound;
  return memberOf(ts, checker, valueOf(ts, checker, parent.expression, places), (node as TypeScript.Identifier).text);
}

/** The object literal or `new` that an expression is known to be, through `const` names, imports, casts and literal properties, whose places it adds. */
function valueOf(ts: Ts, checker: TypeScript.TypeChecker, expr: TypeScript.Expression, places: Set<string>, depth = 0): TypeScript.Expression | undefined {
  while (ts.isParenthesizedExpression(expr) || ts.isAsExpression(expr) || ts.isSatisfiesExpression(expr) || ts.isNonNullExpression(expr)) expr = expr.expression;
  if (ts.isObjectLiteralExpression(expr) || ts.isNewExpression(expr)) return expr;
  if (depth > 8) return undefined;
  const held = (symbol: TypeScript.Symbol | undefined) => {
    const decl = (symbol && symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol)?.valueDeclaration;
    const fixed = decl && ts.isVariableDeclaration(decl) && ts.isIdentifier(decl.name) && ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const;
    return fixed && decl.initializer ? valueOf(ts, checker, decl.initializer, places, depth + 1) : undefined;
  };
  if (ts.isIdentifier(expr)) return held(checker.getSymbolAtLocation(expr));
  const name = ts.isPropertyAccessExpression(expr) ? expr.name.text : ts.isElementAccessExpression(expr) && ts.isStringLiteralLike(expr.argumentExpression) ? expr.argumentExpression.text : undefined;
  if (name === undefined) return undefined;
  const member = memberOf(ts, checker, valueOf(ts, checker, (expr as TypeScript.PropertyAccessExpression).expression, places, depth + 1), name);
  if (member) places.add(placeOf(member));
  if (member && ts.isShorthandPropertyAssignment(member)) return held(checker.getShorthandAssignmentValueSymbol(member));
  return member && ts.isPropertyAssignment(member) ? valueOf(ts, checker, member.initializer, places, depth + 1) : undefined;
}

/** A declaration's place, the same in every Program that reads its file. */
const placeOf = (decl: TypeScript.Declaration) => `${decl.getSourceFile().fileName}:${decl.pos}`;

/** The members of a known object that `X.run = …` or `Object.assign(X, { run })` replaces: X may then run another function. */
function replacedBy(ts: Ts, checker: TypeScript.TypeChecker, node: TypeScript.Node): TypeScript.Declaration[] {
  const known = (expr: TypeScript.Expression) => valueOf(ts, checker, expr, new Set());
  const name = ts.isPropertyAccessExpression(node) ? node.name : ts.isElementAccessExpression(node) && ts.isStringLiteralLike(node.argumentExpression) ? node.argumentExpression : undefined;
  if (name && kindOf(ts, name) === "write") {
    const member = memberOf(ts, checker, known((node as TypeScript.PropertyAccessExpression).expression), name.text);
    return member ? [member] : [];
  }
  if (!ts.isCallExpression(node) || node.arguments.length < 2 || !ts.isPropertyAccessExpression(node.expression) || node.expression.getText() !== "Object.assign") return [];
  const value = known(node.arguments[0]);
  if (!value) return [];
  const given = node.arguments.slice(1).map((arg) => checker.getTypeAtLocation(arg)).flatMap((type) => (type.isUnion() ? type.types : [type]));
  const gives = (key: string) => given.some((type) => type.flags & ts.TypeFlags.Any || checker.getPropertyOfType(type, key));
  return checker.getPropertiesOfType(checker.getTypeAtLocation(value)).flatMap((p) => (gives(p.name) ? (memberOf(ts, checker, value, p.name) ?? []) : []));
}

/**
 * The members that a declaration stands in for: `T.run` for the `run` of an object literal where a `T` is
 * expected, `I.run` or `Base.run` for the `run` of a class that implements I or extends Base, and the same
 * member of every type above those. A call that binds to one of them can run the declaration.
 */
function standsFor(ts: Ts, checker: TypeScript.TypeChecker, node: TypeScript.Node): [TypeScript.Declaration, TypeScript.Symbol[]][] {
  const literal = ts.isObjectLiteralExpression(node);
  if (!literal && !(ts.isClassLike(node) && node.heritageClauses)) return [];
  // A literal's data has no symbol in srcly's index: only what can run is reported.
  const members = (literal ? node.properties : (node as TypeScript.ClassLikeDeclaration).members).filter(
    (m) => m.name && !ts.isComputedPropertyName(m.name) && !ts.isPrivateIdentifier(m.name) && !(ts.getCombinedModifierFlags(m) & ts.ModifierFlags.Static) && (!literal || ts.isMethodDeclaration(m) || ts.isAccessor(m) || (ts.isPropertyAssignment(m) && ts.isFunctionLike(m.initializer))),
  );
  if (literal && !members.length) return [];
  const types = new Set<TypeScript.Type>();
  const above = (type: TypeScript.Type | undefined) => {
    if (!type || types.has(type)) return;
    types.add(type);
    if (type.isUnionOrIntersection()) type.types.forEach(above);
    type.symbol?.declarations?.forEach(heritage);
  };
  const heritage = (decl: TypeScript.Node) => {
    if (!ts.isClassLike(decl) && !ts.isInterfaceDeclaration(decl)) return;
    for (const clause of decl.heritageClauses ?? []) for (const base of clause.types) above(checker.getTypeAtLocation(base));
  };
  if (literal) above(checker.getContextualType(node));
  else heritage(node);
  const of = (name: string) => [...types].flatMap((type) => (type.isUnion() ? [] : (checker.getPropertyOfType(type, name) ?? [])));
  const out = members.map((member): [TypeScript.Declaration, TypeScript.Symbol[]] => {
    const name = (member.name as TypeScript.Identifier).text;
    return [member, of(name)];
  });
  // `class Lazy extends Core implements Rel {}`: Core's own `get` is what runs for `Rel.get`.
  if (!literal && node.heritageClauses?.length === 2) {
    const made = checker.getTypeAtLocation(node);
    const promised = node.heritageClauses[1].types.flatMap((base) => checker.getPropertiesOfType(checker.getTypeAtLocation(base)));
    for (const { name } of promised) {
      const member = checker.getPropertyOfType(made, name)?.valueDeclaration;
      if (member && ts.isClassElement(member) && member.parent !== node) out.push([member, of(name)]);
    }
  }
  return out;
}

/** An object's own member: a literal's property, or a member of the class that `new` makes, an inherited one included. */
function memberOf(ts: Ts, checker: TypeScript.TypeChecker, value: TypeScript.Expression | undefined, name: string): TypeScript.Declaration | undefined {
  const decl = value && checker.getPropertyOfType(checker.getTypeAtLocation(value), name)?.valueDeclaration;
  return decl && (ts.isObjectLiteralElementLike(decl) || ts.isClassElement(decl)) ? decl : undefined;
}

/** Identifiers that are syntax, not a use: import and export clauses, labels, a JSX closing tag. */
function skipped(ts: Ts, node: TypeScript.Node, parent: TypeScript.Node): boolean {
  if (ts.isLabeledStatement(parent) || ts.isBreakOrContinueStatement(parent)) return true;
  if (ts.isJsxClosingElement(parent)) return true;
  if (ts.isMetaProperty(parent)) return true;
  // `as const` is a keyword written as a type name; `undefined` is a value with no declaration.
  if (ts.isTypeReferenceNode(parent) && ts.isConstTypeReference(parent)) return true;
  if (ts.isIdentifier(node) && node.text === "undefined" && !ts.isPropertyAccessExpression(parent)) return true;
  // The tag name's right side in `<a.b>` is still a use; a JSX attribute name is a prop declaration.
  return ts.isJsxAttribute(parent) && parent.name === node;
}

/**
 * Where the identifier sits: in code, in a type (an annotation, a type argument, `import("…").T`),
 * or in `typeof x` inside a type, which names a value.
 */
function typePosition(ts: Ts, node: TypeScript.Node): "code" | "type" | "typeof" {
  let typeofSeen = false;
  for (let at = node.parent; at && !ts.isSourceFile(at); at = at.parent) {
    // `class A extends B<T>`: B is a value; `implements B` and an interface's `extends B` name a type.
    // T was a type node on the way up.
    if (ts.isExpressionWithTypeArguments(at) && ts.isHeritageClause(at.parent)) {
      return at.parent.token === ts.SyntaxKind.ImplementsKeyword || ts.isInterfaceDeclaration(at.parent.parent) ? "type" : "code";
    }
    if (ts.isExpressionWithTypeArguments(at) && !ts.isTypeNode(at.parent)) return "code";
    if (ts.isTypeQueryNode(at) || (ts.isImportTypeNode(at) && at.isTypeOf)) typeofSeen = true;
    if (ts.isTypeNode(at) && !ts.isExpressionWithTypeArguments(at)) return typeofSeen ? "typeof" : "type";
    if (ts.isStatement(at) || ts.isBlock(at) || ts.isPropertyAccessExpression(at) || ts.isCallExpression(at) || ts.isNewExpression(at) || ts.isBinaryExpression(at)) return "code";
  }
  return "code";
}

function kindOf(ts: Ts, node: TypeScript.Node): Kind {
  let expr: TypeScript.Node = node;
  const parent = node.parent;
  // `a.b`: the member name stands for the whole access; the receiver `a` is a read.
  if ((ts.isPropertyAccessExpression(parent) && parent.name === node) || (ts.isQualifiedName(parent) && parent.right === node) || (ts.isElementAccessExpression(parent) && parent.argumentExpression === node)) expr = parent;
  while (ts.isParenthesizedExpression(expr.parent) || ts.isNonNullExpression(expr.parent) || ts.isAsExpression(expr.parent) || ts.isSatisfiesExpression(expr.parent)) expr = expr.parent;
  const up = expr.parent;
  if (ts.isExpressionWithTypeArguments(up) && ts.isHeritageClause(up.parent)) return up.parent.token === ts.SyntaxKind.ImplementsKeyword ? "implements" : "extends";
  if ((ts.isCallExpression(up) || ts.isDecorator(up) || ts.isTaggedTemplateExpression(up)) && (up as { expression?: TypeScript.Node; tag?: TypeScript.Node }).expression === expr) return "call";
  if (ts.isTaggedTemplateExpression(up) && up.tag === expr) return "call";
  if (ts.isNewExpression(up) && up.expression === expr) return "instantiate";
  if ((ts.isJsxOpeningElement(up) || ts.isJsxSelfClosingElement(up)) && up.tagName === expr) return "call";
  if (ts.isBinaryExpression(up) && up.left === expr && up.operatorToken.kind >= ts.SyntaxKind.FirstAssignment && up.operatorToken.kind <= ts.SyntaxKind.LastAssignment) return "write";
  if ((ts.isPrefixUnaryExpression(up) || ts.isPostfixUnaryExpression(up)) && (up.operator === ts.SyntaxKind.PlusPlusToken || up.operator === ts.SyntaxKind.MinusMinusToken)) return "write";
  return "read";
}

/** `ts.isDeclaration` is internal to TypeScript; it is on the runtime object of every supported version. */
const isDeclaration = (ts: Ts, node: TypeScript.Node) => (ts as unknown as { isDeclaration(n: TypeScript.Node): boolean }).isDeclaration(node);

/** The nearest named declaration a node sits in: a function, class, member, variable or type. */
function enclosing(ts: Ts, node: TypeScript.Node, home: TypeScript.SourceFile, intern: (decl: TypeScript.Declaration, home: TypeScript.SourceFile) => number): number | null {
  for (let at = node.parent; at && !ts.isSourceFile(at); at = at.parent) {
    const named =
      // An overload signature has no body; the implementation is the declaration.
      (ts.isFunctionDeclaration(at) && at.body !== undefined) ||
      ts.isClassDeclaration(at) ||
      ts.isMethodDeclaration(at) ||
      ts.isGetAccessorDeclaration(at) ||
      ts.isSetAccessorDeclaration(at) ||
      ts.isPropertyDeclaration(at) ||
      ts.isPropertyAssignment(at) ||
      ts.isInterfaceDeclaration(at) ||
      ts.isTypeAliasDeclaration(at) ||
      ts.isEnumDeclaration(at) ||
      (ts.isVariableDeclaration(at) && ts.isIdentifier(at.name));
    // `node` itself may be the declaration's name (`{ action }`); the name is in its declaration.
    if (named && (at as TypeScript.NamedDeclaration).name) return intern(at as TypeScript.Declaration, home);
    if (ts.isConstructorDeclaration(at)) return intern(at, home);
    // `export default () => …`, `export default function () {}` and `export default class {}`
    // have no name: each is the declaration `default`, where srcly's index puts `file#default`.
    // So is `export default memo(() => …)`, a call that takes a function, and an anonymous class.
    if (ts.isExportAssignment(at) && !at.isExportEquals && defaultUnit(ts, at.expression)) return intern(at, home);
    if (((ts.isFunctionDeclaration(at) && at.body !== undefined) || ts.isClassDeclaration(at)) && !at.name) return intern(at, home);
  }
  return null;
}

/** A default export's value that srcly's index declares as `file#default`: a function, a call that takes one, or a class. */
function defaultUnit(ts: Ts, value: TypeScript.Expression): boolean {
  const fn = (e: TypeScript.Node) => ts.isArrowFunction(e) || ts.isFunctionExpression(e);
  return fn(value) || ts.isClassExpression(value) || (ts.isCallExpression(value) && value.arguments.some(fn));
}

/**
 * The other declarations a name means at once: a member of a union, declared once per class or
 * interface. Overloads, a class merged with its interface and one owner's accessors are one member.
 */
function siblings(ts: Ts, symbol: TypeScript.Symbol, chosen: TypeScript.Declaration): TypeScript.Declaration[] {
  const decls = symbol.declarations ?? [];
  if (decls.length < 2) return [];
  const member = (d: TypeScript.Declaration) => ts.isClassElement(d) || ts.isTypeElement(d) || ts.isObjectLiteralElementLike(d);
  if (!decls.every(member)) return [];
  const ownerOf = (d: TypeScript.Declaration) => (d.parent && (ts.isClassLike(d.parent) || ts.isInterfaceDeclaration(d.parent) || ts.isTypeLiteralNode(d.parent) || ts.isObjectLiteralExpression(d.parent)) ? d.parent : undefined);
  const owner = (d: TypeScript.Declaration) => {
    const at = ownerOf(d);
    const name = at && (at as { name?: TypeScript.Node }).name;
    // A class and an interface of one name are one owner (declaration merging).
    return name && ts.isIdentifier(name) ? `${at.getSourceFile().fileName}#${name.text}` : at;
  };
  const seen = new Set([owner(chosen)]);
  const out: TypeScript.Declaration[] = [];
  for (const d of decls) {
    const key = owner(d);
    if (key === undefined || seen.has(key)) continue;
    seen.add(key);
    out.push(d);
  }
  return out;
}

function typeOnlyClause(ts: Ts, clause: TypeScript.Node): boolean {
  if ((ts.isImportSpecifier(clause) || ts.isExportSpecifier(clause)) && clause.isTypeOnly) return true;
  for (let at: TypeScript.Node | undefined = clause; at; at = at.parent) {
    if (ts.isImportClause(at)) return at.isTypeOnly;
    if (ts.isExportDeclaration(at)) return at.isTypeOnly;
    if (ts.isImportDeclaration(at)) return false;
  }
  return false;
}

const isTypeDecl = (ts: Ts, d: TypeScript.Declaration) => ts.isInterfaceDeclaration(d) || ts.isTypeAliasDeclaration(d);

/** The declaration the location means: in a type, a type-side one; in code, a value-side one. */
function pick(ts: Ts, symbol: TypeScript.Symbol, inType: boolean): TypeScript.Declaration | undefined {
  const decls = symbol.declarations ?? [];
  if (decls.length < 2) return decls[0];
  // Overload signatures, then the body: the body is the declaration.
  const body = decls.find((d) => ts.isFunctionLike(d) && (d as { body?: TypeScript.Node }).body !== undefined);
  if (body && decls.every((d) => ts.isFunctionLike(d))) return body;
  const typeSide = decls.find((d) => isTypeDecl(ts, d) || ts.isClassDeclaration(d) || ts.isEnumDeclaration(d));
  const valueSide = decls.find((d) => !isTypeDecl(ts, d));
  return (inType ? typeSide : valueSide) ?? decls[0];
}

function targetOf(ts: Ts, decl: TypeScript.Declaration, home: TypeScript.SourceFile, rel: (file: string) => string): SymbolRefTarget {
  const file = rel(home.fileName);
  if (ts.isSourceFile(decl)) return { file, name: "*", line: 1, column: 1, meaning: "value", scope: "module" };
  const name = ts.getNameOfDeclaration(decl);
  const text = ts.isConstructorDeclaration(decl) ? "constructor" : ts.isExportAssignment(decl) && !decl.isExportEquals ? "default" : name && (ts.isIdentifier(name) || ts.isPrivateIdentifier(name) || ts.isStringLiteral(name) || ts.isNumericLiteral(name)) ? name.text : "default";
  // `export default <expression>` and an anonymous `export default function` anchor at what follows
  // `default`, where srcly's tree-sitter index puts `file#default`.
  const after = !name && ts.canHaveModifiers(decl) ? ts.getModifiers(decl)?.find((m) => m.kind === ts.SyntaxKind.DefaultKeyword) : undefined;
  // A constructor anchors at its keyword, after any modifier (`private constructor`), where the index names it.
  const keyword = ts.isConstructorDeclaration(decl) ? decl.getChildren(home).find((child) => child.kind === ts.SyntaxKind.ConstructorKeyword) : undefined;
  const anchor = keyword ?? (ts.isExportAssignment(decl) ? decl.expression : (name ?? decl));
  const start = after ? after.end + (home.text.slice(after.end).match(/^\s*/)?.[0].length ?? 0) : anchor.getStart(home);
  const at = home.getLineAndCharacterOfPosition(start);
  return { file, name: text, line: at.line + 1, column: at.character + 1, meaning: ts.isTypeParameterDeclaration(decl) || isTypeDecl(ts, decl) ? "type" : "value", scope: scopeOf(ts, decl) };
}

function scopeOf(ts: Ts, decl: TypeScript.Node): SymbolRefTarget["scope"] {
  if (ts.isClassElement(decl) || ts.isTypeElement(decl) || ts.isEnumMember(decl) || ts.isObjectLiteralElementLike(decl)) return "member";
  let at = decl.parent;
  while (at && (ts.isVariableDeclaration(at) || ts.isVariableDeclarationList(at) || ts.isVariableStatement(at) || ts.isBindingElement(at) || ts.isObjectBindingPattern(at) || ts.isArrayBindingPattern(at))) at = at.parent;
  return at && ts.isSourceFile(at) ? "module" : "local";
}
