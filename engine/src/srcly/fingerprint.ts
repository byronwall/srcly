import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { loadTypescript, programRoots } from "../project/typescript";
import { resolveProjectConfigs } from "../project/tsconfig";
import type { AnalyzerArgs } from "../types";

/** Bump when a result's meaning changes, so old hashes never match new results. */
export const ENGINE_VERSION = "0.1.0";

/** The arguments a TypeScript Program's config resolution and root list read. */
export type ProjectArgs = Pick<AnalyzerArgs, "root" | "source" | "tsconfig" | "tsconfigExplicit" | "inferProject" | "typescriptFrom" | "includeTests" | "rootFiles">;

/**
 * What a Program was built from: its own source files, the tsconfigs that
 * governed it and the TypeScript that compiled it. Small enough to send from
 * the worker to the protocol thread, so `status` can rehash without waiting
 * on a running query. A TypeScript Program also carries `project`, the
 * arguments its build resolved configs and root files from, and
 * `declarations`, every other file it read except TypeScript's own library:
 * the `.d.ts` files of the project and its packages, and a linked package's
 * source outside the root. `links` holds each link an import went through to
 * such a file (`node_modules/dep`) and the folder it led to: the Program names
 * the file by its real path, which stays the same when the link moves (#1216).
 * `manifests` are the `package.json` files that say where a package's types
 * are, and `markers` the files an install rewrites: a package that was missing
 * leaves no other trace. `configs` are the tsconfigs and what they extend; the
 * hash reads their options through `project`.
 */
export type ProgramInputs = {
  files: string[];
  tsconfigs: string[];
  typescript: string;
  project?: ProjectArgs;
  declarations?: string[];
  links?: [link: string, target: string][];
  manifests?: string[];
  markers?: string[];
  configs?: string[];
};

/** Every path beside the Program's own source files that can change its answers: what a result kept past this process has to check. */
export function otherInputs(inputs: ProgramInputs): string[] {
  const { declarations = [], links = [], manifests = [], markers = [], configs = [] } = inputs;
  return [...declarations, ...links.map(([link]) => link), ...manifests, ...markers, ...configs];
}

/** The build's arguments as they were before it resolved its configs: the build writes the resolved ones back onto `args`. */
export function projectArgs(args: AnalyzerArgs): ProjectArgs {
  const { root, source, tsconfig, tsconfigExplicit, inferProject, typescriptFrom, includeTests, rootFiles } = args;
  return { root, source, tsconfig, tsconfigExplicit, inferProject, typescriptFrom, includeTests, rootFiles };
}

/**
 * A stable hash over the sorted `(fileName, size, mtimeMs)` of every source
 * file, the text of every governing tsconfig, the TypeScript version and the
 * engine version. One `stat` per file.
 *
 * For a TypeScript Program it also hashes what a fresh build would start from,
 * by running the build's own steps again (#1028): the configs
 * `resolveProjectConfigs` picks, with their options after `extends`, and the
 * root files `programRoots` takes from them. A file added in a new folder, the
 * first `.tsx`, an edit to an extended config or a config discovery now finds
 * changes the hash; a file the configs exclude, such as a test, does not. The
 * `.d.ts` files the Program read, a package's included, count by their stat too,
 * its `package.json` and the install markers too, and each link by the folder it leads to. `built` takes the folder the build
 * went to, so a link that moved during the build leaves a hash that is stale.
 *
 * A Python root has no such step here, so each folder of its build is listed
 * with the build's own extensions instead (#796).
 */
export function hashProgramInputs(inputs: ProgramInputs, built = false): string {
  const hash = createHash("sha256");
  hash.update(`engine:${ENGINE_VERSION}\0typescript:${inputs.typescript}\0`);
  for (const file of [...inputs.files, ...(inputs.declarations ?? []), ...(inputs.manifests ?? []), ...(inputs.markers ?? [])].sort()) {
    hash.update(`${file}\0${statKey(file)}\0`);
  }
  for (const [link, target] of inputs.links ?? []) {
    hash.update(`${link}\0${built ? target : realPath(link)}\0`);
  }
  for (const config of [...inputs.tsconfigs].sort()) {
    let text = "missing";
    try {
      text = fs.readFileSync(config, "utf8");
    } catch {
      // A deleted tsconfig changes the hash through the marker.
    }
    hash.update(`${config}\0${text}\0`);
  }
  if (inputs.project) {
    hash.update(`project\0${projectKey(inputs.project)}\0`);
  } else {
    const extensions = new Set(inputs.files.map(extension));
    for (const folder of [...new Set(inputs.files.map((file) => path.dirname(file)))].sort()) {
      hash.update(`${folder}\0${listed(folder, extensions)}\0`);
    }
  }
  return hash.digest("hex").slice(0, 16);
}

/** The configs, their resolved options and the root files a fresh build of `project` would use. */
function projectKey(project: ProjectArgs): string {
  const args = { ...project } as AnalyzerArgs;
  try {
    const { ts } = loadTypescript(args);
    const resolution = resolveProjectConfigs(ts, args);
    const configs = resolution.configs.map((config) => [config.file, JSON.stringify(config.options, (key, value) => (key === "configFile" ? undefined : value))]);
    return JSON.stringify({ primary: resolution.primary.file, configs, roots: [...programRoots(resolution, args)].sort() });
  } catch (error) {
    // The build would fail the same way: a config that no longer resolves is a change too.
    return `unresolved:${error instanceof Error ? error.message : String(error)}`;
  }
}

/** `.ts`, `.tsx`, `.py`; `.d.ts` stays apart from `.ts`. */
function extension(file: string): string {
  return file.endsWith(".d.ts") ? ".d.ts" : path.extname(file);
}

function listed(folder: string, extensions: Set<string>): string {
  try {
    return fs
      .readdirSync(folder)
      .filter((name) => extensions.has(extension(name)))
      .sort()
      .join("/");
  } catch {
    return "missing";
  }
}

/** The links that `found` (a path a module was found at → its real path) went through: the last link of each, and where it led. */
export function linksOf(found: Map<string, string>): [link: string, target: string][] {
  const links = new Map<string, string>();
  for (const [file, real] of found) {
    let link = path.normalize(file);
    let target = path.normalize(real);
    while (!isLink(link) && path.basename(link) === path.basename(target) && path.dirname(link) !== link) {
      link = path.dirname(link);
      target = path.dirname(target);
    }
    // A link that moved during the build led to two folders: no later target makes that build current.
    const before = links.get(link);
    links.set(link, before === undefined || before === target ? target : "moved");
  }
  return [...links].sort(([a], [b]) => (a < b ? -1 : 1));
}

function isLink(file: string): boolean {
  try {
    return fs.lstatSync(file).isSymbolicLink();
  } catch {
    return false;
  }
}

function realPath(file: string): string {
  try {
    return fs.realpathSync.native(file);
  } catch {
    return "missing";
  }
}

function statKey(file: string): string {
  try {
    const stat = fs.statSync(file);
    return `${stat.size}:${stat.mtimeMs}`;
  } catch {
    return "missing";
  }
}
