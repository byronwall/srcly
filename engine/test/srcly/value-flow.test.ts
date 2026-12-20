import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { ValueFlowResult } from "../../src/srcly/contracts/value-flow";
import { anchorGraphOp } from "../../src/srcly/ops/anchor-graph";
import { selectExpressionOp, valueFlowOp } from "../../src/srcly/ops/value-flow";
import { createEngineSession, type EngineSession } from "../../src/srcly/session";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

const basics = fileURLToPath(new URL("../../examples/value-flow-basics", import.meta.url));
const srclyClient = fileURLToPath(new URL("../../../client", import.meta.url));

function sessionFor(root: string, tsconfig: string | null = null) {
  const source = path.join(root, "src");
  return createEngineSession({ root, source, tsconfig, typescriptFrom: chooseTypescript(root, source).from });
}

/**
 * The span of `text` on the first line of `file` that contains `marker`
 * (default: the text itself). A marker starting with "=" must be the whole
 * trimmed line, so `{props.node.name}` alone is not `title={props.node.name}`.
 */
function find(root: string, file: string, text: string, marker = text) {
  const lines = fs.readFileSync(path.join(root, file), "utf8").split("\n");
  const whole = marker.startsWith("=") ? marker.slice(1) : null;
  const index = lines.findIndex((line) => (whole ? line.trim() === whole : line.includes(marker)));
  if (index < 0) throw new Error(`${marker} is not in ${file}`);
  const column = lines[index].indexOf(text) + 1;
  return { file, text, span: { startLine: index + 1, startColumn: column, endLine: index + 1, endColumn: column + text.length } };
}

const kinds = (ledger: ValueFlowResult) => ledger.rows.map((row) => row.kind);
const terminal = (ledger: ValueFlowResult) => ledger.rows.filter((row) => row.kind === "terminal");

describe("value-flow basics", () => {
  const session = sessionFor(basics);

  it("follows a prop read to its JSX text slot", () => {
    const ledger = valueFlowOp(session, find(basics, "src/direct-property.tsx", "props.item.title"));
    expect(ledger.outcome).toBe("ok");
    expect(kinds(ledger)).toEqual(["input", "transfer", "terminal"]);
    expect(terminal(ledger)[0]).toMatchObject({ status: "proven", note: "JSX render slot", line: 2 });
    expect(ledger.rows[1].label).toBe("props.item");
  }, 60_000);

  it("names the same outcome as the graph for one expression: assumed through a sourceless call, ok through the standard library", () => {
    for (const [file, text, outcome] of [["src/external-calls.tsx", "props.title", "assumed"], ["src/imported-calls.tsx", "props.tone", "assumed"], ["src/direct-property.tsx", "props.item.title", "ok"]] as const) {
      const at = find(basics, file, text, file === "src/external-calls.tsx" ? "slugify(props.title)" : text);
      expect(valueFlowOp(session, at).outcome, `${file} ${text}`).toBe(outcome);
      expect(anchorGraphOp(session, { ...at, direction: "forward" }).outcome, `${file} ${text}`).toBe(outcome);
    }
  }, 60_000);

  it("keeps two bindings with the same field name apart", () => {
    const left = valueFlowOp(session, find(basics, "src/same-name-negative.tsx", "props.left.name"));
    const right = valueFlowOp(session, find(basics, "src/same-name-negative.tsx", "props.right.name"));
    expect(terminal(left).map((row) => row.line)).toEqual([4]);
    expect(terminal(right).map((row) => row.line)).toEqual([5]);
    expect(left.rows.some((row) => row.label.includes("right"))).toBe(false);
  });

  it("says what ?? keeps and that ! is an assertion, not a check", () => {
    const fallback = valueFlowOp(session, find(basics, "src/null-vs-finite.tsx", "props.count ?? 0"));
    const row = fallback.rows.find((item) => item.kind === "fallback")!;
    expect(row.note).toContain("?? keeps 0");
    expect(row.status).toBe("proven");
    const asserted = valueFlowOp(session, find(basics, "src/null-vs-finite.tsx", "String(props.maybe!)"));
    const assertion = asserted.rows.find((item) => item.label === "props.maybe!")!;
    expect(assertion).toMatchObject({ kind: "branch" });
    expect(assertion.note).toMatch(/^assertion, not a check/);
  });

  it("keeps two calls of one helper apart in the ledger (T13)", () => {
    const ledger = valueFlowOp(session, find(basics, "src/two-call-identity-helper.tsx", "props.a", "id(props.a)"));
    expect(ledger.outcome).toBe("ok");
    expect(ledger.rows.map((row) => `${row.kind}:${row.label}@${row.line}`)).toEqual([
      "input:props.a@11",
      "transfer:value@4",
      "transfer:value@5",
      "transfer:return@5",
      "transfer:id(props.a)@11",
      "terminal:id(props.a)@11",
    ]);
    expect(ledger.rows.some((row) => row.line === 12)).toBe(false);
  });

  it("leaves a helper through both calls when the ledger starts inside it: each is a true destination", () => {
    const ledger = valueFlowOp(session, find(basics, "src/two-call-identity-helper.tsx", "value", "return value;"));
    expect(ledger.outcome).toBe("ok");
    expect(ledger.rows.some((row) => row.kind === "boundary")).toBe(false);
    expect(ledger.rows.filter((row) => row.kind === "terminal").map((row) => row.line)).toEqual([11, 12]);
  });

  it("never lets an argument the callee does not return reach the result (T13)", () => {
    const ledger = valueFlowOp(session, find(basics, "src/returns-other-argument.tsx", "props.first", "pick(props.first"));
    // It ends at `a`, which pick never reads: never at the slot.
    const ends = ledger.rows.filter((row) => row.kind === "terminal");
    expect(ends.map((row) => [row.label, row.line, row.note])).toEqual([["a", 4, "ends here · never read"]]);
    expect(ledger.frontiers).toEqual([]);
  });

  it("names a value nothing reads as a terminal row, so the ledger agrees with the anchor graph", () => {
    const ledger = valueFlowOp(session, find(basics, "src/dead-end.tsx", "props.label", "unused ="));
    expect(ledger.outcome).toBe("ok");
    expect(ledger.rows.find((row) => row.kind === "terminal")).toMatchObject({ status: "proven", label: "unused", note: "ends here · never read" });
    expect(ledger.frontiers).toEqual([]);
  });

  it("offers candidates innermost first and refuses a selection that is not one expression", () => {
    const caret = find(basics, "src/direct-property.tsx", "title", "props.item.title");
    const point = { ...caret.span, endColumn: caret.span.startColumn };
    const candidates = selectExpressionOp(session, { file: caret.file, span: point });
    expect(candidates.candidates.map((item) => item.text)).toEqual(["props.item.title", "{props.item.title}"]);
    expect(() => valueFlowOp(session, { file: caret.file, span: { ...caret.span, endColumn: caret.span.endColumn - 2 }, text: "props.item.tit" }))
      .toThrowError(expect.objectContaining({ code: "unsupported-selection" }));
  });

  it("refuses a stale generation by name", () => {
    expect(() => valueFlowOp(session, { ...find(basics, "src/direct-property.tsx", "props.item.title"), expectedGeneration: 99 }))
      .toThrowError(expect.objectContaining({ code: "stale-generation" }));
  });
});

describe("source ledger on the NoteView store seed", () => {
  const root = fileURLToPath(new URL("../../examples/symbol-graph", import.meta.url));
  const file = "src/components/NoteView.tsx";

  it("keeps invocation tags inside the engine for both field and whole-object selections", () => {
    const session = sessionFor(root);
    const titleAt = find(root, file, "props.note.title", "createStore({");
    const wholeAt = find(root, file, "props.note", "createStore({");
    const title = valueFlowOp(session, titleAt);
    const whole = valueFlowOp(session, wholeAt);
    const provider = session.tier1().provider();

    for (const [ledger, at] of [[title, titleAt], [whole, wholeAt]] as const) {
      expect(["ok", "partial", "assumed"]).toContain(ledger.outcome);
      expect(ledger.selection).toMatchObject(at);
      expect(ledger.rows[0]).toMatchObject({ kind: "input", label: at.text, line: at.span.startLine });
      let tagged = 0;
      for (const row of ledger.rows) {
        const proof = row.elementId ? provider.getRelations(row.elementId, "backward")
          .find((relation) => relation.id === row.relationId)?.proof : undefined;
        if (!proof?.instance) continue;
        tagged++;
        const { kind, detail, locations } = proof;
        expect(row.proof).toContainEqual(expect.objectContaining({ kind, detail, locations }));
      }
      expect(tagged).toBeGreaterThan(0);
      expect(ledger.rows.flatMap((row) => row.proof).every((proof) => !("instance" in proof))).toBe(true);
    }
    expect(title.selection.span).not.toEqual(whole.selection.span);
  }, 60_000);
});

describe.skipIf(!fs.existsSync(path.join(srclyClient, "src/components/HotSpotItem.tsx")))("value flow on srcly's own client (M3 acceptance)", () => {
  let session: EngineSession;
  const ledger = (file: string, text: string, marker?: string) => {
    session ??= sessionFor(srclyClient, "tsconfig.app.json");
    return valueFlowOp(session, find(srclyClient, file, text, marker));
  };

  it("135: props.node.name reaches the JSX text slot, proven, through the props.node read", () => {
    const result = ledger("src/components/HotSpotItem.tsx", "props.node.name", "={props.node.name}");
    expect(result.outcome).toBe("ok");
    expect(result.rows.map((row) => [row.kind, row.label, row.status])).toEqual([
      ["input", "props.node.name", "proven"],
      ["transfer", "props.node", "proven"],
      ["terminal", "props.node.name", "proven"],
    ]);
    expect(terminal(result)[0].note).toBe("JSX render slot");
  }, 120_000);

  it("134: title={props.node.name} is its own ledger ending at a DOM attribute", () => {
    const title = ledger("src/components/HotSpotItem.tsx", "props.node.name", "title={props.node.name}");
    const text = ledger("src/components/HotSpotItem.tsx", "props.node.name", "={props.node.name}");
    expect(terminal(title)[0].note).toBe("DOM attribute or property");
    expect(text.rows.some((row) => row.line === terminal(title)[0].line)).toBe(false);
  });

  it("130: props.rank ?? \"–\" is a proven fallback that keeps 0", () => {
    const row = ledger("src/components/HotSpotItem.tsx", "props.rank ?? \"–\"").rows.find((item) => item.kind === "fallback")!;
    expect(row.status).toBe("proven");
    expect(row.note).toContain("?? keeps 0");
  });

  it("145: value()! is labelled an assertion; formatMetricWithUnit is crossed only because it has one call site", () => {
    const result = ledger("src/components/HotSpotItem.tsx", "props.valueText ?? (value() === null ? \"N/A\" : formatMetricWithUnit(props.metric, value()!))");
    expect(result.rows.find((row) => row.label === "value()!")?.note).toMatch(/^assertion, not a check/);
    const call = result.rows.find((row) => row.label === "formatMetricWithUnit(…)")!;
    expect(call.kind).toBe("transform");
    expect(call.note).toContain("one call site");
  });

  it("HotSpotList.tsx: item.node passes through row(...) to its own HotSpotItem; the other call of row never appears (T13)", () => {
    const result = ledger("src/components/HotSpotList.tsx", "item.node", "row(item.node");
    // The graph's answer: the value goes on into HotSpotItem and stops there later, never at row's other call.
    expect(result.outcome).toBe("partial");
    // The kinds of stop, not their count: HotSpotItem hands `node` to more than one context callback (select, open).
    // Its metric chip reads the scope's cutoffs (viz/signal), which resolve, so no unresolved-symbol stop remains.
    expect([...new Set(result.rows.filter((row) => row.kind === "boundary").map((row) => row.reason))].sort()).toEqual(["disconnected"]);
    expect(result.rows.find((row) => row.kind === "terminal" && row.label === "HotSpotItem")).toMatchObject({ note: "handed to a component" });
    // The other call of row, in this same file, is not this walk's (HotSpotItem's own rows may share its line number).
    const lines = fs.readFileSync(path.join(srclyClient, "src/components/HotSpotList.tsx"), "utf8").split("\n");
    const walked = lines.findIndex((line) => line.includes("row(item.node"));
    const other = lines.findIndex((line, index) => index !== walked && line.includes("row(")) + 1;
    expect(other).toBeGreaterThan(0);
    const here = result.rows.filter((row) => row.file === "src/components/HotSpotList.tsx");
    expect(here.length).toBeGreaterThan(0);
    expect(here.some((row) => row.line === other)).toBe(false);
  });
});
