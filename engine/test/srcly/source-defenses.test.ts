import path from "node:path";
import { fileURLToPath } from "node:url";
import type * as TypeScript from "typescript";
import { describe, expect, it } from "vitest";
import { defenseRecord } from "../../src/analysis/source-defenses";
import { createEngineSession, requireTypescript } from "../../src/srcly/session";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

const root = fileURLToPath(new URL("../../examples/value-flow-basics", import.meta.url));

describe("impossible defenses need a non-null proof", () => {
  it("answers each guard in defense-proof.ts as its comment says", () => {
    const source = path.join(root, "src");
    const tier1 = requireTypescript(createEngineSession({ root, source, tsconfig: null, typescriptFrom: chooseTypescript(root, source).from }).tier1(), "test");
    const { ts, program } = tier1;
    const checker = program.getTypeChecker();
    const file = program.getSourceFile(path.join(source, "defense-proof.ts"))!;
    const lines = file.text.split("\n");

    // The two call shapes tier 2 uses: `x ?? y` and `x?.name`.
    const answers: string[] = [];
    const visit = (node: TypeScript.Node) => {
      let record = null;
      if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken) record = defenseRecord(ts, checker, node.left, node, "fallback");
      else if (ts.isPropertyAccessExpression(node) && node.questionDotToken) record = defenseRecord(ts, checker, node.expression, node, "optional-chain");
      if (record) {
        // Every guard in the fixture has a type with no null in it: the rows test the proof, not the type.
        expect(record.verdict === "impossible" || /boundary/.test(record.origin ?? ""), `${record.location.line}: ${record.expression}`).toBe(true);
        answers.push(`${record.location.line}: ${record.verdict === "impossible" ? "impossible" : record.origin}`);
      }
      ts.forEachChild(node, visit);
    };
    visit(file);

    const expected = lines.flatMap((line, index) => {
      const match = /\/\/ expect: (.+)$/.exec(line);
      return match ? match[1].split(";").map((answer) => `${index + 1}: ${answer.trim()}`) : [];
    });
    expect(expected.length).toBeGreaterThan(20);
    expect(answers).toEqual(expected);
  });

  // Open finding X2 (TASK-0191 break-it): the lib types `JSON.stringify` as `string`, but it returns undefined for
  // undefined, a function or a symbol, so `JSON.stringify(v) ?? "null"` can run. Not seen in real data yet.
  it.todo("does not prove `JSON.stringify(v) ?? \"null\"` when `v` can be undefined");
});
