import type * as TypeScript from "typescript";
import type { AnalyzerArgs } from "../types";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { shouldAnalyzeFile, walkFiles } from "./files";
import { resolveProjectConfigs } from "./tsconfig";
import type { TsconfigInfo } from "./tsconfig";
import type { AnalyzerProgressReporter } from "../analysis/progress";
import { IS_BUNDLE } from "../srcly/bundle";

const require = createRequire(import.meta.url);

// This package's own directory (the bundle's folder in a wheel). Used as a
// last-resort location for resolving the bundled `typescript` dependency.
const packageDir = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  IS_BUNDLE ? "." : "../..",
);

export function loadTypescript(args: AnalyzerArgs) {
  const bases: string[] = [
    args.typescriptFrom,
    args.tsconfig ? path.dirname(args.tsconfig) : null,
    args.source,
    path.join(args.root, "app"),
    args.root,
    process.cwd(),
    // Fall back to the analyzer's own dependency when the target project does
    // not ship its own TypeScript install.
    packageDir,
  ].filter((base): base is string => Boolean(base));

  const attempted: string[] = [];
  for (const base of unique(bases)) {
    try {
      const resolved = require.resolve("typescript", { paths: [base] });
      return { ts: require(resolved), modulePath: resolved };
    } catch {
      attempted.push(base);
    }
  }

  throw new Error(
    `Unable to resolve "typescript".\n` +
      `Tried:\n${attempted.map((base) => `  - ${base}`).join("\n")}\n` +
      `Install TypeScript in the target project ` +
      `(npm install -D typescript / pnpm add -D typescript / bun add -d typescript), ` +
      `or pass --typescript-from <path-to-a-dir-with-typescript-installed>.`,
  );
}

export function collectSourceFiles(ts: typeof TypeScript, args: AnalyzerArgs) {
  const configs = args.tsconfigs?.length
    ? args.tsconfigs
    : args.tsconfig
      ? [args.tsconfig]
      : [];
  const set = new Set();
  for (const file of configs) {
    if (!fs.existsSync(file)) continue;
    const configFile = ts.readConfigFile(file, ts.sys.readFile);
    if (configFile.error) {
      const message = ts.flattenDiagnosticMessageText(
        configFile.error.messageText,
        "\n",
      );
      throw new Error(`Failed to read ${file}: ${message}`);
    }
    const parsed = ts.parseJsonConfigFileContent(
      configFile.config,
      ts.sys,
      path.dirname(file),
      undefined,
      file,
    );
    for (const sourceFile of parsed.fileNames) {
      if (shouldAnalyzeFile(sourceFile, args)) set.add(sourceFile);
    }
  }
  if (set.size > 0) return [...set];
  return walkFiles(args.source).filter((file: string) => shouldAnalyzeFile(file, args));
}

// Load TypeScript, resolve the governing tsconfig(s) (throwing loudly if none
// is valid), reflect the resolution onto `args` for downstream meta, and build
// the program once. Shared by analyzeProject and createAnalyzer.
export function buildProgram(args: AnalyzerArgs, reportProgress?: AnalyzerProgressReporter) {
  const { ts, modulePath, program, resolution } = buildPrimaryProgram(args, reportProgress);
  return { ts, modulePath, program, routing: buildProgramRouting(ts, resolution, args) };
}

// The primary program alone. The per-alias routing programs are a second copy
// of the project, as big as the first; only the full report reads them, so a
// caller that may never build that report builds them later with
// `buildProgramRouting(ts, resolution, args)`.
export function buildPrimaryProgram(args: AnalyzerArgs, reportProgress?: AnalyzerProgressReporter) {
  reportProgress?.({ step: "program", message: "Resolving TypeScript configuration" });
  const { ts, modulePath } = loadTypescript(args);
  const resolution = resolveProjectConfigs(ts, args);
  args.tsconfig = resolution.primary.file;
  args.tsconfigs = resolution.configs.map((config) => config.file).filter(Boolean);
  args.tsconfigWarnings = resolution.warnings;
  for (const warning of resolution.warnings) {
    console.warn(`tsx-dataflow: ${warning}`);
  }
  const files = programRoots(resolution, args);
  reportProgress?.({ step: "program", message: `Building TypeScript program for ${files.size} files`, completed: 0, total: files.size });
  const program = ts.createProgram([...files], resolution.primary.options);
  reportProgress?.({ step: "program", message: `TypeScript program ready (${files.size} files)`, completed: files.size, total: files.size });
  return { ts, modulePath, program, resolution };
}

/** The Program's root files: the given roots of a scoped Program, else each analyzed file the configs name. */
export function programRoots(resolution: ProgramResolution, args: AnalyzerArgs): Set<string> {
  const files = new Set<string>();
  if (args.rootFiles?.length) {
    // A scoped Program: the given roots and, through TypeScript's own resolution, what they import.
    for (const file of args.rootFiles) files.add(file);
  } else {
    for (const config of resolution.configs) {
      for (const sourceFile of config.fileNames) {
        if (shouldAnalyzeFile(sourceFile, args)) files.add(sourceFile);
      }
    }
  }
  return files;
}

/** Whether the Program's types hold `null` and `undefined`, so one can prove a value is never null. */
export function strictNulls(program: TypeScript.Program): boolean {
  const options = program.getCompilerOptions();
  return options.strictNullChecks ?? options.strict ?? false;
}

export type ProgramResolution = ReturnType<typeof resolveProjectConfigs>;

// Configs that declare module path aliases (`paths`, e.g. `~/*`, `@app/*`)
// resolve their imports differently from the primary program's options. When a
// monorepo run spans several such configs whose aliases point at *different*
// roots, a single program cannot honor all of them, so an import like
// `import { helper } from "~/state"` fails to resolve and every call through it
// dead-ends as an unknown edge. Build a dedicated program per aliased config and
// route each analyzed file to the most-specific such config that governs it, so
// those imports resolve to their real declarations. Files no aliased config owns
// stay on the primary program. Returns null when no config declares aliases (the
// common single-project case), preserving the original single-program path.
export function buildProgramRouting(ts: typeof TypeScript, resolution: ProgramResolution, args: AnalyzerArgs) {
  const aliased = resolution.configs.filter(
    (config: TsconfigInfo) =>
      config.options?.paths &&
      Object.keys(config.options.paths).length > 0 &&
      config.fileNames.some((file: string) => shouldAnalyzeFile(file, args)),
  );
  if (aliased.length === 0) return null;

  // Assign each analyzed file to the aliased config whose directory is its
  // nearest ancestor (longest matching prefix) — that is the project whose
  // `paths` actually govern the file's imports.
  const ownerConfig = new Map();
  for (const config of aliased) {
    const dir = path.dirname(config.file);
    for (const file of config.fileNames) {
      if (!shouldAnalyzeFile(file, args)) continue;
      const existing = ownerConfig.get(file);
      if (!existing || dir.length > path.dirname(existing.file).length) {
        ownerConfig.set(file, config);
      }
    }
  }

  const programByConfig = new Map();
  for (const config of aliased) {
    programByConfig.set(
      config.file,
      ts.createProgram(config.fileNames, config.options),
    );
  }
  const checkerByConfig = new Map();
  const checkerFor = (config: TsconfigInfo) => {
    if (!checkerByConfig.has(config.file)) {
      checkerByConfig.set(
        config.file,
        programByConfig.get(config.file).getTypeChecker(),
      );
    }
    return checkerByConfig.get(config.file);
  };

  const byFile = new Map();
  for (const [file, config] of ownerConfig) {
    byFile.set(file, {
      configFile: config.file,
      program: programByConfig.get(config.file),
      checker: checkerFor(config),
    });
  }
  return { byFile, programs: [...programByConfig.values()] };
}

function unique<T>(values: T[]): T[] {
  return [...new Set(values)];
}
