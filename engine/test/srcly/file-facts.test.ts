import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { FileFactsResult } from "../../src/srcly/contracts/file-facts";
import { fileFactsOp } from "../../src/srcly/ops/file-facts";
import { createEngineSession, requireTypescript } from "../../src/srcly/session";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

const example = (name: string) => fileURLToPath(new URL(`../../examples/${name}`, import.meta.url));

function factsFor(root: string) {
  const source = path.join(root, "src");
  const session = createEngineSession({ root, source, tsconfig: null, typescriptFrom: chooseTypescript(root, source).from });
  return { result: fileFactsOp(session, {}), tier1: requireTypescript(session.tier1(), "test") };
}

/** Lines of `file` whose trimmed text is one of `texts`, so the test never pins line numbers. */
function linesWhere(root: string, file: string, keep: (text: string) => boolean): number[] {
  return fs.readFileSync(path.join(root, file), "utf8").split("\n").flatMap((text, index) => (keep(text.trim()) ? [index + 1] : []));
}

const lines = (result: FileFactsResult, rule: string, file: string) => result.findings.filter((f) => f.rule === rule && f.file === file).map((f) => f.line);

describe("fileFacts", () => {
  it("lists every program file once, and each rule's site once", () => {
    for (const name of ["effects-basics", "value-flow-basics"]) {
      const root = example(name);
      const { result, tier1 } = factsFor(root);
      expect(result.files.map((f) => f.file)).toEqual(tier1.inputs.files.map((f) => path.relative(root, f).split(path.sep).join("/")).sort());
      const keys = result.findings.map((f) => `${f.rule}:${f.file}:${f.line}:${f.column}`);
      expect(new Set(keys).size).toBe(keys.length);
    }
  });

  it("effects: dropped promises, outside writes and I/O sites, with the module's top level as its own unit", () => {
    const root = example("effects-basics");
    const { result } = factsFor(root);
    const dropped = ["fetch(url);", "fetch(url).then(() => undefined);", "fetch(url).catch();"];
    expect(lines(result, "dropped-promise", "src/cases.ts")).toEqual(linesWhere(root, "src/cases.ts", (text) => dropped.includes(text)));
    // A top-level write to the module's own state is its initialization; the same writes in a function are outside writes.
    expect(lines(result, "outside-write", "src/module-level.ts")).toEqual(linesWhere(root, "src/module-level.ts", (text) => text === "cache.set(key, value);" || text === "loaded = true;").slice(1));
    expect(lines(result, "io-site", "src/module-level.ts")).toEqual(linesWhere(root, "src/module-level.ts", (text) => text.startsWith("console.log(")));
    expect(result.files.find((f) => f.file === "src/module-level.ts")).toEqual({ file: "src/module-level.ts", jsx: false, units: 3 });
  });

  it("impossible defenses are the guards defenseRecord proves, and none without a null proof", () => {
    const root = example("value-flow-basics");
    const { result } = factsFor(root);
    expect(result.nullProof).toBe(true);
    // One finding per `impossible` answer in the fixture's `// expect:` comments; a line can hold several guards.
    const impossible = fs.readFileSync(path.join(root, "src/defense-proof.ts"), "utf8").split("\n").flatMap((text, index) => {
      const answers = /\/\/ expect: (.+)$/.exec(text)?.[1].split(";") ?? [];
      return answers.filter((answer) => answer.trim() === "impossible").map(() => index + 1);
    });
    expect(impossible.length).toBeGreaterThan(10);
    expect(lines(result, "impossible-defense", "src/defense-proof.ts")).toEqual(impossible);
    expect(result.files.find((f) => f.file === "src/direct-property.tsx")?.jsx).toBe(true);
    expect(result.files.find((f) => f.file === "src/defense-proof.ts")?.jsx).toBe(false);

    const loose = factsFor(example("value-flow-loose")).result;
    expect(loose.nullProof).toBe(false);
    expect(loose.counts.guards).toBeGreaterThan(0);
    expect(loose.findings.filter((f) => f.rule === "impossible-defense")).toEqual([]);
  });
});
