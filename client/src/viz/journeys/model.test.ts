import { describe, expect, it } from "vitest";
import { graphInput, graphSignature, litPath, oddsText, pct, stepProblems, unscoredText, type JourneyMap, type JourneyPath } from "./model";

const map = {
  groups: [{ id: "start", label: "Start" }, { id: "unused", label: "Nobody" }],
  surfaces: [
    { id: "home", title: "Home", group: "start", status: "today", controls: [], files: [], capabilities: [], shots: [] },
    { id: "sidebar", title: "Sidebar", status: "today", controls: [], files: [], capabilities: [], shots: [] },
    { id: "list", title: "List", status: "today", controls: [], files: [], capabilities: [], shots: [] },
    { id: "find", title: "Find", status: "proposed", controls: [], files: [], capabilities: [], shots: [] },
  ],
  transitions: [
    { id: "t1", from: "home", to: "list", label: "Open list", status: "today" },
    { id: "t2", from: "sidebar", to: "list", label: "click a row", status: "today" },
    { id: "t3", from: "home", to: "find", label: "Cmd-K", status: "proposed" },
  ],
  scenarios: [],
} as unknown as JourneyMap;

const step = (at: string, p?: number, via: string[] = []) => ({ at, p, via, verbs: [], shots: [] });
const path = (steps: ReturnType<typeof step>[]): JourneyPath => ({ id: "p", name: "p", kind: "click", steps, end_shots: [] });

describe("litPath", () => {
  it("numbers each surface a step stands on and lights the moves between them", () => {
    const lit = litPath(map, path([step("home"), step("list"), step("list")]));
    expect([...lit.badges]).toEqual([["home", [1]], ["list", [2, 3]]]);
    expect([...lit.edges]).toEqual(["t1"]);
    expect(lit.unmapped).toEqual([]);
  });

  it("starts a step at its via surface, and names a move the map lacks", () => {
    const lit = litPath(map, path([step("find"), step("list", undefined, ["sidebar"]), step("home")]));
    expect([...lit.passes]).toEqual(["sidebar"]);
    expect([...lit.edges]).toEqual(["t2"]);
    expect(lit.unmapped).toEqual([{ step: 3, from: "list", to: "home" }]);
    // find → sidebar needs no transition (the sidebar is on the screen), but the graph draws the hop.
    expect(lit.jumps).toEqual([{ step: 2, from: "find", to: "sidebar", how: "on-screen" }]);
  });

  it("goes through a global surface (on every screen) when the map has no direct move", () => {
    const g = { ...map, surfaces: map.surfaces.map((s) => (s.id === "sidebar" ? { ...s, global: true } : s)) } as JourneyMap;
    const lit = litPath(g, path([step("find"), step("list"), step("sidebar")]));
    // find → list has no transition, but the sidebar is everywhere and leads to the list: that move is lit.
    expect([...lit.passes]).toEqual(["sidebar"]);
    expect([...lit.edges]).toEqual(["t2"]);
    // Moving onto a global surface never needs a transition; both hops are drawn.
    expect(lit.unmapped).toEqual([]);
    expect(lit.jumps.map((j) => [j.from, j.to, j.how])).toEqual([["find", "sidebar", "everywhere"], ["list", "sidebar", "everywhere"]]);
  });
});

describe("a page and its parts (part_of)", () => {
  const part = (id: string, extra = {}) => ({ id, title: id, status: "proposed", part_of: "find", controls: ["A", "B", "C", "D"], files: [], capabilities: [], shots: [], ...extra });
  // The parts come before their page in the file; the page still heads its frame.
  const paged = { ...map, surfaces: [part("a", { group: "start" }), part("b"), ...map.surfaces] } as JourneyMap;

  it("stays on the page between the page and its parts: no move is missing and no hop is drawn", () => {
    const lit = litPath(paged, path([step("home"), step("find"), step("a"), step("b")]));
    expect(lit.unmapped).toEqual([]);
    expect(lit.jumps).toEqual([]);
    expect([3, 4].map((n) => lit.into.get(n)?.how)).toEqual(["on-page", "on-page"]);
  });

  it("lays the page out as a frame in its group, its own box first, then its parts", () => {
    const g = graphInput(paged);
    expect(g.groups).toContainEqual({ id: "page:find", arrange: "column" });
    const inFrame = g.nodes.filter((n) => n.parent === "page:find").map((n) => n.id);
    expect(inFrame).toEqual(["find", "a", "b"]);
    // A proposed part lists three controls and "+1 more": four lines under its title.
    expect(g.nodes.find((n) => n.id === "a")!.height).toBeGreaterThan(g.nodes.find((n) => n.id === "home")!.height + 3 * 14);
  });
});

describe("via label", () => {
  // Two moves from home to list; the server resolves the step's `via` label to one of them (resolve_via).
  const two = { ...map, transitions: [...map.transitions, { id: "t4", from: "home", to: "list", label: "Quick view", status: "today" }] } as JourneyMap;
  const viaStep = (move: string | null) => ({ ...step("list"), via_label: "Quick view", move });

  it("lights the move the server resolved, not the first with the same ends", () => {
    const lit = litPath(two, path([step("home"), viaStep("t4")]));
    expect([...lit.edges]).toEqual(["t4"]);
    expect(lit.into.get(2)).toMatchObject({ label: "Quick view", edge: "t4" });
  });

  it("shows a label that names no move as a missing move", () => {
    const lit = litPath(two, path([step("home"), viaStep(null)]));
    expect([...lit.edges]).toEqual([]);
    expect(lit.unmapped).toEqual([{ step: 2, from: "home", to: "list" }]);
  });
});

describe("odds", () => {
  it("keeps tiny odds visible and names a path that cannot get there", () => {
    expect(pct(0.005)).toBe("<1%");
    expect(pct(null)).toBe("–");
    expect(oddsText(0, "blocked")).toBe("not possible");
    expect(oddsText(0, "wrong-result")).toBe("wrong result");
    expect(oddsText(0.42, null)).toBe("42%");
    // A path whose step 2 has no estimate is unscored, unless a step already makes it not possible.
    expect(oddsText(null, null, [2])).toBe("unscored");
    expect(oddsText(0, "blocked", [2])).toBe("not possible");
    expect(unscoredText([2])).toBe("step 2 needs an estimate (p)");
  });
});

describe("graphInput", () => {
  it("frames only groups that hold a surface and dashes proposed moves", () => {
    const g = graphInput(map);
    expect(g.groups).toEqual([{ id: "g:start", label: "Start" }]);
    expect(g.nodes.find((n) => n.id === "home")).toMatchObject({ parent: "g:start" });
    expect(g.edges.find((e) => e.id === "t3")?.dashed).toBe(true);
  });

  it("leaves out the moves of a surface on every screen, which would cross the whole canvas", () => {
    const g = graphInput({ ...map, surfaces: map.surfaces.map((s) => (s.id === "sidebar" ? { ...s, global: true } : s)) } as JourneyMap);
    expect(g.edges.map((e) => e.id)).not.toContain("t2");
    expect(g.edges.map((e) => e.id)).toContain("t1");
  });
});

describe("stepProblems", () => {
  it("files a step's load warnings under its step number, for that path only", () => {
    const m = {
      ...map,
      problems: [
        { severity: "warning", message: "a", scenario: "s", path: "p", step: 3 },
        { severity: "warning", message: "b", scenario: "s", path: "other", step: 3 },
        { severity: "warning", message: "c", where: "home" },
      ],
    } as unknown as JourneyMap;
    const got = stepProblems(m, "s", "p");
    expect([...got.keys()]).toEqual([3]);
    expect(got.get(3)!.map((p) => p.message)).toEqual(["a"]);
  });

  it("keeps the graph signature when only prose changes", () => {
    const edited = { ...map, scenarios: [{ id: "s", title: "New", paths: [] }], context: "more words" } as unknown as JourneyMap;
    expect(graphSignature(edited)).toBe(graphSignature(map));
    const moved = { ...map, transitions: map.transitions.slice(1) } as JourneyMap;
    expect(graphSignature(moved)).not.toBe(graphSignature(map));
  });
});
