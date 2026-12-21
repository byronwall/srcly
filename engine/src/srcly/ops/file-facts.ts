import path from "node:path";
import type * as TypeScript from "typescript";
import type { AnalysisCancellationToken } from "../../analysis/cancellation";
import { analyzeContextRelay, type ContextRelayFinding } from "../../analysis/context-relay";
import { directEffects } from "../../analysis/effects/function-effects";
import type { AnalyzerProgressReporter } from "../../analysis/progress";
import { detectRepeatedForks, type RepeatedForkFinding } from "../../analysis/repeated-forks";
import { defenseRecord, getNullishStatus } from "../../analysis/source-defenses";
import { hasJsx } from "../../analysis/source-sinks";
import type { DefenseRecord } from "../../types";
import { fileFactsResultSchema, type FactFinding, type FileFactsResult } from "../contracts/file-facts";
import { checkGeneration, requireTypescript, type EngineSession } from "../session";
import { owners } from "./symbol-refs";

/** Effects facts that are I/O: what leaves the program or comes in from outside it. `external-call` (an unmodelled package) is not. */
const IO_KINDS = new Set(["network-request", "filesystem-read", "filesystem-write", "stdout", "stderr", "exit-status", "external-read", "external-effect"]);

/**
 * Tier 1: the route-free data-flow rules, for every first-party program file
 * (`tier1.inputs.files`, the list `fileSignals` reads). It reads the Program
 * and its checker only; it never builds the legacy report. Each site belongs
 * to one unit (its outermost function, or the module), so it is counted once.
 */
export function fileFactsOp(session: EngineSession, params: { expectedGeneration?: unknown }, cancellation?: AnalysisCancellationToken, progress?: AnalyzerProgressReporter): FileFactsResult {
  const tier1 = requireTypescript(session.tier1(), "fileFacts");
  checkGeneration(tier1, params.expectedGeneration);
  const { ts, root } = tier1;
  const rel = (file: string) => path.relative(root, file).split(path.sep).join("/");
  const routedOf = owners(tier1);
  // A file whose own tsconfig resolves imports differently binds in that config's Program, as `stateSignals` does.
  const bound = [...tier1.inputs.files].sort().flatMap((file) => {
    const routed = routedOf(file);
    const owned = routed?.program.getSourceFile(file);
    if (routed && owned) return [{ file, source: owned, program: routed.program }];
    const source = tier1.program.getSourceFile(file);
    return source ? [{ file, source, program: tier1.program }] : [];
  });

  const findings: FactFinding[] = [];
  const files: FileFactsResult["files"] = [];
  const unproven: Record<string, number> = {};
  let guards = 0;
  let stops = 0;
  for (const [index, { file, source, program }] of bound.entries()) {
    cancellation?.throwIfCancelled();
    progress?.({ step: "trace", message: "Reading file facts", completed: index, total: bound.length, file });
    const checker = program.getTypeChecker();
    const jsx = hasJsx(ts, source);

    const visit = (node: TypeScript.Node) => {
      let record: DefenseRecord | null = null;
      let guarded: TypeScript.Expression | null = null;
      let operator: TypeScript.Node | null = null;
      // The two shapes tier 2 records: `x ?? y` and `x?.name`.
      if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken) {
        record = defenseRecord(ts, checker, (guarded = node.left), node, "fallback");
        operator = node.operatorToken;
      } else if (ts.isPropertyAccessExpression(node) && node.questionDotToken) {
        record = defenseRecord(ts, checker, (guarded = node.expression), node, "optional-read");
        operator = node.questionDotToken;
      }
      if (record && guarded && operator) {
        guards += 1;
        // With strictNullChecks off no type holds null, so every guard would read impossible: no finding, no count.
        if (tier1.generation.nullProof) {
          // Placed at its operator: `a?.b?.c` holds two guards that start at the same place.
          if (record.verdict === "impossible") findings.push({ rule: "impossible-defense", file: rel(file), ...guardPlace(ts, source, operator), endLine: lineOf(ts, source, node.getEnd()), message: defenseMessage(record) });
          else if (record.origin && getNullishStatus(ts, checker, guarded) === "impossible") unproven[record.origin] = (unproven[record.origin] ?? 0) + 1;
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(source);

    if (jsx) for (const fork of detectRepeatedForks(ts, checker, source, root)) findings.push(forkFinding(fork));

    // The module's top level, then each function-like with no function-like above it; nested ones are in their unit.
    const units: (TypeScript.SignatureDeclaration | TypeScript.SourceFile)[] = [source];
    const collect = (node: TypeScript.Node) => {
      if (ts.isFunctionLike(node)) {
        if ((node as TypeScript.FunctionLikeDeclaration).body) units.push(node);
        return;
      }
      ts.forEachChild(node, collect);
    };
    ts.forEachChild(source, collect);
    for (const unit of units) {
      const effects = directEffects(ts, program, root, unit, cancellation);
      stops += effects.frontiers.length;
      for (const handling of effects.resultHandling) {
        if (handling.handling !== "discarded") continue;
        findings.push({ rule: "dropped-promise", ...spanOf(handling.witness), message: `\`${handling.callee}()\` returns a promise that nothing awaits or catches: a rejection is lost. Await it, return it, or add a catch.` });
      }
      for (const fact of effects.facts) {
        // A top-level write to module state is its initialization, not an outside write.
        if (fact.family === "write" && (fact.kind === "parameter-write" || fact.kind === "module-write") && unit !== source) findings.push({ rule: "outside-write", ...spanOf(fact.witness), message: fact.detail });
        if (IO_KINDS.has(fact.kind)) findings.push({ rule: "io-site", ...spanOf(fact.witness), message: `\`${fact.label}\`: ${fact.detail}` });
      }
    }
    files.push({ file: rel(file), jsx, units: units.length });
  }

  cancellation?.throwIfCancelled();
  findings.push(...analyzeContextRelay(ts, bound.map((b) => b.source), root).map(relayFinding));
  findings.sort((a, b) => (a.file < b.file ? -1 : a.file > b.file ? 1 : a.line - b.line || a.column - b.column || (a.rule < b.rule ? -1 : a.rule > b.rule ? 1 : 0)));
  return fileFactsResultSchema.parse({
    outcome: "ok",
    generation: tier1.generation.id,
    programHash: tier1.generation.programHash,
    tsconfig: tier1.generation.tsconfig,
    typescript: tier1.generation.typescript,
    nullProof: tier1.generation.nullProof,
    reason: null,
    files,
    findings,
    counts: { files: files.length, guards, unproven, units: files.reduce((sum, f) => sum + f.units, 0), stops },
  });
}

function spanOf(witness: { file: string; span: { startLine: number; startColumn: number; endLine: number } }) {
  return { file: witness.file, line: witness.span.startLine, column: witness.span.startColumn, endLine: witness.span.endLine };
}

/** Where a guard's `??` or `?.` operator stands. Exported for the probe, which places tier 2's guards the same way. */
export function guardPlace(ts: typeof TypeScript, source: TypeScript.SourceFile, operator: TypeScript.Node) {
  const { line, character } = ts.getLineAndCharacterOfPosition(source, operator.getStart(source));
  return { line: line + 1, column: character + 1 };
}

function lineOf(ts: typeof TypeScript, source: TypeScript.SourceFile, position: number) {
  return ts.getLineAndCharacterOfPosition(source, position).line + 1;
}

export function defenseMessage(defense: Pick<DefenseRecord, "expression" | "type">) {
  const type = defense.type ? ` \`${defense.type}\`` : "";
  return `\`${oneLine(defense.expression)}\` guards a value whose type${type} is never null or undefined, so the fallback never runs. Remove it after checking the contract.`;
}

/** One finding per component that tests the same discriminant at several sibling branch sites. */
export function forkFinding(fork: RepeatedForkFinding) {
  const lines = fork.sites.map((site) => site.line);
  const component = fork.component ? `\`${fork.component}\`` : "This render scope";
  const branches = fork.branchValues.length ? ` (${fork.branchValues.map((value) => `\`${value}\``).join(", ")})` : "";
  return {
    rule: "repeated-fork" as const,
    file: fork.file,
    line: fork.line,
    column: fork.column,
    endLine: Math.max(fork.line, ...lines),
    message: `${component} tests \`${oneLine(fork.discriminant)}\` at ${fork.siteCount} sibling branch sites (lines ${lines.join(", ")}). Split it into one sub-component per branch${branches}.`,
  };
}

/**
 * One finding per JSX site where a parent that reads context hands a bundle of
 * props to a child in the same feature: `context-relay` when the props carry
 * shared, context-like names, `broad-prop-bundle` when there are only many.
 */
export function relayFinding(relay: ContextRelayFinding) {
  const hooks = relay.contextHooks.map((hook) => `\`${hook}\``).join(", ");
  const shared = relay.sharedProps.length > 0;
  const named = (shared ? relay.sharedProps : relay.props).map((prop) => `\`${prop}\``).join(", ");
  return {
    rule: shared ? ("context-relay" as const) : ("broad-prop-bundle" as const),
    file: relay.parentFile,
    line: relay.line,
    column: relay.column,
    endLine: relay.line,
    message: shared
      ? `Relays ${named} to \`${relay.childComponent}\` (${relay.childFile}) while this file reads ${hooks}. Let the child read them from context.`
      : `Passes ${relay.props.length} props (${named}) to \`${relay.childComponent}\` (${relay.childFile}) while this file reads ${hooks}. Pass one model or read shared values from context.`,
  };
}

export function oneLine(text: string) {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > 120 ? `${flat.slice(0, 117)}…` : flat;
}
