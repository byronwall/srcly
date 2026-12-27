import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { symbolRefsOp } from "../../src/srcly/ops/symbol-refs";
import { createEngineSession } from "../../src/srcly/session";

const root = path.join(import.meta.dirname, "__fixtures__/symbol-refs");

describe("symbolRefs and a receiver whose type is declared", () => {
  it("adds the member a known object runs to the one its declared type names, and none for a receiver known by type alone", () => {
    const known = symbolRefsOp(createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root }), { files: ["src/known.ts"] });
    const text = fs.readFileSync(path.join(root, "src/known.ts"), "utf8").split("\n");
    const calls = known.files[0].refs.filter((r) => r.kind === "call").map((r) => {
      const own = r.own === undefined ? null : known.targets[r.own];
      return [text[r.line - 1].trim(), known.targets[r.target!].line, own && `${own.line}:${own.column}`];
    });
    const column = (line: number, name: string, nth = 0) => `${line}:${text[line - 1].split(name).slice(0, nth + 1).join(name).length + 1}`;
    expect(calls).toEqual([
      ["JOB.run();", 4, column(7, "run")],
      ['JOB["run"]();', 4, column(7, "run")],
      ["JOB.next!.run();", 4, column(7, "run", 1)],
      ["JOBS.first.run();", 4, column(8, "run")],
      ["JOBS.again.run();", 4, column(7, "run")],
      ["made.bump();", 9, "6:3"],
      ["job.run();", 4, null],
      ["later.run();", 4, null],
      ["TABLE.run();", 24, column(24, "run")],
      ['SORT.compare("a", "b");', 25, column(25, "compare")],
      // `super.run()` is the base class's, whatever overrides it.
      ["super.run();", 32, "32:3"],
      // A member that the program replaces may run another function: only its type is known.
      ["HOOKS.open();", 45, null],
      ["HOOKS.close();", 45, null],
      ["HOOKS.keep();", 45, column(45, "keep", 1)],
    ]);
    // Each function names every declared member that a call through a type can bind to, those of the types above included.
    const place = (i: number) => `${known.targets[i].name}:${known.targets[i].line}`;
    expect(known.implementations.map((i) => [place(i.member), i.of.map(place)])).toEqual([
      ["run:7", ["run:4"]],
      ["run:7", ["run:4"]],
      ["run:8", ["run:4"]],
      ["run:10", ["run:4"]],
      ["name:30", ["name:3"]],
      ["at:31", ["at:27"]],
      ["run:32", ["run:4"]],
      ["run:35", ["run:32", "run:4"]],
      // A class that inherits what its interface asks for: the base's own member runs.
      ["name:43", ["name:3"]],
      ["run:40", ["run:4"]],
      // Each stands for its own signature in the type written beside it.
      ["open:45", ["open:45"]],
      ["close:45", ["close:45"]],
      ["keep:45", ["keep:45"]],
      // The base class is in another file: its own place there.
      ["bump:6", ["bump:54"]],
    ]);
  });
});
