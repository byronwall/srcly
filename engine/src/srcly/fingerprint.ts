import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

/** Bump when a result's meaning changes, so old hashes never match new results. */
export const ENGINE_VERSION = "0.1.0";

/**
 * What a Program was built from: its own source files, the tsconfigs that
 * governed it and the TypeScript that compiled it. Small enough to send from
 * the worker to the protocol thread, so `status` can rehash without waiting
 * on a running query.
 */
export type ProgramInputs = {
  files: string[];
  tsconfigs: string[];
  typescript: string;
};

/**
 * A stable hash over the sorted `(fileName, size, mtimeMs)` of every source
 * file, the text of every governing tsconfig, the TypeScript version and the
 * engine version. One `stat` per file: cheap enough to run on every `status`.
 *
 * It also hashes what each folder of the build lists with the build's own
 * extensions, so a file added since the build that nothing imports (#796)
 * changes the hash too: the result cache misses and a live session reads stale.
 * One `readdir` per folder. Other entries (`.DS_Store`, an editor's swap file,
 * an image) never change it.
 */
export function hashProgramInputs(inputs: ProgramInputs): string {
  const hash = createHash("sha256");
  hash.update(`engine:${ENGINE_VERSION}\0typescript:${inputs.typescript}\0`);
  for (const file of [...inputs.files].sort()) {
    hash.update(`${file}\0${statKey(file)}\0`);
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
  const extensions = new Set(inputs.files.map(extension));
  for (const folder of [...new Set(inputs.files.map((file) => path.dirname(file)))].sort()) {
    hash.update(`${folder}\0${listed(folder, extensions)}\0`);
  }
  return hash.digest("hex").slice(0, 16);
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

function statKey(file: string): string {
  try {
    const stat = fs.statSync(file);
    return `${stat.size}:${stat.mtimeMs}`;
  } catch {
    return "missing";
  }
}
