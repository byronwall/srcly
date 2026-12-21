import path from "node:path";
import { fileURLToPath } from "node:url";
import type * as TypeScript from "typescript";
import { expect, it } from "vitest";
import { defenseRecord } from "../../src/analysis/source-defenses";
import { createEngineSession, requireTypescript } from "../../src/srcly/session";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

// Suggested by the TASK-0191 break-it pass: one guard per allow-list row of unprovenNonNull, in both directions.
// `possible`: a value the row must not prove (the fallback can run). `impossible`: a value the row must keep proven.
const root = fileURLToPath(new URL("./__fixtures__/allow-list-rows", import.meta.url));

it("each allow-list row of the non-null proof answers as its fixture line says", () => {
  const source = path.join(root, "src");
  const tier1 = requireTypescript(createEngineSession({ root, source, tsconfig: null, typescriptFrom: chooseTypescript(root, source).from }).tier1(), "test");
  const { ts, program } = tier1;
  const checker = program.getTypeChecker();
  const file = program.getSourceFile(path.join(source, "rows.ts"))!;

  const answers: string[] = [];
  const visit = (node: TypeScript.Node) => {
    let record = null;
    if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken) record = defenseRecord(ts, checker, node.left, node, "fallback");
    else if (ts.isPropertyAccessExpression(node) && node.questionDotToken) record = defenseRecord(ts, checker, node.expression, node, "optional-chain");
    if (record) answers.push(`${record.location.line}: ${record.verdict === "impossible" ? "impossible" : "possible"}`);
    ts.forEachChild(node, visit);
  };
  visit(file);

  const expected = file.text.split("\n").flatMap((line, index) => {
    const match = /\/\/ expect: (.+)$/.exec(line);
    return match ? [`${index + 1}: ${match[1].trim()}`] : [];
  });
  expect(expected.length).toBeGreaterThan(25);
  expect(answers).toEqual(expected);
});
