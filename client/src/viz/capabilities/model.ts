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
  /** Whole-file LOC, for code files. */
  loc?: number;
  /** A TS/JS test file's suites and cases in source order (`title` null: built with `${...}`). */
  outline?: { title: string | null; line: number; suite: boolean; depth: number }[];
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

const unavailable = (reason: string): CapMap => ({ status: "unavailable", reason, ok: false, nodes: [], diagnostics: [] });

/** The map, or `unavailable` with the reason: a failed or stalled request never leaves the view loading. */
export async function fetchCapabilities(root: string, timeoutMs = 60_000): Promise<CapMap> {
  try {
    const res = await fetch(`/api/capabilities?path=${encodeURIComponent(root)}`, { signal: AbortSignal.timeout(timeoutMs) });
    if (!res.ok) return unavailable(`the server answered ${res.status}`);
    return (await res.json()) as CapMap;
  } catch (error) {
    return unavailable(error instanceof DOMException && error.name === "TimeoutError" ? "the request timed out" : "the request failed");
  }
}

/**
 * How much test code a capability links, per 100 allocated LOC of its own code. A size of what is
 * linked, not coverage. `group`: the node claims no code of its own.
 */
export type TestLevel = "none" | "thin" | "some" | "solid" | "group";

/** The two levels the map colors: everything else stays neutral, so weak tests stand out. */
export const WEAK_LEVELS: { id: "thin" | "none"; label: string; hint: string }[] = [
  { id: "none", label: "No test", hint: "Claims code but links no test that resolves" },
  { id: "thin", label: "Thin tests", hint: "Fewer than 5 linked test lines per 100 LOC" },
];
export const isWeak = (level: TestLevel) => level === "thin" || level === "none";

export function testLevel(n: CapNode): TestLevel {
  const ratio = n.tests.lines_per_100_loc;
  if (ratio === null || n.loc.direct <= 0) return "group";
  if (n.tests.resolved === 0) return "none";
  return ratio < 5 ? "thin" : ratio < 25 ? "some" : "solid";
}

/** Fill and edge for each level, from the theme tokens. */
// Color only what needs attention: tested capabilities share one calm neutral, and the two weak
// levels get soft amber and red fills. `mark` is the saturated color for small data marks.
const tint = (token: string, pct: number) => `color-mix(in oklab, var(${token}) ${pct}%, var(--plc-surface))`;
export const LEVEL_STYLE: Record<TestLevel, { bg: string; hover: string; mark: string }> = {
  solid: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-success)" },
  some: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-accent)" },
  thin: { bg: tint("--plc-warning", 22), hover: tint("--plc-warning", 32), mark: "var(--plc-warning)" },
  none: { bg: tint("--plc-error", 20), hover: tint("--plc-error", 30), mark: "var(--plc-error)" },
  group: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-on-subtle)" },
};

/** Weak capabilities worth a look, worst first: no test, then the fewest test lines per LOC. Tiny ones (under `minLoc`) are left out. */
export function weakest(map: CapMap, minLoc = 150): CapNode[] {
  return map.nodes
    .filter((n) => isWeak(testLevel(n)) && n.loc.direct >= minLoc)
    .sort((a, b) => {
      const na = testLevel(a) === "none" ? 0 : 1;
      const nb = testLevel(b) === "none" ? 0 : 1;
      return na - nb || (a.tests.lines_per_100_loc ?? 0) - (b.tests.lines_per_100_loc ?? 0) || b.loc.direct - a.loc.direct;
    });
}

/** The folder an unclaimed file is grouped under: two levels deep, three under `src/`. */
export function unclaimedFolder(path: string): string {
  const parts = path.split("/").slice(0, -1);
  const depth = parts.includes("src") ? Math.min(parts.indexOf("src") + 2, parts.length) : Math.min(2, parts.length);
  return parts.slice(0, depth).join("/") || "(repo root)";
}

export function unclaimedGroups(map: CapMap): { folder: string; loc: number; files: { path: string; loc: number }[] }[] {
  const groups = new Map<string, { folder: string; loc: number; files: { path: string; loc: number }[] }>();
  for (const u of map.unclaimed ?? []) {
    const folder = unclaimedFolder(u.path);
    const g = groups.get(folder) ?? { folder, loc: 0, files: [] };
    g.loc += u.loc;
    g.files.push(u);
    groups.set(folder, g);
  }
  return [...groups.values()].sort((a, b) => b.loc - a.loc);
}

/** A capability matches a search when its title, promise, ID or any of its file paths contains the text. */
export function matches(n: CapNode, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [n.title, n.promise, n.id, ...n.refs.map((r) => r.path)].some((s) => s.toLowerCase().includes(q));
}

export const UNCLAIMED = "__unclaimed";

/** `file`: a tile for one code file of a leaf capability (`id` is the capability). */
export type Box = { id: string; own: boolean; file?: string; x: number; y: number; w: number; h: number; value: number };
export type Layout = { groups: Box[]; tiles: (Box & { group: string })[] };

/**
 * Two levels under `focus` (null: every root area, plus Unclaimed): each child is a group box with
 * a label strip, and its children are tiles. A group's own code is one more tile ("own files"). A
 * leaf capability's tiles are its code files, so a level down never repeats the label above it.
 * File tiles split the capability's allocated LOC in proportion to whole-file LOC, so sizes add up.
 * Zoomed into a leaf, the leaf is the one group.
 */
export function layout(map: CapMap, focus: string | null, width: number, height: number, label = 18): Layout {
  const byId = new Map(map.nodes.map((n) => [n.id, n]));
  const zoomed = focus ? byId.get(focus) : undefined;
  const leafFocus = !!zoomed && !zoomed.children.length;
  const top = zoomed ? (leafFocus ? [zoomed.id] : zoomed.children) : (map.roots ?? []);
  type Datum = { id: string; own?: boolean; file?: string; value?: number; children?: Datum[] };
  const files = (n: CapNode): Datum[] => {
    const code = [...new Map(n.refs.filter((r) => r.role !== "tests" && (r.loc ?? 0) > 0).map((r) => [r.path, r.loc!])).entries()];
    const sum = code.reduce((s, [, loc]) => s + loc, 0);
    return code.map(([path, loc]) => ({ id: n.id, own: true, file: path, value: (loc / sum) * n.loc.direct }));
  };
  const group = (id: string): Datum => {
    const n = byId.get(id)!;
    const kids: Datum[] = n.children.map((c) => ({ id: c, value: byId.get(c)!.loc.total }));
    const own = !kids.length ? files(n) : [];
    if (own.length) kids.push(...own);
    else if (n.loc.direct > 0 || !kids.length) kids.push({ id, own: true, value: n.loc.direct });
    return { id, children: kids };
  };
  const groups: Datum[] = top.map(group);
  if (zoomed && !leafFocus) {
    if (zoomed.loc.direct > 0) groups.push({ id: zoomed.id, children: [{ id: zoomed.id, own: true, value: zoomed.loc.direct }] });
  } else if (!zoomed && map.loc && map.loc.unclaimed > 0) {
    // Unclaimed code by folder, so its box says where the unmapped code lives.
    const folders = unclaimedGroups(map).map((g) => ({ id: `${UNCLAIMED}:${g.folder}`, own: true, value: g.loc }));
    groups.push({ id: UNCLAIMED, children: folders.length ? folders : [{ id: UNCLAIMED, own: true, value: map.loc.unclaimed }] });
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
    file: d.data.file,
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
