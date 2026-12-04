import { describe, expect, it } from "vitest";
import type { FlowItem, FlowMap } from "../../symbols/contract";
import { facts, fileFacts, layout } from "./model";

const flow = (id: string, files: string[]): FlowItem => ({ id, name: id, file: files[0], line: 1, functions: files.length, files: files.map((f, i) => [f, i]) });
const map = (flows: FlowItem[], sharedAt = 3): FlowMap =>
  ({ root: "/r", group: "g", groups: [], flows, depth: 4, sharedAt, together: [], index: {} as FlowMap["index"] });

describe("Flows layout", () => {
  it("counts distinct files apart from file reads", () => {
    const l = layout(map([flow("a", ["x.ts", "s.ts"]), flow("b", ["y.ts", "s.ts"])]), 28);
    expect(l.readers.size).toBe(3);
    expect(l.total).toBe(4);
    expect(l.cols).toEqual(["s.ts"]);
  });

  it("has no columns for flows that share no file, and all of a lone flow's files", () => {
    expect(layout(map([flow("a", ["x.ts"]), flow("b", ["y.ts"])]), 28).cols).toEqual([]);
    expect(layout(map([flow("a", ["x.ts", "y.ts"])]), 28).cols.sort()).toEqual(["x.ts", "y.ts"]);
  });

  it("classes shared and exclusive files against the whole group, not the shown rows", () => {
    const m = map([flow("a", ["x.ts", "s.ts"]), flow("b", ["s.ts", "y.ts"]), flow("c", ["s.ts", "z.ts"])]);
    const fx = facts(m, layout(m, 1), m.flows[0]);
    expect(fx.shared).toEqual(["s.ts"]);
    expect(fx.only).toEqual(["x.ts"]);
  });

  it("searches and hides shared columns without changing the group's counts", () => {
    const m = map([flow("run", ["x.ts", "s.ts", "t.ts"]), flow("b", ["s.ts", "t.ts", "y.ts"]), flow("c", ["s.ts", "z.ts"])]);
    const l = layout(m, 28, { query: "RU" });
    expect(l.matched.map((f) => f.id)).toEqual(["run"]);
    expect(l.readers.get("s.ts")).toBe(3);
    const h = layout(m, 28, { hideShared: true });
    expect(h.cols).toEqual(["t.ts"]);
    expect(h.sharedHidden).toBe(1);
    const ff = fileFacts(m, h, "t.ts");
    expect(ff.flows.map((r) => [r.flow.id, r.hops])).toEqual([["b", 1], ["run", 2]]);
    expect(ff.shared).toBe(false);
  });
});
