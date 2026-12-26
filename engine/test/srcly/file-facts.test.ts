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
    const dropped = ["fetch(url);", "fetch(url).then(() => undefined);", "fetch(url).catch();", "store?.save();"];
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

  // These three held for tier 2 (`fileSignals`) on the same fixtures before the findings moved here.
  it("finds each type-impossible guard of bad-ish-solid once, in the file that holds it", () => {
    const { result } = factsFor(example("bad-ish-solid"));
    const defenses = result.findings.filter((f) => f.rule === "impossible-defense");
    expect(defenses.map((f) => `${f.file}:${f.line}`)).toEqual([
      "src/DashboardShell.tsx:12",
      "src/DashboardShell.tsx:13",
      "src/DashboardShell.tsx:51",
      "src/DashboardShell.tsx:52",
      "src/DashboardShell.tsx:53",
      "src/DashboardShell.tsx:68",
      "src/DashboardShell.tsx:68",
      "src/DashboardShell.tsx:110",
      "src/DashboardShell.tsx:111",
      "src/DashboardShell.tsx:133",
      "src/DashboardShell.tsx:134",
      "src/DashboardShell.tsx:135",
    ]);
    expect(defenses[0].message).toContain('`route.toolbar.theme ?? "light"`');
  });

  it("finds Chart's repeated fork on props.type, Solid <Match> sites included", () => {
    const { result } = factsFor(example("bad-ish-solid"));
    const forks = result.findings.filter((f) => f.rule === "repeated-fork");
    expect(forks).toEqual([expect.objectContaining({ file: "src/Chart.tsx", line: 37, endLine: 48 })]);
    expect(forks[0].message).toContain("`props.type` at 4 sibling branch sites (lines 37, 38, 45, 48)");
  });

  it("reports a parent that relays context-like props, or a broad prop bundle, to a same-feature child", () => {
    const relay = factsFor(fileURLToPath(new URL("./__fixtures__/context-relay", import.meta.url))).result;
    const relays = relay.findings.filter((f) => f.rule === "context-relay" || f.rule === "broad-prop-bundle");
    expect(relays.map((f) => `${f.rule} ${f.file}:${f.line}`)).toEqual([
      "broad-prop-bundle src/notes/NotesPage.tsx:10",
      "context-relay src/notes/NotesPage.tsx:11",
    ]);
    expect(relays[1].message).toContain("Relays `workspace`, `settings` to `NoteList`");
    expect(factsFor(example("bad-ish-solid")).result.findings.some((f) => f.rule === "context-relay" || f.rule === "broad-prop-bundle")).toBe(false);
  });
});
