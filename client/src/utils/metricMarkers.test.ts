import { describe, expect, it } from "vitest";
import { groupHits, hitsInRange, lineDecorations, markMetric, markersFor, stepHit } from "./metricMarkers";

const m = (line: number, note = "", end_line = line) => ({ line, end_line, note });

describe("metricMarkers", () => {
  it("merges markers on one line and collapses repeated notes", () => {
    const hits = groupHits([m(9, "&&"), m(3, "if"), m(9, "&&"), m(9, "?:")]);
    expect(hits).toEqual([
      { line: 3, endLine: 3, notes: ["if"] },
      { line: 9, endLine: 9, notes: ["&& ×2", "?:"] },
    ]);
  });

  it("locates average complexity with the complexity markers", () => {
    const markers = { complexity: [m(1, "if")] };
    expect(markersFor(markers, "complexity_avg")).toHaveLength(1);
    expect(markersFor(markers, "loc")).toEqual([]);
    expect(markersFor(null, "complexity")).toEqual([]);
  });

  it("keeps hits that overlap the range, including spans that start before it", () => {
    const hits = groupHits([m(2, "", 6), m(10), m(20)]);
    expect(hitsInRange(hits, 5, 12).map((h) => h.line)).toEqual([2, 10]);
  });

  it("steps forward and back, wrapping at the ends", () => {
    const hits = groupHits([m(5), m(10), m(15)]);
    expect(stepHit(hits, null, 1)?.line).toBe(5);
    expect(stepHit(hits, null, -1)?.line).toBe(15);
    expect(stepHit(hits, 10, 1)?.line).toBe(15);
    expect(stepHit(hits, 15, 1)?.line).toBe(5);
    expect(stepHit(hits, 5, -1)?.line).toBe(15);
    expect(stepHit(hits, 12, -1)?.line).toBe(10);
    expect(stepHit([], 1, 1)).toBeNull();
  });

  it("decorates every line a span covers, with the note on the first", () => {
    const deco = lineDecorations(groupHits([m(4, "comment", 6)]));
    expect([...deco.entries()]).toEqual([
      [4, { note: "comment", first: true }],
      [5, { note: "", first: false }],
      [6, { note: "", first: false }],
    ]);
  });

  // The fixtures of issues #881-#883, as the analyzer marks them.
  const render = { name: "render", line: 1, end_line: 4 };
  const callback = { name: "map(ƒ)", line: 2, end_line: 2 };
  const view = (scope: typeof render | null) => ({ scope, witness: null, language: "ts" as const });

  it("attributes a nested callback's marks to the callback, not the selected scope", () => {
    const params = { parameter_count: [{ line: 2, end_line: 2, note: "1 param", scope: callback, amount: 1 }] };
    const sel = markMetric(params, "parameter_count", view(render));
    expect(sel.summary).toBe("render declares 0 params. Not counted: 1 in a nested function.");
    expect(sel.hits).toEqual([{ line: 2, endLine: 2, notes: ["map(ƒ) (nested): 1 param"], context: true }]);

    const complexity = {
      complexity: [
        { line: 2, end_line: 2, note: "if", scope: render, amount: 1 },
        { line: 2, end_line: 2, note: "&&", scope: callback, amount: 1 },
      ],
    };
    const ccn = markMetric(complexity, "complexity", view(render));
    expect(ccn.summary).toBe("CCN starts at 1: 1 + 1 marked decision = 2. Not counted: 1 in a nested function.");
    expect(ccn.hits[0].notes).toEqual(["+1: if", "map(ƒ) (nested): &&"]);
    expect(ccn.hits[0].context).toBe(false);
  });

  it("finds a shallow scope's nesting witness and keeps the whole file's depth cutoff", () => {
    const nesting = {
      max_nesting_depth: [
        { line: 2, end_line: 2, note: "if", amount: 1 },
        { line: 7, end_line: 7, note: "if", amount: 1 },
        { line: 8, end_line: 8, note: "if", amount: 2 },
        { line: 9, end_line: 9, note: "if", amount: 3 },
      ],
    };
    const shallow = markMetric(nesting, "max_nesting_depth", view({ name: "shallow", line: 1, end_line: 4 }));
    expect(shallow.hits.map((h) => [h.line, h.notes])).toEqual([[2, ["level 1: if"]]]);
    const file = markMetric(nesting, "max_nesting_depth", view(null));
    expect(file.hits.map((h) => h.line)).toEqual([9]);
    expect(markMetric(nesting, "max_nesting_depth", view({ name: "flat", line: 20, end_line: 22 })).hits).toEqual([]);
  });
});
