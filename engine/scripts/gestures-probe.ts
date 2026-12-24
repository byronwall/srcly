import fs from "node:fs";
import path from "node:path";
import { gesturesOp } from "../src/srcly/ops/gestures";
import { createEngineSession } from "../src/srcly/session";
import { chooseTypescript } from "../src/srcly/typescript-choice";

// pnpm gestures-probe --root <repo> [--components A,B] [--out file.json]: the `gestures` op on a real repo, with its time and counts.
const arg = (name: string) => {
  const at = process.argv.indexOf(`--${name}`);
  return at < 0 ? undefined : process.argv[at + 1];
};
const root = path.resolve(arg("root") ?? ".");
const started = Date.now();
const session = createEngineSession({ root, source: root, tsconfig: null, typescriptFrom: chooseTypescript(root, root).from });
session.tier1();
const built = Date.now();
const result = gesturesOp(session, { components: arg("components")?.split(",") });
const out = arg("out");
if (out) fs.writeFileSync(out, JSON.stringify(result));
const reach = result.gestures.map((g) => g.reaches.length).sort((a, b) => a - b);
console.log(JSON.stringify({ ...result.counts, functions: result.functions.length, medianReach: reach[reach.length >> 1], maxReach: reach.at(-1), programMs: built - started, opMs: Date.now() - built, bytes: JSON.stringify(result).length }));
