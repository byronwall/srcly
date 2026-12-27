import path from "node:path";
import type * as TypeScript from "typescript";
import { parseArgs } from "../cli/args";
import { createAnalyzer } from "../core";
import type { ProgramResolution } from "../project/typescript";
import { createCompleteProgramEvidenceProvider, createLazyProgramEvidenceProvider, type EvidenceRelationProvider } from "../analysis/evidence-relation-provider";
import type { AnalysisCancellationToken } from "../analysis/cancellation";
import { ProgramEvidenceCollector } from "../analysis/program-evidence-collector";
import { ProgramFactIndex } from "../analysis/program-fact-index";
import { buildRouteSurfaceRecord, type RouteSurfaceRecord } from "../analysis/route-data-totality";
import type { AnalyzerProgressReporter } from "../analysis/progress";
import type { RouteRecord } from "../analysis/route-data";
import { discoverRoute } from "../analysis/route-discovery";
import { createRouteDataTotalitySession, type RouteDataTotalitySession } from "../analysis/route-data-session";
import { discoverSolidRouteCandidates } from "../analysis/scope-adapters/solid-route";
import { loadTypescript, strictNulls } from "../project/typescript";
import { resolveProjectConfigs } from "../project/tsconfig";
import type { AnalysisReport, AnalyzerArgs } from "../types";
import { hashProgramInputs, linksOf, projectArgs, type ProgramInputs } from "./fingerprint";
import type { LanguageHost } from "./host";
import { createPythonTier1, type PythonTier1 } from "./python/session";
import { alignDefaultExportEvidence } from "./route-identity";
import { EngineError } from "./protocol";
import { createTypescriptHost } from "./typescript-host";

export type EngineConfig = {
  root: string;
  /** Source folder, relative to root or absolute. */
  source: string;
  /** Explicit tsconfig, relative to root or absolute; null discovers one. */
  tsconfig: string | null;
  /** A directory the chosen `typescript` resolves from (decision D4). */
  typescriptFrom: string;
  /** Which program to build; a Python root needs an interpreter with mypy. */
  language?: "typescript" | "python";
  /** The interpreter that runs the Python helper (`python3` when unset). */
  python?: string | null;
  /** The files a package manager rewrites in `node_modules` on each install (the server's `INSTALL_MARKERS`). */
  installMarkers?: string[];
  /** Build the Program from these files and their imports only (T12); absent means every file the tsconfigs name. */
  rootFiles?: string[];
};

export function engineArgs(config: EngineConfig): AnalyzerArgs {
  const args = parseArgs([
    "--root", config.root,
    "--source", config.source,
    ...(config.tsconfig ? ["--tsconfig", config.tsconfig] : []),
    "--typescript-from", config.typescriptFrom,
    "--format", "json",
  ]);
  if (config.rootFiles?.length) args.rootFiles = config.rootFiles;
  args.inferProject = true;
  return args;
}

/**
 * The program a tier-1 result was computed from. For Python, `tsconfig` names
 * the project file (`pyproject.toml`) and `typescript` the checker (`mypy 2.4.0 · Python 3.13.2`).
 */
export type Generation = { id: number; programHash: string; tsconfig: string; typescript: string; nullProof: boolean };

/** What every tier-1 build has, whatever the language: the ops that work on both read only this. */
export type BaseTier1 = {
  root: string;
  inputs: ProgramInputs;
  generation: Generation;
  /** The evidence provider behind the fact index; built on first use by a query that needs facts. */
  provider: (complete?: boolean, cancellation?: AnalysisCancellationToken) => EvidenceRelationProvider;
  /** Files, selections, text, types, scopes and call sites in the language's own terms. */
  host: LanguageHost;
};

export type TsTier1 = BaseTier1 & {
  language: "typescript";
  ts: typeof TypeScript;
  program: TypeScript.Program;
  args: AnalyzerArgs;
  routes: RouteRecord[];
  /**
   * Route totality, one record per (route, selected source), cached. Findings
   * attachments are empty here: findings are tier-2 data.
   */
  totality: () => RouteDataTotalitySession;
  /**
   * One route's render backbone from the route file's own facts and the
   * Program, before the program-wide provider exists (T9). Cached per route.
   */
  surface: (routeKey: string, cancellation?: AnalysisCancellationToken) => RouteSurfaceRecord | null;
  /** Tier 2: the full legacy report. Slow; only batch signals call it. */
  fullReport: () => AnalysisReport;
  /** The tsconfigs found and the primary one, whose options the Program uses. */
  resolution: ProgramResolution;
};

export type Tier1 = TsTier1 | PythonTier1;

/** The TypeScript build, for the ops that only TypeScript has (the route graph, the legacy report). */
export function requireTypescript(tier1: Tier1, what: string): TsTier1 {
  if (tier1.language === "typescript") return tier1;
  throw new EngineError("not-found", `${what} is TypeScript-only; this root is analyzed as Python`, { language: tier1.language });
}

/**
 * The caller catalog takes 24 s on srcly's own root, inside a query whose
 * deadline is 30 s of silence (server `engine.py`). The collector checks its
 * token before every file and AST unit, so the token reports progress, at most
 * once a second, and each report restarts the server's deadline (L01).
 */
function heartbeat(cancellation: AnalysisCancellationToken | undefined, progress: AnalyzerProgressReporter | undefined, files: number): AnalysisCancellationToken | undefined {
  if (!progress) return cancellation;
  let checks = 0;
  let last = -Infinity;
  return {
    throwIfCancelled() {
      cancellation?.throwIfCancelled();
      if ((checks++ & 1023) !== 0 || performance.now() - last < 1000) return;
      last = performance.now();
      progress({ step: "trace", message: `Indexing callers in ${files} files` });
    },
  };
}

/**
 * Two tiers over one Program (plan section 3.3). Tier 1 builds the Program
 * and route discovery, and answers interactive queries. It never calls
 * `analyzer.report()`: that full legacy report is tier 2 and is built only by
 * `fullReport()`, along with its identity index and per-alias routing
 * Programs (a second copy of the project), so tier 1 never holds them.
 */
export function createEngineSession(config: EngineConfig, progress?: AnalyzerProgressReporter) {
  let tier1: Tier1 | null = null;
  let generationId = 0;
  /** The generation `release` dropped: a rebuild from the same inputs keeps its id, since its results are the same. */
  let releasedGeneration: Generation | null = null;

  const build = (): Tier1 => {
    const built = config.language === "python" ? createPythonTier1(config, generationId + 1, progress) : buildTypescript(generationId + 1);
    if (releasedGeneration && releasedGeneration.programHash === built.generation.programHash) built.generation.id = releasedGeneration.id;
    else generationId += 1;
    releasedGeneration = null;
    return built;
  };

  const buildTypescript = (nextGeneration: number): TsTier1 => {
    const args = engineArgs(config);
    const project = projectArgs(args);
    refuseUnanalyzable(args);
    const analyzer = createAnalyzer(args, progress);
    // `loadTypescript` returns the resolved module untyped; name its shape here.
    const ts: typeof TypeScript = analyzer.ts;
    const program: TypeScript.Program = analyzer.program;
    const root = path.resolve(args.root);
    const sourceFiles = program.getSourceFiles().filter((file) => !file.isDeclarationFile && isWithin(file.fileName, root));
    if (sourceFiles.length === 0) {
      throw new EngineError("no-ts-files", `No TypeScript or JavaScript source files under ${root}`, { tsconfigs: args.tsconfigs ?? [] });
    }
    progress?.({ step: "summarize", message: `Discovering routes in ${sourceFiles.length} files`, completed: 0, total: sourceFiles.length });
    const checker = program.getTypeChecker();
    const routes = sourceFiles
      .map((file) => {
        const route = discoverRoute(ts, checker, root, file);
        return route ? alignDefaultExportEvidence(ts, checker, file, route) : null;
      })
      .filter((route): route is RouteRecord => route !== null);
    const tsconfigs = args.tsconfigs ?? (args.tsconfig ? [args.tsconfig] : []);
    const inputs: ProgramInputs = {
      files: sourceFiles.map((file) => path.normalize(file.fileName)),
      tsconfigs,
      typescript: ts.version,
      project,
      // Its dependencies' too: a rebuilt or linked package changes types here with no edit in the project (#1146).
      declarations: program
        .getSourceFiles()
        .filter((file) => (file.isDeclarationFile || !isWithin(file.fileName, root)) && !program.isSourceFileDefaultLibrary(file))
        .map((file) => path.normalize(file.fileName)),
      links: linksOf(analyzer.links),
      manifests: analyzer.manifests,
      markers: markersOf(config.installMarkers ?? [], [root, ...tsconfigs.map((file) => path.dirname(file))]),
      configs: analyzer.resolution.reads,
    };
    const generation: Generation = {
      id: nextGeneration,
      programHash: hashProgramInputs(inputs, true),
      tsconfig: args.tsconfig ?? "",
      typescript: ts.version,
      nullProof: strictNulls(program),
    };
    let provider: ReturnType<typeof createLazyProgramEvidenceProvider> | null = null;
    let complete = false;
    let totality: RouteDataTotalitySession | null = null;
    let report: AnalysisReport | null = null;
    const surfaces = new Map<string, RouteSurfaceRecord | null>();
    const providerFor = (all = false, cancellation?: AnalysisCancellationToken) => {
      if (provider?.isPoisoned) { provider = null; complete = false; totality = null; }
      if (all && !complete) {
        provider = createCompleteProgramEvidenceProvider(ts, program, root, heartbeat(cancellation, progress, sourceFiles.length));
        complete = true;
        totality = null;
      }
      return provider ??= createLazyProgramEvidenceProvider(ts, program, root);
    };
    const surfaceFor = (routeKey: string, cancellation?: AnalysisCancellationToken): RouteSurfaceRecord | null => {
      const known = surfaces.get(routeKey);
      if (known !== undefined) return known;
      const route = routes.find((item) => item.key === routeKey);
      const file = route ? program.getSourceFile(path.resolve(root, route.file)) : undefined;
      if (!route || !file) return null;
      // Facts for the route file alone: enough to find the route's candidate and entry element.
      const collector = new ProgramEvidenceCollector(ts, program, root, { sourceFiles: [file], cancellation });
      const collected = collector.collectFactsOnly();
      const facts = new ProgramFactIndex(collected.facts, collected.sourceFiles, (fact) => collector.hydrateFact(fact));
      const candidates = discoverSolidRouteCandidates(root, { elements: facts.elements, relations: [] });
      const record = buildRouteSurfaceRecord(ts, program, root, route, { facts }, candidates, cancellation);
      collector.releaseTransientState();
      surfaces.set(routeKey, record);
      return record;
    };
    const built: TsTier1 = {
      language: "typescript",
      root,
      host: null as unknown as LanguageHost,
      ts,
      program,
      args,
      routes,
      inputs,
      generation,
      provider: providerFor,
      surface: surfaceFor,
      totality: () => {
        if (!totality || provider?.isPoisoned) {
          const facts = providerFor();
          const candidates = discoverSolidRouteCandidates(root, { elements: facts.facts.elements, relations: [] });
          totality = createRouteDataTotalitySession(ts, program, root, routes, facts, candidates, []);
        }
        return totality;
      },
      fullReport: () => (report ??= analyzer.report()),
      resolution: analyzer.resolution,
    };
    built.host = createTypescriptHost(built);
    return built;
  };

  return {
    config,
    built: () => tier1 !== null,
    tier1: () => (tier1 ??= build()),
    /** Rehash the built Program's inputs now; null before tier 1 exists. */
    currentHash: () => (tier1 ? hashProgramInputs(tier1.inputs) : null),
    /** Drop both tiers. The next query rebuilds and bumps the generation. */
    refresh: () => {
      tier1 = null;
      releasedGeneration = null;
    },
    /**
     * Drop both tiers and every cache they hold (the Program, its checker,
     * the evidence provider) to give their memory back. The next query
     * rebuilds; when the sources still hash the same, it keeps this
     * generation, so open graphs stay current.
     */
    release: () => {
      if (tier1) releasedGeneration = tier1.generation;
      tier1 = null;
    },
  };
}

export type EngineSession = ReturnType<typeof createEngineSession>;

/** Refuse a query on a tier-1 session whose generation the caller did not see. */
export function checkGeneration(tier1: BaseTier1, expected: unknown) {
  if (expected === undefined || expected === null) return;
  if (expected !== tier1.generation.id) {
    throw new EngineError("stale-generation", `Generation ${String(expected)} is stale; the session is at ${tier1.generation.id}`, {
      generation: tier1.generation.id,
      programHash: tier1.generation.programHash,
    });
  }
}

/** No project to read (a broken config, or nothing to analyze): name the refusal before building anything. */
function refuseUnanalyzable(args: AnalyzerArgs) {
  let ts: typeof TypeScript;
  try {
    ts = loadTypescript(args).ts;
  } catch (error) {
    throw new EngineError("typescript-not-found", error instanceof Error ? error.message : String(error));
  }
  try {
    resolveProjectConfigs(ts, { ...args });
  } catch (error) {
    throw new EngineError("no-tsconfig", error instanceof Error ? error.message : String(error));
  }
}

/** Each install marker in every `node_modules` that Node searches from `folders`, missing ones too: an install creates it. */
function markersOf(names: string[], folders: string[]): string[] {
  const searched = new Set<string>();
  for (let folder of folders) {
    while (!searched.has(folder)) {
      searched.add(folder);
      folder = path.dirname(folder);
    }
  }
  return [...searched].flatMap((folder) => names.map((name) => path.join(folder, "node_modules", name)));
}

function isWithin(file: string, root: string) {
  const relative = path.relative(root, path.resolve(file));
  return relative !== "" && !relative.startsWith("..") && !path.isAbsolute(relative) && !relative.split(path.sep).includes("node_modules");
}
