import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { symbolRefsOp } from "../../src/srcly/ops/symbol-refs";
import { createEngineSession } from "../../src/srcly/session";

const root = path.join(import.meta.dirname, "__fixtures__/symbol-refs");

describe("symbolRefs and a member that the program replaces", () => {
  it("names the first function only where it still runs, and where it is replaced", () => {
    const { files, targets } = symbolRefsOp(createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root }), { files: ["src/replaced.ts"] });
    const text = fs.readFileSync(path.join(root, "src/replaced.ts"), "utf8").split("\n");
    const uses = files[0].refs.filter((r) => ["run", "open", "shut"].includes(text[r.line - 1].slice(r.column - 1, r.endColumn - 1)) && text[r.line - 1][r.column - 2] === ".");
    expect(uses.map((r) => [text[r.line - 1].trim(), r.own === undefined ? null : targets[r.own].line])).toEqual([
      ["SET.inner.run();", 2],
      // The object that holds the member is replaced.
      ["SET.swapped.run();", null],
      ["HOOK.open = open;", 4],
      ["HOOK.open();", null],
      ["HOOK.shut();", null],
    ]);
  });
});
