/**
 * The capabilities map as `GET /api/capabilities` serves it (`server/app/services/capabilities/check.py`),
 * and the two things the view derives from it: how well each capability's tests are linked, and the
 * treemap layout. Sizes are allocated LOC: a shared file splits equally among its claimants.
 */
import * as d3 from "d3";

export type CapRef = {
  role: "entry" | "implementation" | "tests";
  path: string;
  exists: boolean;
  class?: string;
  resolves: boolean;
  only?: { name: string; resolved: { line: number; end_line: number; detail: string } | null; candidates: unknown[] }[];
};

export type CapNode = {
  id: string;
  file: string;
  title: string;
  promise: string;
  parent: string | null;
  children: string[];
  state: "built" | "planned";
  tasks: string[];
  docs: string[];
  refs: CapRef[];
  loc: { direct: number; total: number; files: number; shared_files: number };
  tests: { linked: number; resolved: number; unit_lines: number; e2e_lines: number; lines_per_100_loc: number | null };
};

export type CapDiagnostic = { rule: string; severity: "error" | "review" | "warning"; message: string; file?: string; node?: string; path?: string; suggestion?: string };

export type CapMap = {
  status: "checked" | "no-map" | "unavailable";
  reason?: string;
  ok: boolean;
  area_files?: string[];
  nodes: CapNode[];
  roots?: string[];
  diagnostics: CapDiagnostic[];
  loc?: { eligible: number; claimed: number; unclaimed: number; eligible_files: number; claimed_files: number; unclaimed_files: number; claimed_pct: number | null };
  unclaimed?: { path: string; loc: number; new: boolean }[];
};

export async function fetchCapabilities(root: string): Promise<CapMap> {
  const res = await fetch(`/api/capabilities?path=${encodeURIComponent(root)}`);
  if (!res.ok) return { status: "unavailable", reason: `The server answered ${res.status}.`, ok: false, nodes: [], diagnostics: [] };
  return (await res.json()) as CapMap;
}

/**
 * How much test code a capability links, per 100 allocated LOC of its own code. A size of what is
 * linked, not coverage. `group`: the node claims no code of its own.
 */
export type TestLevel = "none" | "thin" | "some" | "solid" | "group";

export const TEST_LEVELS: { id: TestLevel; label: string; hint: string }[] = [
  { id: "solid", label: "25+", hint: "25 or more linked test lines per 100 LOC" },
  { id: "some", label: "5–25", hint: "5 to 25 linked test lines per 100 LOC" },
  { id: "thin", label: "Under 5", hint: "Fewer than 5 linked test lines per 100 LOC" },
  { id: "none", label: "No test", hint: "Claims code but links no test that resolves" },
];

export function testLevel(n: CapNode): TestLevel {
  const ratio = n.tests.lines_per_100_loc;
  if (ratio === null || n.loc.direct <= 0) return "group";
  if (n.tests.resolved === 0) return "none";
  return ratio < 5 ? "thin" : ratio < 25 ? "some" : "solid";
}

/** Fill and edge for each level, from the theme tokens. */
// The `-subtle` tokens are near the page color, too faint to read as a fill across a whole map.
const tint = (token: string, pct: number) => `color-mix(in oklab, var(${token}) ${pct}%, var(--plc-surface))`;
export const LEVEL_STYLE: Record<TestLevel, { bg: string; edge: string }> = {
  solid: { bg: tint("--plc-success", 24), edge: "var(--plc-success)" },
  some: { bg: tint("--plc-accent", 18), edge: "var(--plc-accent)" },
  thin: { bg: tint("--plc-warning", 26), edge: "var(--plc-warning)" },
  none: { bg: tint("--plc-error", 26), edge: "var(--plc-error)" },
  group: { bg: "var(--plc-surface-subtle)", edge: "var(--plc-border-strong)" },
};

export const UNCLAIMED = "__unclaimed";

export type Box = { id: string; own: boolean; x: number; y: number; w: number; h: number; value: number };
export type Layout = { groups: Box[]; tiles: (Box & { group: string })[] };

/**
 * Two levels under `focus` (null: every root area, plus Unclaimed): each child is a group box with
 * a label strip, and its children are tiles. A group's own code is one more tile ("own files"), and
 * a child with no children of its own fills its group as one tile.
 */
export function layout(map: CapMap, focus: string | null, width: number, height: number, label = 18): Layout {
  const byId = new Map(map.nodes.map((n) => [n.id, n]));
  const top = focus ? (byId.get(focus)?.children ?? []) : (map.roots ?? []);
  type Datum = { id: string; own?: boolean; value?: number; children?: Datum[] };
  const group = (id: string): Datum => {
    const n = byId.get(id)!;
    const kids: Datum[] = n.children.map((c) => ({ id: c, value: byId.get(c)!.loc.total }));
    if (n.loc.direct > 0 || !kids.length) kids.push({ id, own: true, value: n.loc.direct });
    return { id, children: kids };
  };
  const groups: Datum[] = top.map(group);
  if (focus) {
    const n = byId.get(focus);
    if (n && n.loc.direct > 0) groups.push({ id: focus, children: [{ id: focus, own: true, value: n.loc.direct }] });
  } else if (map.loc && map.loc.unclaimed > 0) {
    groups.push({ id: UNCLAIMED, children: [{ id: UNCLAIMED, own: true, value: map.loc.unclaimed }] });
  }
  const root = d3
    .hierarchy<Datum>({ id: "", children: groups })
    .sum((d) => (d.children ? 0 : Math.max(0, d.value ?? 0)))
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
  d3
    .treemap<Datum>()
    .size([width, height])
    .tile(d3.treemapSquarify)
    .paddingOuter((d) => (d.depth === 1 ? 1 : 0))
    .paddingTop((d) => (d.depth === 1 ? label : 0))
    .paddingInner((d) => (d.depth === 0 ? 2 : 1))(root);
  const box = (d: d3.HierarchyRectangularNode<Datum>): Box => ({
    id: d.data.id,
    own: !!d.data.own,
    x: d.x0,
    y: d.y0,
    w: Math.max(0, d.x1 - d.x0),
    h: Math.max(0, d.y1 - d.y0),
    value: d.value ?? 0,
  });
  const rect = root as d3.HierarchyRectangularNode<Datum>;
  return {
    groups: (rect.children ?? []).filter((g) => (g.value ?? 0) > 0).map(box),
    tiles: (rect.children ?? []).flatMap((g) => (g.children ?? []).filter((t) => (t.value ?? 0) > 0).map((t) => ({ ...box(t), group: g.data.id }))),
  };
}
