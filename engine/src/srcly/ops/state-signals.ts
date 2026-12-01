import path from "node:path";
import type { AnalysisCancellationToken } from "../../analysis/cancellation";
import { stateSignalsResultSchema, type StateSignalsResult } from "../contracts/state-signals";
import { EngineError } from "../protocol";
import { checkGeneration, requireTypescript, type EngineSession } from "../session";
import { stateSignals, stateSignalsRead } from "../state-signals";
import { owners } from "./symbol-refs";

/**
 * Implicit state machines in the Program's own files (rules A, B and C,
 * `state-signals.ts`). Tier 1: it reads the Program and its checker, never
 * the legacy report. `params.files` narrows it to some
 * files (relative to the root).
 */
export function stateSignalsOp(session: EngineSession, params: { files?: unknown; expectedGeneration?: unknown }, cancellation?: AnalysisCancellationToken): StateSignalsResult {
  const tier1 = requireTypescript(session.tier1(), "stateSignals");
  checkGeneration(tier1, params.expectedGeneration);
  if (params.files !== undefined && !(Array.isArray(params.files) && params.files.every((f) => typeof f === "string"))) {
    throw new EngineError("invalid-request", "stateSignals params.files must be a list of paths");
  }
  const { ts, program } = tier1;
  const root = slash(path.resolve(tier1.root));
  const rel = (file: string) => path.posix.relative(root, slash(file));
  const wanted = params.files ? new Set((params.files as string[]).map((f) => path.posix.normalize(slash(f)))) : null;
  const sources = program
    .getSourceFiles()
    .filter((source) => slash(source.fileName).startsWith(`${root}/`) && !source.fileName.includes("/node_modules/") && !source.isDeclarationFile)
    .filter((source) => stateSignalsRead(rel(source.fileName)) && (!wanted || wanted.has(rel(source.fileName))))
    .sort((a, b) => (a.fileName < b.fileName ? -1 : a.fileName > b.fileName ? 1 : 0));

  cancellation?.throwIfCancelled();
  // A file whose own tsconfig resolves imports differently binds in that config's Program, as `symbolRefs` does.
  const primary = program.getTypeChecker();
  const routedOf = owners(tier1);
  const bound = sources.map((source) => {
    const routed = routedOf(source.fileName);
    return { source: routed?.program.getSourceFile(source.fileName) ?? source, checker: routed?.checker ?? primary };
  });
  const found = stateSignals(ts, bound, (file) => rel(file));
  const out: Pick<StateSignalsResult, "files" | "clusters" | "tokens" | "statuses"> = { files: sources.map((s) => rel(s.fileName)), ...found };
  out.clusters.sort((a, b) => b.score - a.score || (a.file < b.file ? -1 : 1));
  const findings = out.tokens.flatMap((t) => t.findings);
  return stateSignalsResultSchema.parse({
    outcome: "ok",
    generation: tier1.generation.id,
    programHash: tier1.generation.programHash,
    tsconfig: tier1.generation.tsconfig,
    typescript: tier1.generation.typescript,
    nullProof: tier1.generation.nullProof,
    reason: null,
    ...out,
    counts: {
      files: out.files.length,
      clusters: out.clusters.length,
      tokens: out.tokens.length,
      stuck: findings.filter((f) => f.stuck).length,
      stale: findings.filter((f) => !f.stuck).length,
      statuses: out.statuses.length,
    },
  });
}

const slash = (file: string) => file.split(path.sep).join("/");
