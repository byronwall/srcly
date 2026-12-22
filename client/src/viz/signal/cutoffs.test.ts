import { beforeAll, describe, expect, it } from "vitest";
import { setMetricCatalog } from "../../utils/metricsStore";
import { treemapRampPosition } from "../treemap/utils/colors";
import { buildCutoffs, cutoffsInView, nodeSignal, signalOf, withOutside, type Signal } from "./cutoffs";

const def = (id: string, direction: string, color_domain: number[], color_per_file = false) =>
  ({ id, direction, color_domain, color_per_file, picker: true }) as any;

beforeAll(() => {
  setMetricCatalog({
    groups: [],
    metrics: [
      def("complexity", "higher-worse", [0, 10, 50]),
      def("loc", "neutral", [0, 200, 800], true),
      def("coverage", "lower-worse", [100, 60, 20]),
    ],
  });
});

const file = (name: string, metrics: Record<string, unknown>, children: any[] = []) => ({ name, type: "file", metrics, children });
const folder = (name: string, children: any[]) => ({ name, type: "folder", metrics: {}, children });
const fn = (name: string, metrics: Record<string, unknown>, children: any[] = []) => ({ name, type: "function", metrics, children });
const body = () => ({ name: "(body)", type: "function_body", metrics: { complexity: 999 } });
/** `n` calm files of 100 lines each, so the files after them hold the top of the rank. */
const calm = (n: number, complexity = 1) => Array.from({ length: n }, (_, i) => file(`calm${i}`, { complexity, loc: 100 }));
const sig = (scope: any, metricId = "complexity") => {
  const c = buildCutoffs(scope, metricId);
  return (node: any) => signalOf(c, node.metrics);
};

/** The rule as `artModel.ts` states it: rank each file by (ramp position, raw), then apply the Moss cuts. */
function rankAssigned(files: any[], metricId: string): Map<any, Signal> {
  const out = new Map<any, Signal>();
  const items = files
    .filter((f) => f.metrics[metricId] !== null && f.metrics[metricId] !== undefined)
    .map((f) => ({ f, t: treemapRampPosition(metricId, f.metrics), raw: Number(f.metrics[metricId]), w: f.metrics.loc }))
    .sort((a, b) => a.t - b.t || a.raw - b.raw);
  const total = items.reduce((s, i) => s + i.w, 0);
  let sum = 0;
  for (let start = 0; start < items.length; ) {
    let end = start;
    while (end < items.length && items[end].t === items[start].t && items[end].raw === items[start].raw) sum += items[end++].w;
    const rank = sum / total;
    for (let i = start; i < end; i++) {
      const { f, t } = items[i];
      out.set(f, rank >= 0.97 && t >= 0.5 ? "red" : rank >= 0.92 && t >= 0.3 ? "yellow" : null);
    }
    start = end;
  }
  for (const f of files) if (!out.has(f)) out.set(f, "na");
  return out;
}

describe("buildCutoffs", () => {
  it("gives equal values that straddle the cut the same signal", () => {
    // Alone, `a` ends at rank 0.96 (below the cut); the pair ends at 1.
    const a = file("a", { complexity: 40, loc: 100 });
    const b = file("b", { complexity: 40, loc: 400 });
    const of = sig(folder("r", [...calm(95), a, b]));
    expect([of(a), of(b)]).toEqual(["red", "red"]);
  });

  it("matches the rank on every file of a random tree, and never falls as the value rises", () => {
    let seed = 42;
    const rand = () => (seed = (seed * 1664525 + 1013904223) % 4294967296) / 4294967296;
    for (const metricId of ["complexity", "loc"]) {
      for (let round = 0; round < 20; round++) {
        const files = Array.from({ length: 300 }, (_, i) => {
          const loc = 1 + Math.floor(rand() ** 3 * 2000);
          const value = rand() < 0.03 ? null : Math.floor(rand() ** (1 + round / 4) * (metricId === "loc" ? 3000 : 120));
          // For LOC the value is also the weight.
          return file(`f${i}`, metricId === "loc" ? { loc: value } : { complexity: value, loc });
        });
        const root = folder("r", [folder("a", files.slice(0, 150)), folder("b", [folder("c", files.slice(150))])]);
        const c = buildCutoffs(root, metricId);
        const want = rankAssigned(files, metricId);
        const wanted = files.map((f) => want.get(f));
        expect(files.map((f) => signalOf(c, f.metrics))).toEqual(wanted);
        expect(c.bands.reduce((s, b) => s + b.count, 0)).toBe(300);

        const level = (s: Signal) => (s === "red" ? 2 : s === "yellow" ? 1 : 0);
        let last = 0;
        for (let v = 0; v <= 3200; v++) {
          const now = level(signalOf(c, { [metricId]: v }));
          expect(now).toBeGreaterThanOrEqual(last);
          last = now;
        }
      }
    }
  });

  it("colors nothing in a clean scope, and reds the hottest file once it passes the floor", () => {
    const top = file("top", { complexity: 2, loc: 500 });
    const clean = buildCutoffs(folder("r", [...calm(50), top]), "complexity");
    expect(clean.bands.map((b) => b.signal)).toEqual(["calm"]);
    expect([clean.red, clean.yellow]).toEqual([null, null]);

    const hot = file("hot", { complexity: 12, loc: 1 });
    const c = buildCutoffs(folder("r", [...calm(50), hot]), "complexity");
    expect(signalOf(c, hot.metrics)).toBe("red");
    expect(c.bands[0]).toEqual({ signal: "red", min: 12, max: 12, count: 1 });
    expect(c.red).toBe(12);
  });

  it("orders values past the domain top by their raw value", () => {
    // Every file is past 50, so all sit at ramp position 1.
    const files = Array.from({ length: 100 }, (_, i) => file(`f${i}`, { complexity: 100 + i, loc: 10 }));
    const c = buildCutoffs(folder("r", files), "complexity");
    expect(c.bands.map((b) => [b.signal, b.count, b.min, b.max])).toEqual([
      ["red", 4, 196, 199],
      ["yellow", 5, 191, 195],
      ["calm", 91, 100, 190],
    ]);
  });

  it("flags the low values of a lower-worse metric", () => {
    const files = Array.from({ length: 100 }, (_, i) => file(`f${i}`, { coverage: i, loc: 10 }));
    const c = buildCutoffs(folder("r", files), "coverage");
    expect(c.worse).toBe("lower");
    expect(c.red).toBe(3);
    expect(c.yellow).toBe(8);
    expect([0, 3, 4, 8, 9, 99].map((v) => signalOf(c, { coverage: v }))).toEqual(["red", "red", "yellow", "yellow", null, null]);
  });

  it("ranks the functions inside a file, one vote each, without body fillers", () => {
    const inner = fn("inner", { complexity: 60 });
    const fns = Array.from({ length: 39 }, (_, i) => fn(`f${i}`, { complexity: 1 }));
    const scope = file("a.ts", { complexity: 60, loc: 900 }, [fn("outer", { complexity: 2 }, [inner, body()]), ...fns, body()]);
    const c = buildCutoffs(scope, "complexity");
    expect(c.unit).toBe("function");
    // 41 functions; the fillers' 999 would have taken the red band.
    expect(c.bands.map((b) => [b.signal, b.count, b.max])).toEqual([["red", 1, 60], ["calm", 40, 2]]);
    expect(nodeSignal(c, inner)).toBe("red");
    expect(nodeSignal(c, scope)).toBe("red");
    expect(nodeSignal(c, scope.children[0])).toBe(null);
  });
});

describe("nodeSignal", () => {
  it("shows a folder the worst signal it holds", () => {
    const hot = file("hot", { complexity: 80, loc: 400 }, [fn("big", { complexity: 80 }), fn("small", { complexity: 1 })]);
    const warm = file("warm", { complexity: 30, loc: 300 });
    const root = folder("r", [
      folder("calm", calm(92)),
      folder("deep", [folder("deeper", [hot])]),
      folder("warm", [warm, file("w2", { complexity: 1, loc: 100 })]),
      folder("na", [file("x.md", { complexity: null, loc: 100 })]),
      folder("empty", []),
    ]);
    const c = buildCutoffs(root, "complexity");
    expect(root.children.map((n) => nodeSignal(c, n))).toEqual([null, "red", "yellow", "na", null]);
    expect(nodeSignal(c, root)).toBe("red");
    expect(nodeSignal(c, hot)).toBe("red");
    // A function under a folder scope answers with its own value.
    expect(hot.children.map((n) => nodeSignal(c, n))).toEqual(["red", null]);
  });

  it("answers a copy of a node and a group row the scan lacks", () => {
    const hot = fn("cb", { complexity: 50 }, [fn("deep", { complexity: 1 })]);
    const members = [fn("cb", { complexity: 1 }), hot, fn("cb", { complexity: 2 })].map((f, i) => ({ ...f, start_line: i + 1 }));
    const scope = file("a.tsx", { complexity: 50, loc: 300 }, [...members, ...Array.from({ length: 40 }, (_, i) => fn(`f${i}`, { complexity: 1 }))]);
    const c = buildCutoffs(scope, "complexity");
    expect(nodeSignal(c, scope.children[1])).toBe("red");
    // The treemap draws spread copies (with a "(body)" child added): same answer.
    expect(nodeSignal(c, { ...scope.children[1], children: [...scope.children[1].children, body()] })).toBe("red");
    // The sidebar folds same-named siblings into a row the scan lacks: it shows its worst member.
    expect(nodeSignal(c, { name: "cb", type: "group", children: scope.children.slice(0, 3) })).toBe("red");
    expect(nodeSignal(c, { name: "cb", type: "group", children: [scope.children[0], scope.children[2]] })).toBe(null);
  });

  it("keeps the repo's colors in a view, and counts only the view's units", () => {
    // `warm` is the worst of its own folder, but nothing beside the repo's hot file.
    const warm = file("warm", { complexity: 12, loc: 100 }, [fn("w", { complexity: 12 }), fn("x", { complexity: 1 })]);
    const quiet = folder("quiet", [warm, ...calm(5)]);
    const root = folder("r", [quiet, folder("loud", [file("hot", { complexity: 80, loc: 900 }), ...calm(40)])]);
    expect(nodeSignal(buildCutoffs(quiet, "complexity"), warm)).toBe("red");
    const repo = buildCutoffs(root, "complexity");
    for (const view of [root, quiet, warm]) expect(nodeSignal(cutoffsInView(repo, view), warm)).toBe(null);
    expect(cutoffsInView(repo, quiet)).toMatchObject({ unit: "file", red: repo.red, bands: [{ signal: "calm", min: 1, max: 12, count: 6 }] });
    expect(cutoffsInView(repo, warm)).toMatchObject({ unit: "function", bands: [{ signal: "calm", count: 2 }] });
  });

  it("counts a graph's neighbors outside the view in its key, and only those the scale ranked", () => {
    const at = (path: string, node: any) => Object.assign(node, { path });
    const hot = at("/r/logic/hot.ts", file("hot.ts", { complexity: 80, loc: 900 }));
    const own = at("/r/ui/entry.ts", file("entry.ts", { complexity: 1 }));
    const ui = at("/r/ui", folder("ui", [own]));
    const root = at("/r", folder("r", [ui, at("/r/logic", folder("logic", [hot, ...calm(40)]))]));
    const repo = cutoffsInView(buildCutoffs(root, "complexity"), ui);
    // `own` is drawn too, and is counted once.
    expect(withOutside(repo, ui, [own, hot]).bands).toMatchObject([{ signal: "red", min: 80, max: 80, count: 1 }, { signal: "calm", count: 1 }]);
    // Ranked over the view only, the neighbor has no color and no place in the key.
    const view = buildCutoffs(ui, "complexity");
    expect(withOutside(view, ui, [own, hot])).toBe(view);
  });

  it("keeps siblings with the same name and line apart", () => {
    // Two `map(ƒ)` callbacks on one line: one hot, one calm. Either order.
    for (const order of [[60, 1], [1, 60]]) {
      const twins = order.map((v) => ({ ...fn("map(ƒ)", { complexity: v }), start_line: 10 }));
      const scope = file("a.ts", { complexity: 60, loc: 300 }, [...twins, ...Array.from({ length: 30 }, (_, i) => fn(`f${i}`, { complexity: 1 }))]);
      const c = buildCutoffs(scope, "complexity");
      expect(twins.map((t) => nodeSignal(c, t))).toEqual(order.map((v) => (v === 60 ? "red" : null)));
    }
  });

  it("gives no mention to a file the ranking left out, as the treemap's filters do", () => {
    const big = file("big", { complexity: 90, loc: 5000 }, [fn("worst", { complexity: 90 })]);
    const root = folder("r", [folder("bigs", [big]), folder("rest", [file("hot", { complexity: 70, loc: 100 }), ...calm(60)])]);
    // The cutoffs rank only what the treemap draws: here, everything but `big`.
    const drawn = { ...root, children: [root.children[1]] };
    const c = buildCutoffs(drawn, "complexity");
    expect(nodeSignal(c, root.children[1].children[0])).toBe("red");
    expect(nodeSignal(c, big)).toBe(null);
    expect(nodeSignal(c, big.children[0])).toBe(null);
    expect(nodeSignal(c, root.children[0])).toBe(null);
  });
});
