import { describe, expect, it } from "vitest";
import { RECIPE_URL, SCHEMA_URL, UNCLAIMED, blastRadius, changedShares, draftPrompt, layout, riskScores, scanRisk, testGapPoints, testLevel, type CapMap, type CapNode } from "./model";

const node = (id: string, parent: string | null, children: string[], direct: number, files: [string, number][] = []): CapNode => ({
  id,
  file: "docs/capabilities/a.yaml",
  title: id,
  promise: "",
  how: null,
  parent,
  children,
  state: "built",
  tasks: [],
  docs: [],
  refs: files.map(([path, loc]) => ({ role: "implementation", path, loc, exists: true, resolves: true })),
  loc: { direct, total: direct, files: files.length, shared_files: 0 },
  tests: { linked: 0, resolved: 0, unit_lines: 0, e2e_lines: 0, lines_per_100_loc: null },
});

const map: CapMap = {
  status: "checked",
  ok: true,
  roots: ["area"],
  nodes: [
    { ...node("area", null, ["leaf"], 0), loc: { direct: 0, total: 300, files: 2, shared_files: 0 } },
    // A shared file: the leaf is allocated 300 LOC of 400 whole-file LOC.
    node("leaf", "area", [], 300, [["src/a.ts", 300], ["src/b.ts", 100]]),
  ],
  diagnostics: [],
  loc: { eligible: 400, claimed: 300, unclaimed: 100, eligible_files: 3, claimed_files: 2, unclaimed_files: 1, claimed_pct: 75 },
  unclaimed: [{ path: "src/old.ts", loc: 100, new: false }],
};

describe("layout", () => {
  it("fills a leaf with its files a level down, never a tile that repeats its title", () => {
    const lay = layout(map, "area", 400, 300);
    expect(lay.groups.map((g) => g.id)).toEqual(["leaf"]);
    expect(lay.tiles.map((t) => t.file).sort()).toEqual(["src/a.ts", "src/b.ts"]);
    // File tiles split the allocated LOC by whole-file size, so the group still adds up.
    expect(lay.tiles.reduce((s, t) => s + t.value, 0)).toBeCloseTo(300);
  });

  it("keeps the authored order when every sibling has one, and sorts by size otherwise", () => {
    const stage = (id: string, loc: number, order?: number) => ({ ...node(id, "flow", [], loc, [[`src/${id}.ts`, loc]]), order });
    const flow = (orders: (number | undefined)[]): CapMap => ({
      ...map,
      roots: ["flow"],
      nodes: [
        { ...node("flow", null, ["read", "parse", "write"], 0), loc: { direct: 0, total: 600, files: 3, shared_files: 0 } },
        stage("read", 100, orders[0]),
        stage("parse", 300, orders[1]),
        stage("write", 200, orders[2]),
      ],
      loc: { ...map.loc!, unclaimed: 0 },
    });
    const ordered = layout(flow([1, 2, 3]), null, 600, 400).tiles;
    expect(ordered.map((t) => [t.id, t.rank])).toEqual([["read", 1], ["parse", 2], ["write", 3]]);
    // One missing or a repeated value: by size, with no ranks.
    for (const orders of [[1, 2, undefined], [1, 1, 2]]) {
      expect(layout(flow(orders), null, 600, 400).tiles.map((t) => [t.id, t.rank])).toEqual([["parse", undefined], ["write", undefined], ["read", undefined]]);
    }
  });

  it("sizes boxes by the chosen measure and splits a capability's share across its files by that measure", () => {
    const m: CapMap = {
      ...map,
      nodes: [
        { ...map.nodes[0], measures: { loc: { direct: 0, total: 300 }, complexity: { direct: 0, total: 30 }, functions: { direct: 0, total: 6 }, files: { direct: 0, total: 2 } } },
        {
          ...map.nodes[1],
          // a.ts: 300 LOC, CCN 10; b.ts: 100 LOC, CCN 30. By complexity, a.ts gets 10/40 of the leaf's 30.
          refs: [
            { role: "implementation", path: "src/a.ts", loc: 300, complexity: 10, functions: 2, files: 1, exists: true, resolves: true },
            { role: "implementation", path: "src/b.ts", loc: 100, complexity: 30, functions: 4, files: 1, exists: true, resolves: true },
          ],
          measures: { loc: { direct: 300, total: 300 }, complexity: { direct: 30, total: 30 }, functions: { direct: 6, total: 6 }, files: { direct: 2, total: 2 } },
        },
      ],
      unclaimed: [{ path: "src/old.ts", loc: 100, complexity: 5, functions: 1, files: 1, new: false }],
      measures: {
        loc: { eligible: 400, claimed: 300, unclaimed: 100, unmeasured_files: 0 },
        complexity: { eligible: 35, claimed: 30, unclaimed: 5, unmeasured_files: 0 },
        functions: { eligible: 7, claimed: 6, unclaimed: 1, unmeasured_files: 0 },
        files: { eligible: 3, claimed: 2, unclaimed: 1, unmeasured_files: 0 },
      },
    };
    const lay = layout(m, null, 400, 300, 18, "complexity");
    expect(lay.groups.map((g) => [g.id, g.value])).toEqual([["area", 30], [UNCLAIMED, 5]]);
    const tiles = layout(m, "area", 400, 300, 18, "complexity").tiles;
    expect(Object.fromEntries(tiles.map((t) => [t.file, t.value]))).toEqual({ "src/a.ts": 7.5, "src/b.ts": 22.5 });
  });

  it("outlines a parent tile's children and its own files inside it, and none inside a leaf", () => {
    const m: CapMap = {
      ...map,
      roots: ["area"],
      nodes: [
        { ...node("area", null, ["mid", "leaf"], 0), loc: { direct: 0, total: 700, files: 4, shared_files: 0 } },
        { ...node("mid", "area", ["a", "b"], 100, [["src/mid.ts", 100]]), loc: { direct: 100, total: 600, files: 1, shared_files: 0 } },
        node("a", "mid", [], 300, [["src/a.ts", 300]]),
        node("b", "mid", [], 200, [["src/b.ts", 200]]),
        node("leaf", "area", [], 100, [["src/leaf.ts", 100]]),
      ],
      loc: { ...map.loc!, unclaimed: 0 },
    };
    const lay = layout(m, null, 800, 600);
    expect(lay.tiles.map((t) => t.id)).toEqual(["mid", "leaf"]);
    expect(lay.inner.map((b) => [b.group, b.id, b.own, b.value])).toEqual([["mid", "a", false, 300], ["mid", "b", false, 200], ["mid", "mid", true, 100]]);
    const mid = lay.tiles[0];
    for (const b of lay.inner) expect(b.x >= mid.x && b.y >= mid.y && b.x + b.w <= mid.x + mid.w + 0.01 && b.y + b.h <= mid.y + mid.h + 0.01).toBe(true);
  });

  it("draws a file claimed through only: as declaration tiles by their lines, plus the rest of its share", () => {
    const decl = (name: string, line: number, end_line: number) => ({ name, resolved: { line, end_line, detail: name }, candidates: [] });
    // actions.ts (100 LOC) has two claimants, so the leaf's share is 50; it names 2 declarations of 10 and 5 lines.
    const leaf: CapNode = {
      ...node("leaf", null, [], 50),
      refs: [{ role: "implementation", path: "src/actions.ts", loc: 100, exists: true, resolves: true, only: [decl("keep", 1, 10), decl("snooze", 12, 16)] }],
    };
    const tiles = layout({ ...map, roots: ["leaf"], nodes: [leaf] }, "leaf", 400, 300).tiles;
    expect(tiles.map((t) => [t.decl?.rest ? "(rest)" : t.decl?.name, Math.round(t.value)])).toEqual([["(rest)", 35], ["keep", 10], ["snooze", 5]]);
  });

  it("zoomed into one capability shows only it, not the unclaimed code", () => {
    const lay = layout(map, "leaf", 400, 300);
    expect(lay.groups.map((g) => g.id)).toEqual(["leaf"]);
    expect(lay.groups.some((g) => g.id === UNCLAIMED)).toBe(false);
  });
});

describe("changedShares", () => {
  it("weights each file by the capability's allocated part and leaves unchanged capabilities out", () => {
    const m: CapMap = {
      ...map,
      nodes: [
        node("a", null, [], 300, [["src/a.ts", 300], ["src/shared.ts", 100]]),
        node("b", null, [], 50, [["src/shared.ts", 100]]),
        node("c", null, [], 10, [["src/c.ts", 10]]),
      ],
    };
    // shared.ts fully rewritten (100 of 100 lines); a.ts untouched.
    const out = changedShares(m, { "src/shared.ts": [60, 40] });
    // a: 50 of its 350 allocated LOC; b: all of its 50.
    expect(out.get("a")!.share).toBeCloseTo(50 / 350);
    expect(out.get("b")!.share).toBeCloseTo(1);
    expect(out.has("c")).toBe(false);
  });

  it("keeps a claimed file that was emptied to 0 LOC, with a zero share when nothing else is allocated", () => {
    const m: CapMap = { ...map, nodes: [node("a", null, [], 0, [["src/a.ts", 0]])] };
    const out = changedShares(m, { "src/a.ts": [0, 5] });
    expect(out.get("a")!.share).toBe(0);
    expect(out.get("a")!.files.map((f) => f.path)).toEqual(["src/a.ts"]);
  });
});

describe("layout, own files", () => {
  it("gives a zoomed area's own files a box of file tiles, like its children", () => {
    const m: CapMap = {
      ...map,
      nodes: [
        { ...node("area", null, ["leaf"], 100, [["src/area-a.ts", 60], ["src/area-b.ts", 40]]), loc: { direct: 100, total: 400, files: 4, shared_files: 0 } },
        node("leaf", "area", [], 300, [["src/a.ts", 300]]),
      ],
    };
    const lay = layout(m, "area", 400, 300);
    const own = lay.groups.find((g) => g.id === "area")!;
    expect(own.own).toBe(true);
    expect(lay.tiles.filter((t) => t.group === "area").map((t) => t.file).sort()).toEqual(["src/area-a.ts", "src/area-b.ts"]);
  });
});

describe("blastRadius", () => {
  it("marks from 10 distinct importers, counts a capability once however many imports, and leaves n/a ones out", () => {
    const ids = Array.from({ length: 26 }, (_, i) => `c${i}`);
    const m: CapMap = { ...map, nodes: [node("hub", null, [], 10), node("py", null, [], 10), ...ids.map((id) => node(id, null, [], 10))] };
    const edge = (from: string, to: string) => ({ from, to, imports: 3, files: [] });
    const wide = blastRadius(m, ids.slice(0, 10).flatMap((id) => [edge(id, "hub"), edge(id, "hub")]), {});
    expect(wide.scores.get("hub")).toMatchObject({ level: "wide", value: 10 });
    expect(blastRadius(m, ids.slice(0, 9).map((id) => edge(id, "hub")), {}).scores.has("hub")).toBe(false);
    expect(blastRadius(m, ids.slice(0, 25).map((id) => edge(id, "hub")), {}).scores.get("hub")?.level).toBe("widest");
    expect(blastRadius(m, ids.slice(0, 12).map((id) => edge(id, "py")), { py: "no import graph for .py" }).scores.has("py")).toBe(false);
  });
});

describe("riskScores", () => {
  it("takes the worst function over its files, splits a shared file's findings, and names a file the scan lacks", () => {
    const m: CapMap = {
      ...map,
      nodes: [node("a", null, [], 1000, [["src/x.ts", 500], ["src/y.ts", 500]]), node("b", null, [], 500, [["src/y.ts", 500]]), node("c", null, [], 100, [["src/gone.ts", 100]])],
    };
    const files = new Map([
      ["src/x.ts", { ccn: 42, fn: { name: "parse", line: 7 }, findings: 0 }],
      ["src/y.ts", { ccn: 12, fn: { name: "small", line: 1 }, findings: 12 }],
    ]);
    const r = riskScores(m, files);
    // a: CCN 42 from x.ts is high. b: 6 of y.ts's 12 findings over its 250 allocated LOC = 24 per 1,000, high too.
    expect(r.scores.get("a")?.level).toBe("high");
    expect(r.detail.get("a")?.worst).toEqual({ path: "src/x.ts", name: "parse", line: 7 });
    expect(r.detail.get("b")?.perK).toBeCloseTo(24);
    expect(r.na.c).toBe("its files are not in the scan");
  });

  it("keeps unchecked files out of the findings rate, names an unmeasured capability, and reads a Windows scan", () => {
    const m: CapMap = { ...map, nodes: [node("a", null, [], 200, [["src/x.ts", 100], ["src/y.ts", 100]]), node("u", null, [], 100, [["src/u.ts", 100]])] };
    const scan = {
      type: "folder",
      path: "C:\\repo",
      children: [
        { type: "file", path: "C:\\repo\\src\\x.ts", metrics: { complexity: 3, finding_count: 2 } },
        { type: "file", path: "C:\\repo\\src\\y.ts", metrics: { complexity: 45, finding_count: null } },
        { type: "file", path: "C:\\repo\\src\\u.ts", metrics: { complexity: null, finding_count: null } },
      ],
    };
    const r = riskScores(m, scanRisk(scan, "C:\\repo"));
    // 2 findings over the 100 checked LOC, not the 200 claimed; CCN 45 from the Windows path still counts.
    expect(r.detail.get("a")).toMatchObject({ ccn: 45, perK: 20, checkedLoc: 100 });
    expect(r.na.u).toBe("no function measured and no file checked yet");
    // A claimed file the scan lacks counts as unchecked code, so the inspector can say the rate is partial.
    const missing = riskScores({ ...map, nodes: [node("m", null, [], 200, [["src/x.ts", 100], ["src/gone.ts", 100]])] }, new Map([["src/x.ts", { ccn: 12, fn: null, findings: 0 }]]));
    expect(missing.detail.get("m")).toMatchObject({ perK: 0, checkedLoc: 100, loc: 200 });
  });
});

describe("testGapPoints", () => {
  it("leaves out a point with code in a submodule, whose churn the parent's history lacks, and lists it", () => {
    const tested = (n: CapNode): CapNode => ({ ...n, tests: { ...n.tests, lines_per_100_loc: 10 } });
    const m: CapMap = {
      ...map,
      nodes: [tested(node("app", null, [], 100, [["src/a.ts", 100]])), tested(node("lib", null, [], 100, [["vendor/lib/x.ts", 100]]))],
      unclaimed: [{ path: "src/old.ts", loc: 10, new: false }, { path: "vendor/lib/helper.ts", loc: 10, new: false }],
    };
    const { points, unmeasured } = testGapPoints(m, { "src/a.ts": [30, 20], "src/old.ts": [5, 0] }, ["vendor/lib"]);
    expect(points.map((p) => [p.id, p.x])).toEqual([["app", 50], [`${UNCLAIMED}:src`, 50]]);
    expect(unmeasured).toEqual(["lib", `${UNCLAIMED}:vendor/lib`]);
  });
});

describe("testLevel", () => {
  // #590: a node untested on purpose, or proved only by a parent's subtree test, is not "No test".
  const coded = (tests: Partial<CapNode["tests"]>, extra: Partial<CapNode> = {}): CapNode => ({
    ...node("x", null, [], 100, [["src/x.ts", 100]]),
    tests: { linked: 0, resolved: 0, unit_lines: 0, e2e_lines: 0, lines_per_100_loc: 0, ...tests },
    ...extra,
  });
  it("reads state untested and inherited-only tests apart from no test", () => {
    expect(testLevel(coded({}))).toBe("none");
    expect(testLevel(coded({}, { state: "untested", reason: "dev script" }))).toBe("untested");
    expect(testLevel(coded({ inherited_from: [{ node: "p", path: "e2e/p.spec.ts", resolves: true }], inherited_lines: 40 }))).toBe("inherited");
    // An inherited test that does not resolve proves nothing.
    expect(testLevel(coded({ inherited_from: [{ node: "p", path: "e2e/gone.spec.ts", resolves: false }] }))).toBe("none");
    // Own tests decide the level; inherited lines stay out of the ratio.
    expect(testLevel(coded({ resolved: 1, lines_per_100_loc: 3, inherited_from: [{ node: "p", path: "e2e/p.spec.ts", resolves: true }] }))).toBe("thin");
  });
});

describe("draftPrompt (#873)", () => {
  it("gives every repository the same recipe, with its own folder and size", () => {
    const loc = { eligible: 1234, eligible_files: 9, claimed: 0, unclaimed: 1234, claimed_files: 0, unclaimed_files: 9, claimed_pct: null };
    const a = draftPrompt("/repos/a", loc);
    const b = draftPrompt("/repos/b");
    expect(a).toContain("the repository at /repos/a. Work in that folder.");
    expect(a).toContain("1,234 LOC of code to map in 9 files");
    expect(a).toContain("uvx srcly capabilities check . --no-base");
    expect(a).toContain(RECIPE_URL);
    expect(a).toContain(SCHEMA_URL);
    // Only the first line (the folder and size) differs.
    expect(a.split("\n").slice(1)).toEqual(b.split("\n").slice(1));
  });
});
