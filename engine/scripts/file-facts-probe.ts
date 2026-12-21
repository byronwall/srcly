import path from "node:path";
import type * as TypeScript from "typescript";
import { analyzeFunctionEffects, describeCallable, directEffects, type Fact } from "../src/analysis/effects/function-effects";
import { fileFactsOp, guardPlace } from "../src/srcly/ops/file-facts";
import { fileSignalsOp } from "../src/srcly/ops/file-signals";
import { owners } from "../src/srcly/ops/symbol-refs";
import { createEngineSession, requireTypescript } from "../src/srcly/session";

// `fileFacts` on one root at product scale: timings, counts per rule, files
// with a non-zero value per rule. Exit 1 when a program file is missing from
// the result, when two findings of one rule share a place, when a callable's
// direct effects differ from the followed walk's own (`via = []`) facts, or,
// with `--tier2 1`, when a tier-2 impossible defense has no finding at its place.
//   pnpm file-facts-probe --root <repo> [--tier2 1]
const args = new Map<string, string>();
for (let i = 2; i < process.argv.length; i += 2) args.set(process.argv[i].replace(/^--/, ""), process.argv[i + 1]);
const root = path.resolve(args.get("root") ?? ".");
const failures: string[] = [];

let t = performance.now();
const session = createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root });
const tier1 = requireTypescript(session.tier1(), "probe");
const buildMs = Math.round(performance.now() - t);
t = performance.now();
const result = fileFactsOp(session, {});
const factsMs = Math.round(performance.now() - t);
const { ts } = tier1;
const rel = (file: string) => path.relative(tier1.root, file).split(path.sep).join("/");

const listed = new Set(result.files.map((f) => f.file));
for (const file of tier1.inputs.files) if (!listed.has(rel(file))) failures.push(`missing file: ${rel(file)}`);

const perRule: Record<string, { findings: number; files: Set<string> }> = {};
const places = new Set<string>();
for (const finding of result.findings) {
  const key = `${finding.rule}:${finding.file}:${finding.line}:${finding.column}`;
  if (places.has(key)) failures.push(`duplicate site: ${key}`);
  places.add(key);
  const rule = (perRule[finding.rule] ??= { findings: 0, files: new Set() });
  rule.findings += 1;
  rule.files.add(finding.file);
}

// Every callable with a body, nested ones too: its direct effects are the followed walk's own facts.
t = performance.now();
const key = (f: Fact) => `${f.family}|${f.kind}|${f.witness.file}:${f.witness.span.startLine}:${f.witness.span.startColumn}`;
const routedOf = owners(tier1);
let callables = 0;
for (const file of tier1.inputs.files) {
  const routed = routedOf(file);
  const program = routed?.program.getSourceFile(file) ? routed.program : tier1.program;
  const source = program.getSourceFile(file);
  if (!source) continue;
  const visit = (node: TypeScript.Node) => {
    if (ts.isFunctionLike(node) && (node as TypeScript.FunctionLikeDeclaration).body) {
      callables += 1;
      const followed = analyzeFunctionEffects(ts, program, tier1.root, describeCallable(ts, node, tier1.root)).facts.filter((f) => f.via.length === 0).map(key).sort();
      const direct = directEffects(ts, program, tier1.root, node).facts.map(key).sort();
      if (followed.join("\n") !== direct.join("\n")) failures.push(`effects differ: ${rel(file)}:${ts.getLineAndCharacterOfPosition(source, node.getStart(source)).line + 1} (followed ${followed.length}, direct ${direct.length})`);
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
}
const effectsMs = Math.round(performance.now() - t);

/** The `??` and `?.` operators of the guards whose expression starts at `line:column` of `file`. */
function operatorsAt(file: string, line: number, column: number): string[] {
  const source = tier1.program.getSourceFile(path.resolve(tier1.root, file));
  if (!source) return [];
  const start = source.getPositionOfLineAndCharacter(line - 1, column - 1);
  const found: string[] = [];
  const visit = (node: TypeScript.Node) => {
    if (node.getStart(source) === start) {
      const operator = ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken ? node.operatorToken : ts.isPropertyAccessExpression(node) ? node.questionDotToken : undefined;
      if (operator) {
        const place = guardPlace(ts, source, operator);
        found.push(`${place.line}:${place.column}`);
      }
    }
    if (node.pos <= start && start < node.end) ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

let tier2: Record<string, unknown> | undefined;
if (args.get("tier2")) {
  t = performance.now();
  const signals = fileSignalsOp(session, {});
  const legacy = signals.findings.filter((f) => f.rule === "impossible-defense");
  // Tier 2 places a guard at the start of its expression; fileFacts at its operator. Map one to the other through the source:
  // the guards whose expression starts there (`a?.b?.c` holds two), any of them found.
  const missing = legacy.filter((f) => !operatorsAt(f.file, f.line, f.column).some((place) => places.has(`impossible-defense:${f.file}:${place}`))).map((f) => `${f.file}:${f.line}:${f.column}`);
  for (const place of missing) failures.push(`tier-2 impossible defense with no finding: ${place}`);
  tier2 = { ms: Math.round(performance.now() - t), defenses: legacy.length, unplaced: signals.unplacedDefenses, missing: missing.length };
}

console.log(JSON.stringify({
  root,
  ms: { build: buildMs, fileFacts: factsMs, effectsCheck: effectsMs },
  files: result.files.length,
  jsxFiles: result.files.filter((f) => f.jsx).length,
  nullProof: result.nullProof,
  counts: result.counts,
  callablesCompared: callables,
  rules: Object.fromEntries(Object.entries(perRule).sort().map(([rule, { findings, files }]) => [rule, { findings, files: files.size }])),
  ...(tier2 ? { tier2 } : {}),
}, null, 1));
if (failures.length) {
  console.error(`\n${failures.length} failure(s):\n${failures.slice(0, 50).join("\n")}`);
  process.exit(1);
}
