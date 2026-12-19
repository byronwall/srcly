import { describe, expect, it } from "vitest";
import type { FlowItem, FlowMap } from "../../symbols/contract";
import type { FlowRow } from "../../symbols/contract";
import { callsOf, chain, excerpt, facts, fileFacts, find, joins, layout, parents, preview, score, stairs } from "./model";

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

  it("scores a flow: files to read, shared files, and par after merging together groups", () => {
    const m = map([flow("a", ["x.ts", "p.ts", "q.ts", "r.ts", "s.ts"]), flow("b", ["s.ts", "p.ts", "q.ts", "r.ts"]), flow("c", ["s.ts", "y.ts"])]);
    m.together = [{ files: ["p.ts", "q.ts", "r.ts"], flows: 2 }, { files: ["y.ts", "z.ts"], flows: 1 }];
    const sc = score(m, layout(m, 0), m.flows[0]);
    expect(sc.shared).toEqual(["s.ts"]);
    expect(sc.read).toEqual(["x.ts", "p.ts", "q.ts", "r.ts"]);
    expect(sc.merges).toEqual([{ files: ["p.ts", "q.ts", "r.ts"], flows: 2, save: 2 }]);
    expect(sc.par).toBe(2);
  });

  it("previews merges: each one chosen takes its saving off the files to read, and all of them reach par", () => {
    const m = map([flow("a", ["x.ts", "p.ts", "q.ts", "r.ts", "u.ts", "v.ts"]), flow("b", ["p.ts", "q.ts", "r.ts", "u.ts", "v.ts"])], 9);
    m.together = [{ files: ["p.ts", "q.ts", "r.ts"], flows: 2 }, { files: ["u.ts", "v.ts"], flows: 2 }];
    const sc = score(m, layout(m, 0), m.flows[0]);
    expect(preview(sc, new Set()).read).toBe(6);
    expect(preview(sc, new Set([1])).read).toBe(5);
    expect(preview(sc, new Set([0, 1])).read).toBe(sc.par);
    expect(sc.par).toBe(3);
    // A previewed merge draws its files as one column, named by its first file.
    const rows = ["x.ts", "p.ts", "u.ts", "q.ts", "v.ts"].map((f, i): FlowRow => ({ id: `${f}#f`, name: "f", file: f, line: 1, endLine: 2, declLine: 1, depth: i ? 1 : 0, state: "open", at: [] }));
    const st = stairs(rows, () => false, false, new Set(), joins(sc.merges, new Set([0])));
    expect(st.cols).toEqual(["x.ts", "p.ts", "u.ts", "v.ts"]);
    expect(st.members.get("p.ts")).toEqual(["p.ts", "q.ts"]);
  });
});

describe("Flow reader", () => {
  const r = (name: string, file: string, depth: number, state: FlowRow["state"] = "open", at: number[] = []): FlowRow => ({ id: `${file}#${name}`, name, file, line: 1, endLine: 2, declLine: 1, depth, state, at });
  const rows = [r("main", "a.ts", 0), r("log", "s.ts", 1, "open", [3]), r("fmt", "b.ts", 2, "open", [1]), r("x", "c.ts", 1, "cut", [4]), r("y", "c.ts", 1, "cut", [5]), r("log", "s.ts", 1, "again", [6]), r("go", "b.ts", 1, "open", [7])];

  it("draws one column per file read, first visit first, and drops shared rows and columns when hidden", () => {
    const all = stairs(rows, (f) => f === "s.ts", false);
    expect(all.cols).toEqual(["a.ts", "s.ts", "b.ts"]);
    // Three calls read elsewhere in a row fold into one line.
    expect(all.items.map((s) => (s.kind === "row" ? s.row.name : `+${s.rows.length}`))).toEqual(["main", "log", "fmt", "+3", "go"]);
    const hidden = stairs(rows, (f) => f === "s.ts", true);
    expect(hidden.cols).toEqual(["a.ts", "b.ts"]);
    expect(hidden.items.map((s) => (s.kind === "row" ? s.row.name : `+${s.rows.length}`))).toEqual(["main", "fmt", "x", "y", "go"]);
  });

  it("finds each function's calls and cuts its excerpt around them", () => {
    const calls = callsOf(rows);
    expect(calls.get(0)!.map((c) => c.row.name)).toEqual(["log", "x", "y", "log", "go"]);
    expect(calls.get(1)!.map((c) => c.row.name)).toEqual(["fmt"]);
    expect(excerpt(10, 14, [12])).toEqual([[10, 14]]);
    expect(excerpt(10, 60, [20, 22, 40], 2)).toEqual([[10, 11], [19, 23], [39, 41]]);
    // A constructor read from its first field initializer (line 10) starts its excerpt at its own declaration (30).
    expect(excerpt(10, 60, [11, 40], 1, 8, 30)).toEqual([[10, 12], [30, 30], [39, 41]]);
  });

  it("finds rows by name or file and keeps their callers, so the tree still reads", () => {
    const up = parents(rows);
    expect(up).toEqual([-1, 0, 1, 0, 0, 0, 0]);
    expect(chain(up, 2)).toEqual([0, 1, 2]);
    const f = find(rows, up, "FMT");
    expect(f.hits).toEqual([2]);
    expect([...f.keep].sort()).toEqual([0, 1, 2]);
    // Kept rows never fold, even three calls read elsewhere side by side.
    const st = stairs(rows, () => false, false, new Set(), new Map(), find(rows, up, "c.ts").keep);
    expect(st.items.map((s) => (s.kind === "row" ? s.row.name : "fold"))).toEqual(["main", "x", "y"]);
  });
});
