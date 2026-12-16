import { describe, expect, it } from "vitest";
import { cumulativeOdds, graphInput, graphSignature, litPath, pathOdds, pathSummary, pct, stepProblems, unusedTransitions, type JourneyMap, type JourneyPath } from "./model";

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

describe("odds", () => {
  it("multiplies step estimates and keeps tiny odds visible", () => {
    const p = path([step("home", 0.5), step("list"), step("list", 0.01)]);
    expect(pathOdds(p)).toBeCloseTo(0.005);
    expect(cumulativeOdds(p)).toEqual([0.5, 0.5, 0.005]);
    expect(pct(pathOdds(p))).toBe("<1%");
    expect(pct(null)).toBe("–");
    expect(pathOdds(path([step("home")]))).toBeNull();
  });
});

describe("graphInput", () => {
  it("frames only groups that hold a surface and dashes proposed moves", () => {
    const g = graphInput(map);
    expect(g.groups).toEqual([{ id: "g:start", label: "Start" }]);
    expect(g.nodes.find((n) => n.id === "home")).toMatchObject({ parent: "g:start" });
    expect(g.edges.find((e) => e.id === "t3")?.dashed).toBe(true);
    expect(unusedTransitions(map).map((t) => t.id)).toEqual(["t1", "t2", "t3"]);
  });
});

describe("pathSummary and stepProblems", () => {
  it("names the step that loses the most people, ignoring sure steps", () => {
    const s = pathSummary(path([step("home", 0.9), step("list", 0.5), step("list", 1), step("list", 0.6)]));
    expect(s.steps).toBe(4);
    expect(s.worst).toEqual({ step: 2, p: 0.5 });
    expect(pathSummary(path([step("home", 1), step("list")])).worst).toBeNull();
  });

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
