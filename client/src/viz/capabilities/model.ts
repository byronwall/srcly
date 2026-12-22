/**
 * The capabilities map as `GET /api/capabilities` serves it (`server/app/services/capabilities/check.py`),
 * and the two things the view derives from it: how well each capability's tests are linked, and the
 * treemap layout. Sizes are allocated LOC: a shared file splits equally among its claimants.
 */
import * as d3 from "d3";
import type { QuadrantPreset } from "../scatter/quadrants";

export type CapRef = {
  role: "entry" | "implementation" | "tests";
  path: string;
  exists: boolean;
  class?: string;
  resolves: boolean;
  only?: { name: string; resolved: { line: number; end_line: number; detail: string } | null; candidates: unknown[] }[];
  /** Whole-file measures, for eligible code files only (a ref with `loc` is eligible code). Null: not measured. */
  loc?: number;
  complexity?: number | null;
  functions?: number | null;
  files?: number;
  /** The first sentence of the file's own docstring or leading comment; absent when it states none. */
  description?: string;
  /** An agent-written summary (`srcly describe`), only where the file states no description. `stale`: the file changed since. */
  summary?: { text: string; generated: true; stale: boolean };
  /** A TS/JS test file's suites and cases in source order (`title` null: built with `${...}`). */
  outline?: { title: string | null; line: number; suite: boolean; depth: number }[];
};

export type CapNode = {
  id: string;
  file: string;
  title: string;
  promise: string;
  /** How it works: steps, data, interaction. The promise stays the contract. */
  how: string | null;
  parent: string | null;
  /** Authored place among its siblings; the layout follows it only when every sibling has a distinct one. */
  order?: number | null;
  children: string[];
  state: "built" | "planned" | "untested";
  /** Why a `state: untested` node has no tests; null otherwise. */
  reason?: string | null;
  tasks: string[];
  docs: string[];
  refs: CapRef[];
  /** `layers` (rolled-up LOC per `[layers]` rule) and `unlayered` add up to `total`; absent without rules. */
  loc: { direct: number; total: number; files: number; shared_files: number; layers?: Record<string, number>; unlayered?: number };
  /** Each measure's allocated size: `direct` (its own files) and `total` (with its children). */
  measures?: Record<Measure, { direct: number; total: number }>;
  /** Authored labels for derived edges: other capability ID → a sentence of data flow. */
  uses?: Record<string, string>;
  tests: {
    linked: number;
    resolved: number;
    unit_lines: number;
    e2e_lines: number;
    lines_per_100_loc: number | null;
    /** Each ancestor's `scope: subtree` test that proves this node too; not in `lines_per_100_loc`. */
    inherited_from?: { node: string; path: string; resolves: boolean }[];
    inherited_lines?: number;
  };
  /** Map-quality warnings on this node (a shared file counts once for each owner), and their rules. */
  quality?: { issues: number; rules: string[] };
  /** The node's own claimed code files, and how many state what they do. */
  descriptions?: { files: number; described: number; summarized?: number; stale?: number };
};

/** A guide (`docs/capabilities/guides/<id>.yaml`): one subsystem walked in order. It owns no coverage. */
export type CapGuide = {
  id: string;
  file: string;
  title: string;
  intro: string;
  sections: {
    title: string;
    text: string;
    capabilities: { id: string; resolves: boolean }[];
    code: (Pick<CapRef, "path" | "exists" | "resolves" | "only" | "description"> & { claimants: string[]; outside?: boolean })[];
    /** The capabilities the section shows, in order: its IDs, then those that claim its code. */
    nodes: string[];
  }[];
};

export type CapDiagnostic = { rule: string; severity: "error" | "review" | "warning"; message: string; file?: string; node?: string; path?: string; suggestion?: string };

export type CapMap = {
  status: "checked" | "no-map" | "unavailable";
  /** The repo root the map was read from. */
  root?: string;
  reason?: string;
  ok: boolean;
  area_files?: string[];
  nodes: CapNode[];
  roots?: string[];
  diagnostics: CapDiagnostic[];
  /** With no map (`no-map`), the server sends only `eligible` and `eligible_files`: the size of the mapping job. */
  loc?: { eligible: number; claimed: number; unclaimed: number; eligible_files: number; claimed_files: number; unclaimed_files: number; claimed_pct: number | null };
  unclaimed?: ({ path: string; loc: number; new: boolean } & Partial<Record<Exclude<Measure, "loc">, number | null>>)[];
  guides?: CapGuide[];
  /** Each measure's totals: `unclaimed` + the roots' totals = `eligible`. */
  measures?: Record<Measure, { eligible: number; claimed: number; unclaimed: number; unmeasured_files: number }>;
  /** Up to 10 map-quality warnings in the order the text check lists them, each with the LOC behind it. */
  next_fixes?: (CapDiagnostic & { loc: number })[];
  /** The `[layers]` rules from `srcly.toml`, in file order; null without any. */
  layers?: { name: string; globs: string[] }[] | null;
  /** `srcly.toml` problems, such as a `[classes]` name that is not a class. */
  config_errors?: string[];
};

/** What a box's area is: allocated LOC (default), summed cyclomatic complexity, functions, or files. */
export type Measure = "loc" | "complexity" | "functions" | "files";
export const MEASURES: { id: Measure; label: string; unit: string; hint: string }[] = [
  { id: "loc", label: "LOC", unit: "LOC", hint: "Lines of code" },
  { id: "complexity", label: "Complexity", unit: "CCN", hint: "Summed cyclomatic complexity of the functions" },
  { id: "functions", label: "Functions", unit: "fns", hint: "Functions, methods and components" },
  { id: "files", label: "Files", unit: "files", hint: "Code files; a shared file counts 1/k for each of its k claimants" },
];

/** A capability's allocated size by a measure; a server without measures has LOC only. */
export const sized = (n: CapNode, m: Measure, part: "direct" | "total"): number => n.measures?.[m]?.[part] ?? (m === "loc" ? n.loc[part] : 0);
/** A code file's whole-file value by a measure (`files` is 1); 0 when it is not eligible code or not measured. */
export const fileSize = (r: { loc?: number } & Partial<Record<Measure, number | null>>, m: Measure): number => (r.loc === undefined ? 0 : m === "files" ? 1 : (r[m] ?? 0));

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

/** Whether the repo has a map at all: a quick answer that reads no scan. True when unknown. */
export async function hasMap(root: string): Promise<boolean> {
  try {
    const res = await fetch(`/api/capabilities/present?path=${encodeURIComponent(root)}`);
    return !res.ok || (await res.json()).map !== false;
  } catch {
    return true;
  }
}

/**
 * How much test code a capability links, per 100 allocated LOC of its own code. A size of what is
 * linked, not coverage. `group`: the node claims no code of its own. `untested`: `state: untested`,
 * no tests on purpose. `inherited`: no test of its own, but an ancestor's `scope: subtree` test proves it.
 */
export type TestLevel = "none" | "thin" | "some" | "solid" | "group" | "untested" | "inherited";

/** The two levels the map colors: everything else stays neutral, so weak tests stand out. */
export const WEAK_LEVELS: { id: "thin" | "none"; label: string; short: string; hint: string }[] = [
  { id: "none", label: "No test", short: "none", hint: "Claims code but links no test that resolves" },
  { id: "thin", label: "Thin tests", short: "thin", hint: "Fewer than 5 linked test lines per 100 LOC" },
];
export const isWeak = (level: TestLevel) => level === "thin" || level === "none";

export function testLevel(n: CapNode): TestLevel {
  const ratio = n.tests.lines_per_100_loc;
  if (ratio === null || n.loc.direct <= 0) return "group";
  if (n.state === "untested") return "untested";
  if (n.tests.resolved === 0) return n.tests.inherited_from?.some((t) => t.resolves) ? "inherited" : "none";
  return ratio < 5 ? "thin" : ratio < 25 ? "some" : "solid";
}

/** Fill and edge for each level, from the theme tokens. */
// Color only what needs attention: a capability with no test is the one red; every other level,
// thin included, is neutral and says its level in text. `mark` is the color for small data marks.
const tint = (token: string, pct: number) => `color-mix(in oklab, var(${token}) ${pct}%, var(--plc-surface))`;
export const LEVEL_STYLE: Record<TestLevel, { bg: string; hover: string; mark: string }> = {
  solid: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-on-subtle)" },
  some: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-on-subtle)" },
  thin: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-on-muted)" },
  none: { bg: tint("--plc-error", 20), hover: tint("--plc-error", 30), mark: "var(--plc-error)" },
  group: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-on-subtle)" },
  // Stated on purpose: a quiet grey, never the weak colors.
  untested: { bg: tint("--plc-on-surface", 7), hover: tint("--plc-on-surface", 12), mark: "var(--plc-on-muted)" },
  inherited: { bg: "var(--plc-surface)", hover: tint("--plc-on-surface", 5), mark: "var(--plc-on-subtle)" },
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

/** Unclaimed files by folder, largest first; `size` is the folder's total by `measure`. */
export function unclaimedGroups(map: CapMap, measure: Measure = "loc"): { folder: string; loc: number; size: number; files: { path: string; loc: number }[] }[] {
  const groups = new Map<string, { folder: string; loc: number; size: number; files: { path: string; loc: number }[] }>();
  for (const u of map.unclaimed ?? []) {
    const folder = unclaimedFolder(u.path);
    const g = groups.get(folder) ?? { folder, loc: 0, size: 0, files: [] };
    g.loc += u.loc;
    g.size += fileSize(u, measure);
    g.files.push(u);
    groups.set(folder, g);
  }
  return [...groups.values()].sort((a, b) => b.size - a.size);
}

/** A capability matches a search when its title, promise, ID or any of its file paths contains the text. */
export function matches(n: CapNode, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [n.title, n.promise, n.id, ...n.refs.map((r) => r.path)].some((s) => s.toLowerCase().includes(q));
}

export const UNCLAIMED = "__unclaimed";

/**
 * `file`: a tile for one code file of a capability (`id` is the capability). `own` on a group: the zoomed area's own files.
 * `rank`: 1-based place in an authored order (`order:` on every sibling), absent when the siblings are sorted by size.
 */
export type Box = { id: string; own: boolean; file?: string; decl?: Decl; rank?: number; x: number; y: number; w: number; h: number; value: number };
/** One declaration an `only:` claim names: a tile of its own, sized by its lines. `rest`: the file's share its named declarations leave over. */
export type Decl = { name: string; line: number; lines: number; rest?: boolean };

/**
 * The declarations a capability claims in a file through `only:`, merged over its entry and
 * implementation refs; null when any ref claims the whole file (or none of the names resolves).
 */
export function claimedDecls(n: CapNode, path: string): Decl[] | null {
  const refs = n.refs.filter((r) => r.role !== "tests" && r.path === path);
  if (!refs.length || refs.some((r) => !r.only)) return null;
  const out = new Map<string, Decl>();
  for (const r of refs) for (const a of r.only ?? []) if (a.resolved) out.set(a.name, { name: a.name, line: a.resolved.line, lines: a.resolved.end_line - a.resolved.line + 1 });
  return out.size ? [...out.values()] : null;
}

/** The siblings in their authored order when every one has a distinct `order:`, else null (sort by size). */
export function authoredOrder(ids: string[], byId: Map<string, CapNode>): string[] | null {
  const orders = ids.map((id) => byId.get(id)?.order);
  if (ids.length < 2 || orders.some((o) => typeof o !== "number") || new Set(orders).size !== ids.length) return null;
  return [...ids].sort((a, b) => byId.get(a)!.order! - byId.get(b)!.order!);
}
/** `inner`: outlines of a tile's own children (a third level, unlabeled), keyed to the tile by `group`. */
export type Layout = { groups: Box[]; tiles: (Box & { group: string })[]; inner: (Box & { group: string })[] };
/** Room a tile keeps for its title and number above its children's outlines, and the least room they need. */
export const INNER_TOP = 36;
const INNER_MIN = { w: 60, h: 34 };

/**
 * Two levels under `focus` (null: every root area, plus Unclaimed): each child is a group box with
 * a label strip, and its children are tiles. Beside child capabilities, a group's own code is one
 * more tile ("own files"). A leaf capability's tiles are its code files, so a level down never
 * repeats the label above it, and the zoomed area's own files get a box of file tiles too.
 * File tiles split the capability's allocated size in proportion to each file's whole-file value, so
 * sizes add up. `measure` picks what a box's area is (allocated LOC by default).
 * Zoomed into a leaf, the leaf is the one group. Siblings that all have a distinct `order:` keep that
 * order, laid out by binary splits; the own-files tile and Unclaimed come after them.
 */
export function layout(map: CapMap, focus: string | null, width: number, height: number, label = 18, measure: Measure = "loc"): Layout {
  const byId = new Map(map.nodes.map((n) => [n.id, n]));
  const zoomed = focus ? byId.get(focus) : undefined;
  const leafFocus = !!zoomed && !zoomed.children.length;
  const top = zoomed ? (leafFocus ? [zoomed.id] : zoomed.children) : (map.roots ?? []);
  type Datum = { id: string; own?: boolean; file?: string; decl?: Decl; value?: number; rank?: number; ordered?: boolean; children?: Datum[] };
  /** Capability data for `ids`, ranked when the siblings carry an authored order. */
  const caps = (ids: string[], value: (id: string) => Datum): { kids: Datum[]; ordered: boolean } => {
    const order = authoredOrder(ids, byId);
    return { kids: (order ?? ids).map((id, i) => ({ ...value(id), rank: order ? i + 1 : undefined })), ordered: !!order };
  };
  const direct = (n: CapNode) => sized(n, measure, "direct");
  const files = (n: CapNode): Datum[] => {
    const code = [...new Map(n.refs.filter((r) => r.role !== "tests" && fileSize(r, measure) > 0).map((r) => [r.path, fileSize(r, measure)])).entries()];
    const sum = code.reduce((s, [, v]) => s + v, 0);
    // A file claimed through `only:` splits into its declarations, each its own lines' worth of the file
    // by the measure; what they leave of the capability's share of the file is one "rest" tile, so sizes add up.
    return code.flatMap(([path, v]): Datum[] => {
      const share = (v / sum) * direct(n);
      const decls = claimedDecls(n, path);
      const loc = n.refs.find((r) => r.path === path)?.loc ?? 0;
      if (!decls || !loc) return [{ id: n.id, own: true, file: path, value: share }];
      const named = decls.reduce((s, d) => s + d.lines, 0);
      const scale = Math.min(v / loc, share / named); // never more than the share
      const tiles: Datum[] = decls.map((d) => ({ id: n.id, own: true, file: path, decl: d, value: d.lines * scale }));
      const rest = share - named * scale;
      if (rest > 1e-9) tiles.push({ id: n.id, own: true, file: path, decl: { name: "", line: 1, lines: 0, rest: true }, value: rest });
      return tiles;
    });
  };
  const group = (id: string): Datum => {
    const n = byId.get(id)!;
    const { kids, ordered } = caps(n.children, (c) => ({ id: c, value: sized(byId.get(c)!, measure, "total") }));
    const own = !kids.length ? files(n) : [];
    if (own.length) kids.push(...own);
    else if (direct(n) > 0 || !kids.length) kids.push({ id, own: true, value: direct(n) });
    return { id, children: kids, ordered };
  };
  const { kids: groups, ordered } = leafFocus ? { kids: [group(zoomed!.id)], ordered: false } : caps(top, group);
  if (zoomed && !leafFocus) {
    // The zoomed area's own files get a box of file tiles like its children's, not one lump.
    if (direct(zoomed) > 0) {
      const own = files(zoomed);
      groups.push({ id: zoomed.id, own: true, children: own.length ? own : [{ id: zoomed.id, own: true, value: direct(zoomed) }] });
    }
  } else if (!zoomed) {
    // Unclaimed code by folder, so its box says where the unmapped code lives.
    const unclaimed = map.measures?.[measure]?.unclaimed ?? (measure === "loc" ? (map.loc?.unclaimed ?? 0) : 0);
    if (unclaimed > 0) {
      const folders = unclaimedGroups(map, measure).map((g) => ({ id: `${UNCLAIMED}:${g.folder}`, own: true, value: g.size }));
      groups.push({ id: UNCLAIMED, children: folders.some((f) => f.value > 0) ? folders : [{ id: UNCLAIMED, own: true, value: unclaimed }] });
    }
  }
  const root = d3
    .hierarchy<Datum>({ id: "", children: groups, ordered })
    .sum((d) => (d.children ? 0 : Math.max(0, d.value ?? 0)))
    // Authored order first, then whatever has none (own files, Unclaimed) by size.
    .sort((a, b) => (a.parent?.data.ordered ? (a.data.rank ?? Infinity) - (b.data.rank ?? Infinity) || 0 : 0) || (b.value ?? 0) - (a.value ?? 0));
  d3
    .treemap<Datum>()
    .size([width, height])
    // An ordered set uses binary splits, which keep input order with fewer slivers than in-order squarify.
    .tile((node, x0, y0, x1, y1) => (node.data.ordered ? d3.treemapBinary : d3.treemapSquarify)(node, x0, y0, x1, y1))
    .paddingOuter((d) => (d.depth === 1 ? 1 : 0))
    .paddingTop((d) => (d.depth === 1 ? label : 0))
    .paddingInner((d) => (d.depth === 0 ? 2 : 1))(root);
  const box = (d: d3.HierarchyRectangularNode<Datum>): Box => ({
    id: d.data.id,
    own: !!d.data.own,
    file: d.data.file,
    decl: d.data.decl,
    rank: d.data.rank,
    x: d.x0,
    y: d.y0,
    w: Math.max(0, d.x1 - d.x0),
    h: Math.max(0, d.y1 - d.y0),
    value: d.value ?? 0,
  });
  const rect = root as d3.HierarchyRectangularNode<Datum>;
  const tiles = (rect.children ?? []).flatMap((g) => (g.children ?? []).filter((t) => (t.value ?? 0) > 0).map((t) => ({ ...box(t), group: g.data.id })));
  // A tile that is a parent shows what it is made of: its children, and its own files as one more box,
  // sized by the same measure, below its title. Too small to hold them, it keeps only the badge the view draws.
  const inner = tiles.flatMap((t) => {
    const n = byId.get(t.id);
    if (t.file || t.own || !n?.children.length || t.w < INNER_MIN.w || t.h - INNER_TOP < INNER_MIN.h) return [];
    const { kids, ordered } = caps(n.children, (c) => ({ id: c, value: sized(byId.get(c)!, measure, "total") }));
    if (direct(n) > 0) kids.push({ id: n.id, own: true, value: direct(n) });
    const sub = d3
      .hierarchy<Datum>({ id: n.id, children: kids, ordered })
      .sum((d) => (d.children ? 0 : Math.max(0, d.value ?? 0)))
      .sort((a, b) => (ordered ? (a.data.rank ?? Infinity) - (b.data.rank ?? Infinity) || 0 : 0) || (b.value ?? 0) - (a.value ?? 0));
    d3
      .treemap<Datum>()
      .size([t.w - 8, t.h - INNER_TOP - 4])
      .tile(ordered ? d3.treemapBinary : d3.treemapSquarify)
      .paddingInner(2)(sub);
    return ((sub as d3.HierarchyRectangularNode<Datum>).children ?? [])
      .filter((c) => (c.value ?? 0) > 0)
      .map((c) => ({ ...box(c), x: t.x + 4 + c.x0, y: t.y + INNER_TOP + c.y0, group: t.id }));
  });
  return { groups: (rect.children ?? []).filter((g) => (g.value ?? 0) > 0).map(box), tiles, inner };
}

// --- Identifier claims ----------------------------------------------------------------------

/** A file's declarations an `only:` can name, with the capabilities that claim each one (`GET /api/capabilities/declarations`). */
export type FileDecls = {
  path: string;
  loc: number;
  /** Capabilities that claim the whole file. */
  whole_file: string[];
  declarations: { name: string; line: number; end_line: number; detail: string; claimed_by: string[] }[];
};

async function answer<T>(res: Response): Promise<T> {
  if (res.ok) return (await res.json()) as T;
  const body = (await res.json().catch(() => null)) as { detail?: string } | null;
  throw new Error(body?.detail ?? `the server answered ${res.status}`);
}

export async function fetchDecls(root: string, file: string): Promise<FileDecls> {
  return answer(await fetch(`/api/capabilities/declarations?${new URLSearchParams({ path: root, file })}`));
}

/** Writes `names` into the capability's `only:` list for `file`; resolves to the CLI's summary. */
export async function claimNames(root: string, id: string, file: string, names: string[]): Promise<string> {
  const res = await fetch("/api/capabilities/claim", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ path: root, id, file, names }) });
  return (await answer<{ message: string }>(res)).message;
}

// --- Color by -------------------------------------------------------------------------------

/** What the map's color answers. Weak tests is the default; Changed since needs Git. */
export type Lens = "weak" | "changed" | "blast" | "together" | "risk" | "quality" | "layer" | "owner";

/** A count with its unit: "19 weak", "1 partner", "3 partners". */
export const counted = (n: number, unit: string) => `${n} ${n === 1 && unit.endsWith("s") ? unit.slice(0, -1) : unit}`;
const caps = (n: number) => `${n} ${n === 1 ? "capability" : "capabilities"}`;
/**
 * The lens switch. Each count names what it counts ("19 weak", never a bare "19" that reads as
 * "19 tests") and `says` is the same count as a sentence. `shows` defines a colored tile without a
 * count (a thunk: the thresholds are defined further down), and `use` says what to do next.
 */
export const LENSES: { id: Lens; label: string; short: string; unit: string; shows: () => string; use: string; says: (n: number) => string }[] = [
  { id: "weak", label: "Tests", short: "Tests", unit: "weak", shows: () => "No linked test, or under 5 test lines per 100 LOC.", use: "Start with the large tiles.", says: (n) => `${caps(n)} with weak tests: no linked test, or under 5 test lines per 100 LOC` },
  { id: "changed", label: "Changes", short: "Changes", unit: "changed", shows: () => "How much of each capability's code changed since the base.", use: "Pick the base beside the lens.", says: (n) => `${caps(n)} with changed code since the base` },
  { id: "blast", label: "Blast radius", short: "Blast", unit: "wide", shows: () => `Imported by ${WIDE} or more other capabilities.`, use: "A change there reaches far. Pick one of its files to count only that file's importers.", says: (n) => `${caps(n)} imported by ${WIDE} or more other capabilities` },
  { id: "risk", label: "Risk", short: "Risk", unit: "risky", shows: () => `A function at CCN ${RISK.elevated.ccn}+, or ${RISK.elevated.perK}+ findings per 1,000 LOC.`, use: "Good refactor targets.", says: (n) => `${caps(n)} with a function at CCN ${RISK.elevated.ccn}+ or ${RISK.elevated.perK}+ findings per 1,000 LOC` },
  { id: "together", label: "Changes with", short: "With", unit: "partners", shows: () => "Changes in the same commits as the selected capability.", use: "Select a capability first. It finds coupling that imports do not show.", says: (n) => `${caps(n)} often or sometimes change in the same commit as the selection` },
  { id: "owner", label: "Ownership", short: "Owners", unit: "concentrated", shows: () => `One author made ${OWNER.most * 100}%+ of the changed lines in the window.`, use: "These depend on one person.", says: (n) => `${caps(n)} where one author made ${OWNER.most * 100}% or more of the changed lines in the window` },
  { id: "layer", label: "Layer", short: "Layer", unit: "mixed", shows: () => "Each capability in the color of its largest layer ([layers] in srcly.toml).", use: "Select a mixed one to see its layers by LOC.", says: (n) => `${caps(n)} with code in more than one layer; each is colored by its largest layer` },
  { id: "quality", label: "Map quality", short: "Quality", unit: "to fix", shows: () => "Map warnings: borrowed tests, oversized leaves, shared files or long promises.", use: "Fix these first, so the other lenses count the right code.", says: (n) => `${caps(n)} with map-quality warnings: borrowed tests, oversized leaves, shared files or long promises` },
];

/** The lens picker's groups: each lens answers one question about the code. */
export const LENS_GROUPS: { title: string; lenses: Lens[] }[] = [
  { title: "Where is it weak?", lenses: ["weak", "risk"] },
  { title: "How is it built?", lenses: ["layer", "blast"] },
  { title: "How does it change?", lenses: ["changed", "together", "owner"] },
  { title: "Is the map right?", lenses: ["quality"] },
];

/**
 * A lens that scores capabilities from a server input (Blast radius and the ones after it): each
 * marked capability's level, a 0–1 strength that deepens its fill, and the short flag on its tile.
 * A capability not in the map stays neutral; one in `na` has no data, named by its reason.
 */
/** `hue`: a lens whose levels are categories (Layer) colors each level its own hue. */
export type Score = { level: string; strength: number; flag: string; value: number; hue?: string };
export type Scored = { scores: Map<string, Score>; na: Record<string, string> };
export type LevelDef = { id: string; label: string; short: string; hint: string; mark: string };

/** One hue per lens: a fill that deepens with the strength, and the saturated mark for dots and bars. */
export function hueFill(token: string, strength: number): { bg: string; hover: string; mark: string } {
  const pct = 9 + 31 * Math.min(1, Math.max(0, strength));
  return { bg: tint(token, pct), hover: tint(token, pct + 8), mark: `var(${token})` };
}

// --- Blast radius: how many other capabilities import this one's code.

export const BLAST_HUE = "--plc-chart-2";
/** From this many importers a capability is wide; from WIDEST, widest. Under WIDE stays neutral. */
export const WIDE = 10;
export const WIDEST = 25;
export const BLAST_LEVELS: LevelDef[] = [
  { id: "widest", label: "Widest", short: "widest", hint: `Imported by ${WIDEST} or more other capabilities`, mark: `var(${BLAST_HUE})` },
  { id: "wide", label: "Wide", short: "wide", hint: `Imported by ${WIDE} to ${WIDEST - 1} other capabilities`, mark: `color-mix(in oklab, var(${BLAST_HUE}) 55%, var(--plc-surface))` },
];

/**
 * Distinct importing capabilities per capability: `counts` for every one (0 included, the one count the
 * rail and the panel both read), `scores` for the wide ones. `na` ones get no score.
 */
export function blastRadius(map: CapMap, edges: CapEdge[], na: Record<string, string>): Scored & { counts: Map<string, number> } {
  const importers = new Map<string, Set<string>>();
  for (const e of edges) importers.set(e.to, (importers.get(e.to) ?? new Set()).add(e.from));
  const scores = new Map<string, Score>();
  const counts = new Map<string, number>();
  for (const n of map.nodes) {
    const count = importers.get(n.id)?.size ?? 0;
    counts.set(n.id, count);
    if (count < WIDE || na[n.id]) continue;
    scores.set(n.id, { level: count >= WIDEST ? "widest" : "wide", strength: Math.min(1, count / 40), flag: `${count} use it`, value: count });
  }
  return { scores, counts, na };
}

/** One file's reach: the capabilities that claim an importer of it (each with those files), and the unclaimed code that imports it. */
export type FileReach = { caps: { id: string; files: string[] }[]; loose: string[] };

/**
 * Who imports `file`, by capability, for the Blast lens on a selected file. A capability that imports
 * it through another of its own files counts too. Importers that are neither claimed code nor
 * unclaimed code (tests) are left out. Null when the import graph does not read the file.
 */
export function fileReach(map: CapMap, importers: Record<string, string[]>, file: string): FileReach | null {
  const from = importers[file];
  if (!from) return null;
  const set = new Set(from);
  const caps = map.nodes
    .map((n) => ({ id: n.id, files: [...new Set(n.refs.filter((r) => r.role !== "tests" && r.class !== "test" && r.exists && set.has(r.path)).map((r) => r.path))] }))
    .filter((c) => c.files.length)
    .sort((a, b) => b.files.length - a.files.length);
  const unclaimed = new Set((map.unclaimed ?? []).map((u) => u.path));
  return { caps, loose: from.filter((p) => unclaimed.has(p)) };
}

export type ChangedFiles =
  | { status: "ok"; base: { ref: string; label: string; sha: string; subject: string }; head: string | null; files: Record<string, [number, number]> }
  | { status: "unavailable"; reason: string };

/** Lines changed per file since a base (`pr`: the merge base with the default branch, `week`, or a ref). */
export async function fetchChanged(root: string, base: string, head: string | null): Promise<ChangedFiles> {
  const q = new URLSearchParams({ path: root, base });
  if (head) q.set("head", head);
  try {
    const res = await fetch(`/api/capabilities/changed?${q}`, { signal: AbortSignal.timeout(30_000) });
    if (!res.ok) return { status: "unavailable", reason: `the server answered ${res.status}` };
    return (await res.json()) as ChangedFiles;
  } catch {
    return { status: "unavailable", reason: "the request failed" };
  }
}

export type ChangeLevel = "rewritten" | "touched";
export type Change = { share: number; lines: number; files: { path: string; added: number; deleted: number; loc: number }[] };
/** At or above this share of its code, a capability reads as rewritten rather than touched. */
export const REWRITTEN = 0.1;
export const changeLevel = (share: number): ChangeLevel => (share >= REWRITTEN ? "rewritten" : "touched");
/** A file's changed share: changed lines over its LOC, at most all of it. */
export const fileShare = (added: number, deleted: number, loc: number) => Math.min(1, (added + deleted) / Math.max(1, loc));

/**
 * The share of each capability's allocated code that changed. A shared file counts toward each
 * claimant by its allocated part, as the map's sizes do. A capability with no changed file is left
 * out (neutral), never given a 0.
 */
export function changedShares(map: CapMap, files: Record<string, [number, number]>): Map<string, Change> {
  const code = (n: CapNode) => new Map(n.refs.filter((r) => r.role !== "tests" && r.loc != null).map((r) => [r.path, r.loc!]));
  const claimants = new Map<string, number>();
  for (const n of map.nodes) for (const p of code(n).keys()) claimants.set(p, (claimants.get(p) ?? 0) + 1);
  const out = new Map<string, Change>();
  for (const n of map.nodes) {
    const own = code(n);
    const hit = [...own].filter(([p]) => files[p]);
    if (!hit.length) continue;
    const alloc = (p: string, loc: number) => loc / (claimants.get(p) ?? 1);
    const total = [...own].reduce((s, [p, loc]) => s + alloc(p, loc), 0);
    const share = total ? hit.reduce((s, [p, loc]) => s + fileShare(files[p][0], files[p][1], loc) * alloc(p, loc), 0) / total : 0;
    const list = hit.map(([path, loc]) => ({ path, added: files[path][0], deleted: files[path][1], loc })).sort((a, b) => b.added + b.deleted - (a.added + a.deleted));
    out.set(n.id, { share, lines: list.reduce((s, f) => s + f.added + f.deleted, 0), files: list });
  }
  return out;
}

export const CHANGE_LEVELS: { id: ChangeLevel; label: string; short: string; hint: string }[] = [
  { id: "rewritten", label: "Rewritten", short: "rewritten", hint: `${REWRITTEN * 100}% or more of its code changed` },
  { id: "touched", label: "Touched", short: "touched", hint: `Under ${REWRITTEN * 100}% of its code changed` },
];

/**
 * Changes are violet, a hue nothing else on the map uses: blue is selection and search, amber and red
 * are weak tests. The fill deepens with the share changed (continuous up to 50%), so a rewrite reads
 * stronger than a touch without reading a number; the two levels are for the legend and its filter.
 */
const CHANGE_HUE = "--plc-chart-6";
export function changeFill(share: number): { bg: string; hover: string; mark: string } {
  const pct = 9 + 31 * Math.min(1, share / 0.5);
  return { bg: tint(CHANGE_HUE, pct), hover: tint(CHANGE_HUE, pct + 8), mark: `var(${CHANGE_HUE})` };
}
export const CHANGE_STYLE: Record<ChangeLevel, { bg: string; hover: string; mark: string }> = {
  rewritten: { ...changeFill(0.3), mark: `var(${CHANGE_HUE})` },
  touched: { ...changeFill(0.02), mark: `color-mix(in oklab, var(${CHANGE_HUE}) 55%, var(--plc-surface))` },
};

/** The changed share of each unclaimed folder, so changes outside the map still show on it. */
export function unclaimedChanges(map: CapMap, files: Record<string, [number, number]>): Map<string, number> {
  const out = new Map<string, number>();
  for (const g of unclaimedGroups(map)) {
    const changed = g.files.reduce((s, f) => s + (files[f.path] ? fileShare(files[f.path][0], files[f.path][1], f.loc) * f.loc : 0), 0);
    if (changed > 0) out.set(g.folder, changed / Math.max(1, g.loc));
  }
  return out;
}

// --- Edges --------------------------------------------------------------------------------------

/** `from` imports `to`: `imports` distinct file → file imports, `files` the first few as evidence. */
export type CapEdge = { from: string; to: string; imports: number; files: [string, string][] };
export type CapEdges =
  | { status: "ok"; edges: CapEdge[]; /** Each claimed code file the graph reads → the files that import it. */ importers: Record<string, string[]>; na: Record<string, string> }
  | { status: "unavailable"; reason: string };

/** Capability edges from the import graph. The first read builds the graph (seconds on a big repo); the server caches it. */
export async function fetchEdges(root: string): Promise<CapEdges> {
  try {
    const res = await fetch(`/api/capabilities/edges?${new URLSearchParams({ path: root })}`, { signal: AbortSignal.timeout(120_000) });
    if (!res.ok) return { status: "unavailable", reason: `the server answered ${res.status}` };
    return (await res.json()) as CapEdges;
  } catch {
    return { status: "unavailable", reason: "the request failed" };
  }
}

/** Each capability's edges both ways, strongest first. */
export function edgeIndex(edges: CapEdge[]): { uses: Map<string, CapEdge[]>; usedBy: Map<string, CapEdge[]> } {
  const uses = new Map<string, CapEdge[]>();
  const usedBy = new Map<string, CapEdge[]>();
  for (const e of edges) {
    uses.set(e.from, [...(uses.get(e.from) ?? []), e]);
    usedBy.set(e.to, [...(usedBy.get(e.to) ?? []), e]);
  }
  return { uses, usedBy };
}

// --- Changes with…: how often other capabilities change in the same commit as the selection.

export type Together =
  | { status: "ok"; commits: { sha: string; subject: string; caps: string[]; unclaimed: string[] }[]; dropped: number; scanned: number }
  | { status: "unavailable"; reason: string };

export async function fetchTogether(root: string): Promise<Together> {
  try {
    const res = await fetch(`/api/capabilities/together?${new URLSearchParams({ path: root })}`, { signal: AbortSignal.timeout(60_000) });
    if (!res.ok) return { status: "unavailable", reason: `the server answered ${res.status}` };
    return (await res.json()) as Together;
  } catch {
    return { status: "unavailable", reason: "the request failed" };
  }
}

export const TOGETHER_HUE = "--plc-chart-3";
/** A partner needs this many shared commits to count, and the selection this many commits to judge from. */
export const MIN_SHARED = 3;
export const MIN_HISTORY = 5;
export const TOGETHER_LEVELS: LevelDef[] = [
  { id: "often", label: "Often", short: "often", hint: `In 25% or more of the selection's commits (and ${MIN_SHARED}+)`, mark: `var(${TOGETHER_HUE})` },
  { id: "sometimes", label: "Sometimes", short: "sometimes", hint: `In 10% to 25% of the selection's commits (and ${MIN_SHARED}+)`, mark: `color-mix(in oklab, var(${TOGETHER_HUE}) 55%, var(--plc-surface))` },
];

/** An unclaimed file that changes with the selection: `shared` of its commits, `share` of them, the newest such subject. */
export type LooseFile = { path: string; shared: number; share: number; last: string };

/**
 * Partners of `sel`: each capability that changed in at least MIN_SHARED of the selection's commits
 * and in 10% or more of them. `value` is the share of the selection's commits; `shared` the count;
 * `last` the newest such commit's subject. `history` is how many commits touched the selection.
 * `loose`: unclaimed files that pass the same two thresholds, most shared first.
 */
export function changesWith(t: Extract<Together, { status: "ok" }>, sel: string): Scored & { history: number; detail: Map<string, { shared: number; last: string }>; loose: LooseFile[] } {
  const mine = t.commits.filter((c) => c.caps.includes(sel));
  const tally = (of: (c: (typeof mine)[number]) => string[]) => {
    const out = new Map<string, { shared: number; last: string }>();
    for (const c of mine) for (const k of of(c)) out.set(k, { shared: (out.get(k)?.shared ?? 0) + 1, last: out.get(k)?.last ?? c.subject });
    return out;
  };
  const passes = (shared: number) => mine.length >= MIN_HISTORY && shared >= MIN_SHARED && shared / mine.length >= 0.1;
  const detail = tally((c) => c.caps.filter((id) => id !== sel));
  const scores = new Map<string, Score>();
  for (const [id, d] of detail) {
    if (!passes(d.shared)) continue;
    const share = d.shared / mine.length;
    scores.set(id, { level: share >= 0.25 ? "often" : "sometimes", strength: Math.min(1, share / 0.5), flag: `${Math.round(share * 100)}%`, value: share });
  }
  const loose = [...tally((c) => c.unclaimed)]
    .filter(([, d]) => passes(d.shared))
    .map(([path, d]) => ({ path, ...d, share: d.shared / mine.length }))
    .sort((a, b) => b.shared - a.shared || a.path.localeCompare(b.path));
  return { scores, na: {}, history: mine.length, detail, loose };
}

// --- Risk: the worst function and the findings rate, rolled up from the scan to capabilities.

/** One code file's risk inputs from the scan: its worst function's CCN (and which function), and its findings. */
export type FileRisk = { ccn: number | null; fn: { name: string; line: number } | null; findings: number | null };

export const RISK_HUE = "--plc-chart-7";
/** Bands, picked on Visual Notes (138 capabilities with code): high marks about 10, elevated about 15 more. */
export const RISK = { high: { ccn: 40, perK: 15 }, elevated: { ccn: 30, perK: 10 } };
export const RISK_LEVELS: LevelDef[] = [
  { id: "high", label: "High", short: "high", hint: `A function at CCN ${RISK.high.ccn}+ or ${RISK.high.perK}+ findings per 1,000 LOC`, mark: `var(${RISK_HUE})` },
  { id: "elevated", label: "Elevated", short: "elevated", hint: `A function at CCN ${RISK.elevated.ccn}+ or ${RISK.elevated.perK}+ findings per 1,000 LOC`, mark: `color-mix(in oklab, var(${RISK_HUE}) 55%, var(--plc-surface))` },
];

/** `checkedLoc`: the allocated LOC of files a checker covered; findings per 1,000 LOC are over that LOC only. */
export type RiskDetail = { ccn: number | null; worst: { path: string; name: string; line: number } | null; findings: number; perK: number | null; loc: number; checkedLoc: number };

/**
 * Each capability's worst function (the highest CCN over its code files, with the file and function
 * that set it) and its findings per 1,000 allocated LOC (a shared file's findings split like its LOC).
 * File level: an `only:` narrowing is not applied. A capability none of whose files the scan has is n/a.
 */
export function riskScores(map: CapMap, files: Map<string, FileRisk>): Scored & { detail: Map<string, RiskDetail> } {
  const code = (n: CapNode) => new Map(n.refs.filter((r) => r.role !== "tests" && (r.loc ?? 0) > 0).map((r) => [r.path, r.loc!]));
  const claimants = new Map<string, number>();
  for (const n of map.nodes) for (const p of code(n).keys()) claimants.set(p, (claimants.get(p) ?? 0) + 1);
  const scores = new Map<string, Score>();
  const na: Record<string, string> = {};
  const detail = new Map<string, RiskDetail>();
  for (const n of map.nodes) {
    const own = code(n);
    if (!own.size) continue;
    const seen = [...own].filter(([p]) => files.has(p));
    if (!seen.length) {
      na[n.id] = "its files are not in the scan";
      continue;
    }
    let ccn: number | null = null;
    let worst: RiskDetail["worst"] = null;
    let findings = 0;
    // Every claimed file counts toward `loc`, scanned or not, so coverage says what was missing.
    const loc = [...own].reduce((sum, [p, l]) => sum + l / (claimants.get(p) ?? 1), 0);
    let checkedLoc = 0;
    for (const [p, l] of seen) {
      const f = files.get(p)!;
      const share = 1 / (claimants.get(p) ?? 1);
      // A file no checker covered has unknown findings, not zero: it stays out of the rate.
      if (f.findings !== null) {
        findings += f.findings * share;
        checkedLoc += l * share;
      }
      if (f.ccn !== null && (ccn === null || f.ccn > ccn)) {
        ccn = f.ccn;
        worst = f.fn ? { path: p, ...f.fn } : null;
      }
    }
    const perK = checkedLoc > 0 ? (findings / checkedLoc) * 1000 : null;
    detail.set(n.id, { ccn, worst, findings, perK, loc, checkedLoc });
    if (ccn === null && perK === null) {
      na[n.id] = "no function measured and no file checked yet";
      continue;
    }
    const over = (b: { ccn: number; perK: number }) => (ccn ?? 0) >= b.ccn || (perK ?? 0) >= b.perK;
    const level = over(RISK.high) ? "high" : over(RISK.elevated) ? "elevated" : null;
    if (!level) continue;
    const strength = Math.min(1, Math.max((ccn ?? 0) / 60, (perK ?? 0) / 25));
    const flag = (ccn ?? 0) >= RISK.elevated.ccn ? `CCN ${ccn}` : `${perK!.toFixed(1)}/kLOC`;
    scores.set(n.id, { level, strength, flag, value: strength });
  }
  return { scores, na, detail };
}

/** The scan tree's code files by repo-relative path, with their risk inputs. `root` is the repo root the scan's paths start with. */
export function scanRisk(scan: any, root: string): Map<string, FileRisk> {
  const out = new Map<string, FileRisk>();
  // One POSIX form for both sides, so a Windows scan (C:\\repo\\src\\a.ts) matches the map's src/a.ts.
  const posix = (p: string) => p.replace(/\\/g, "/");
  const prefix = posix(root).replace(/\/?$/, "/");
  const walk = (n: any) => {
    const path = typeof n?.path === "string" ? posix(n.path) : null;
    if (n?.type === "file" && path?.startsWith(prefix)) {
      const m = n.metrics ?? {};
      const w = m.complexity_witness;
      out.set(path.slice(prefix.length), {
        ccn: typeof m.complexity === "number" ? m.complexity : null,
        fn: w ? { name: w.name, line: w.start_line ?? 0 } : null,
        findings: typeof m.finding_count === "number" ? m.finding_count : null,
      });
      return;
    }
    for (const c of n?.children ?? []) walk(c);
  };
  walk(scan);
  return out;
}

// --- History: lines changed per file and per author over a window (`GET /api/capabilities/history`).

export type History =
  | {
      status: "ok";
      window: { days: number; commits: number };
      files: Record<string, [number, number]>;
      /** Per file, lines changed by each author (`Name <email>`, mailmap applied). */
      authors: Record<string, Record<string, number>>;
      mailmap: boolean;
      /** The first CODEOWNERS file GitHub would read, with each listed file's owners; null without one. */
      codeowners: { file: string; owners: Record<string, string[]> } | null;
      /** Submodule paths: their history is their own, so churn under them is unknown, not zero. */
      unmeasured: string[];
    }
  | { status: "unavailable"; reason: string };

/** The windows the view offers, in days. */
export const WINDOWS = [30, 90];

export async function fetchHistory(root: string, days: number): Promise<History> {
  try {
    const res = await fetch(`/api/capabilities/history?${new URLSearchParams({ path: root, days: String(days) })}`, { signal: AbortSignal.timeout(120_000) });
    if (!res.ok) return { status: "unavailable", reason: `the server answered ${res.status}` };
    return (await res.json()) as History;
  } catch {
    return { status: "unavailable", reason: "the request failed" };
  }
}

/** A capability's own code files with their claimant counts, so a shared file splits like its LOC. */
function ownCode(map: CapMap): (n: CapNode) => [string, number][] {
  const claimants = new Map<string, number>();
  const code = (n: CapNode) => [...new Set(n.refs.filter((r) => r.role !== "tests" && (r.loc ?? 0) > 0).map((r) => r.path))];
  for (const n of map.nodes) for (const p of code(n)) claimants.set(p, (claimants.get(p) ?? 0) + 1);
  return (n) => code(n).map((p) => [p, claimants.get(p) ?? 1]);
}

// --- Test gaps: churn over the window against linked test lines, as a 2x2.

/** Lines changed per 100 LOC of each capability's own code over the window (a shared file split among its claimants). */
export function churnPer100(map: CapMap, files: Record<string, [number, number]>): Map<string, number> {
  const code = ownCode(map);
  const out = new Map<string, number>();
  for (const n of map.nodes) {
    if (n.loc.direct <= 0) continue;
    const lines = code(n).reduce((s, [p, k]) => s + (files[p] ? (files[p][0] + files[p][1]) / k : 0), 0);
    out.set(n.id, (lines / n.loc.direct) * 100);
  }
  return out;
}

const per100 = { unit: "lines/100 LOC", unit_one: "line/100 LOC", derived: true, scale: "log" as const };
/** Capabilities that change often with few linked test lines are where tests pay off first. */
export const TEST_GAPS: QuadrantPreset = {
  id: "test_gaps",
  label: "Test gaps",
  description: "Capabilities that change often with few linked test lines are where tests pay off first.",
  x: { id: "churn_per_100_loc", label: "Churn", description: "Lines added and deleted over the window per 100 LOC of the capability's own code.", cutoff: 50, ...per100 },
  y: { id: "test_lines_per_100_loc", label: "Test lines", description: "Linked test lines per 100 LOC of its own code: what is linked, not coverage.", cutoff: 5, ...per100 },
  cohorts: [],
  cohort_note: "Each point is one capability with code of its own, or one folder of unclaimed code",
  quadrants: [
    { id: "high_both", name: "Busy, guarded", description: "Changes often and links tests: keep them current." },
    { id: "high_x", name: "Add tests here", description: "Changes often with thin tests: write tests first." },
    { id: "high_y", name: "Settled, tested", description: "Stable and tested." },
    { id: "low_both", name: "Quiet, thin", description: "Stable with thin tests: add tests when it next changes." },
  ],
};

/**
 * One point per built capability with code of its own: x its churn, y its own test lines per 100 LOC.
 * Untested on purpose stays off the plot (its author said why). Unclaimed code is one point per
 * folder, as the treemap splits it, at 0 test lines: no capability links a test to it. A point with
 * any code in a submodule (`unmeasured`) is left out and listed in `unmeasured`: its churn is unknown.
 */
export function testGapPoints(map: CapMap, files: Record<string, [number, number]>, submodules: string[]): { points: { id: string; x: number; y: number }[]; unmeasured: string[] } {
  const churn = churnPer100(map, files);
  const inSub = (p: string) => submodules.some((s) => p === s || p.startsWith(`${s}/`));
  const unmeasured: string[] = [];
  const measured = (id: string, paths: string[]) => (paths.some(inSub) ? (unmeasured.push(id), false) : true);
  const claimed = map.nodes
    .filter((n) => n.state === "built" && churn.has(n.id) && n.tests.lines_per_100_loc !== null)
    .filter((n) => measured(n.id, n.refs.filter((r) => r.role !== "tests" && (r.loc ?? 0) > 0).map((r) => r.path)))
    .map((n) => ({ id: n.id, x: churn.get(n.id)!, y: n.tests.lines_per_100_loc! }));
  const loose = unclaimedGroups(map)
    .filter((g) => g.loc > 0 && measured(`${UNCLAIMED}:${g.folder}`, g.files.map((f) => f.path)))
    .map((g) => ({ id: `${UNCLAIMED}:${g.folder}`, x: (g.files.reduce((s, f) => s + (files[f.path] ? files[f.path][0] + files[f.path][1] : 0), 0) / g.loc) * 100, y: 0 }));
  return { points: [...claimed, ...loose], unmeasured };
}

// --- Ownership: who changed each capability's code over the window.

export const OWNER_HUE = "--plc-chart-1";
/** One author at this share of the changed lines is "one person"; at `most`, "mostly one". */
export const OWNER = { one: 0.8, most: 0.6 };
export const OWNER_LEVELS: LevelDef[] = [
  { id: "one", label: "One person", short: "one", hint: `One author made ${OWNER.one * 100}% or more of the changed lines`, mark: `var(${OWNER_HUE})` },
  { id: "most", label: "Mostly one", short: "mostly one", hint: `One author made ${OWNER.most * 100}% to ${OWNER.one * 100}% of the changed lines`, mark: `color-mix(in oklab, var(${OWNER_HUE}) 55%, var(--plc-surface))` },
];
/** "Ana <ana@example.com>" reads as "Ana". */
export const authorName = (a: string) => a.replace(/\s*<[^>]*>$/, "") || a;

export type OwnerDetail = { lines: number; authors: { name: string; lines: number }[]; owners: string[] };

/**
 * Each capability's authors by changed lines over the window, over its own code files (a shared
 * file's lines split among its claimants). Colored by the top author's share: a one-person signal.
 * A capability whose code did not change in the window is n/a, never 0%.
 */
export function ownership(map: CapMap, h: Extract<History, { status: "ok" }>): Scored & { detail: Map<string, OwnerDetail> } {
  const code = ownCode(map);
  const scores = new Map<string, Score>();
  const na: Record<string, string> = {};
  const detail = new Map<string, OwnerDetail>();
  for (const n of map.nodes) {
    const files = code(n);
    if (!files.length) continue;
    const by = new Map<string, number>();
    for (const [p, k] of files) for (const [a, l] of Object.entries(h.authors[p] ?? {})) by.set(authorName(a), (by.get(authorName(a)) ?? 0) + l / k);
    const owners = [...new Set(files.flatMap(([p]) => h.codeowners?.owners[p] ?? []))];
    const authors = [...by].map(([name, lines]) => ({ name, lines })).sort((a, b) => b.lines - a.lines);
    const lines = authors.reduce((s, a) => s + a.lines, 0);
    detail.set(n.id, { lines, authors, owners });
    if (lines <= 0) {
      na[n.id] = `its code did not change in the last ${h.window.days} days`;
      continue;
    }
    const share = authors[0].lines / lines;
    if (share < OWNER.most) continue;
    scores.set(n.id, { level: share >= OWNER.one ? "one" : "most", strength: Math.min(1, (share - 0.4) / 0.6), flag: `${authors[0].name} ${Math.round(share * 100)}%`, value: share });
  }
  return { scores, na, detail };
}

// --- Layer: the `[layers]` rules of `srcly.toml`, per capability (`loc.layers`, `loc.unlayered`).

/** One hue per layer, in rule order; a seventh layer reuses the first. */
const LAYER_HUES = ["--plc-chart-1", "--plc-chart-3", "--plc-chart-6", "--plc-chart-7", "--plc-chart-2", "--plc-chart-4"];
export const layerHue = (map: CapMap, name: string) => LAYER_HUES[Math.max(0, (map.layers ?? []).findIndex((l) => l.name === name)) % LAYER_HUES.length];
export const layerLevels = (map: CapMap): LevelDef[] =>
  (map.layers ?? []).map((l) => ({ id: l.name, label: l.name, short: l.name, hint: `Most of its code matches ${l.globs.join(", ")}`, mark: `var(${layerHue(map, l.name)})` }));

/** A capability's LOC per layer, largest first, with the unlayered rest last; empty with no code or no rules. */
export function layerMix(map: CapMap, n: CapNode): { name: string | null; loc: number }[] {
  if (!map.layers || n.loc.total <= 0) return [];
  const parts: { name: string | null; loc: number }[] = Object.entries(n.loc.layers ?? {}).map(([name, loc]) => ({ name, loc })).filter((p) => p.loc > 0).sort((a, b) => b.loc - a.loc);
  if ((n.loc.unlayered ?? 0) > 0) parts.push({ name: null, loc: n.loc.unlayered! });
  return parts;
}

/**
 * Each capability colored by its largest layer, deeper as that layer's share grows. Code no rule
 * matches stays neutral when it is the largest part. `mixed`: capabilities with code in 2+ layers.
 */
export function layerScores(map: CapMap): Scored & { mixed: Set<string> } {
  const scores = new Map<string, Score>();
  const mixed = new Set<string>();
  for (const n of map.nodes) {
    const parts = layerMix(map, n);
    if (parts.filter((p) => p.name).length > 1) mixed.add(n.id);
    const top = [...parts].sort((a, b) => b.loc - a.loc)[0];
    if (!top?.name) continue;
    const share = top.loc / n.loc.total;
    scores.set(n.id, { level: top.name, strength: share, flag: `${top.name} ${Math.round(share * 100)}%`, value: share, hue: layerHue(map, top.name) });
  }
  return { scores, na: {}, mixed };
}

// --- Map quality: the check's map-quality warnings per capability (`quality.issues`).

export const QUALITY_HUE = "--plc-chart-4";
/** The check's map-quality rules: the map is valid, but not yet good. */
export const QUALITY_RULES = ["unrelated-test", "oversized-leaf", "shared-file", "long-promise"];
export const QUALITY_LEVELS: LevelDef[] = [
  { id: "many", label: "3+ warnings", short: "3+", hint: "Three or more map-quality warnings", mark: `var(${QUALITY_HUE})` },
  { id: "some", label: "1–2 warnings", short: "1–2", hint: "One or two map-quality warnings", mark: `color-mix(in oklab, var(${QUALITY_HUE}) 55%, var(--plc-surface))` },
];

/** Capabilities with map-quality warnings; a map read without quality facts gives none. */
export function qualityScores(map: CapMap): Scored {
  const scores = new Map<string, Score>();
  for (const n of map.nodes) {
    const k = n.quality?.issues ?? 0;
    if (k > 0) scores.set(n.id, { level: k >= 3 ? "many" : "some", strength: Math.min(1, k / 4), flag: `${k} ${k === 1 ? "warning" : "warnings"}`, value: k });
  }
  return { scores, na: {} };
}

// --- Map health: two questions about the map itself, asked while editing it (not lenses).

/**
 * Built capabilities that claim code but have no `entry` that resolves (nowhere to start reading),
 * largest first; and capabilities that share files with others, by the share of their allocated
 * code in shared files, highest first.
 */
export function mapHealth(map: CapMap): {
  noFrontDoor: CapNode[];
  shared: { n: CapNode; share: number; files: { path: string; others: string[] }[] }[];
} {
  const code = (n: CapNode) => new Map(n.refs.filter((r) => r.role !== "tests" && (r.loc ?? 0) > 0).map((r) => [r.path, r.loc!]));
  const owners = new Map<string, string[]>();
  for (const n of map.nodes) for (const p of code(n).keys()) owners.set(p, [...(owners.get(p) ?? []), n.id]);
  const noFrontDoor = map.nodes
    .filter((n) => n.state === "built" && n.loc.direct > 0 && !n.refs.some((r) => r.role === "entry" && r.resolves))
    .sort((a, b) => b.loc.direct - a.loc.direct);
  const shared = map.nodes
    .map((n) => {
      const own = [...code(n)];
      const alloc = (p: string, loc: number) => loc / (owners.get(p)?.length ?? 1);
      const total = own.reduce((s, [p, l]) => s + alloc(p, l), 0);
      const sharedFiles = own.filter(([p]) => (owners.get(p)?.length ?? 0) > 1);
      const share = total > 0 ? sharedFiles.reduce((s, [p, l]) => s + alloc(p, l), 0) / total : 0;
      return { n, share, files: sharedFiles.map(([path]) => ({ path, others: owners.get(path)!.filter((id) => id !== n.id) })) };
    })
    .filter((x) => x.files.length)
    .sort((a, b) => b.share - a.share);
  return { noFrontDoor, shared };
}

export const SCHEMA_URL = "https://github.com/byronwall/srcly/blob/main/docs/capabilities.md";
export const RECIPE_URL = "https://github.com/byronwall/srcly/blob/main/skills/srcly-capabilities/SKILL.md";

/** The prompt that asks a fresh agent to draft the first capability map of the repo at `root` (#873). */
export function draftPrompt(root: string, loc?: CapMap["loc"]): string {
  const size = loc ? ` Srcly counts ${loc.eligible.toLocaleString("en-US")} LOC of code to map in ${loc.eligible_files.toLocaleString("en-US")} ${loc.eligible_files === 1 ? "file" : "files"}.` : "";
  return [
    `Draft the first capability map for the repository at ${root}. Work in that folder.${size}`,
    "",
    "A capability map names what the product does and points each promise at its code and tests. It lives in docs/capabilities/*.yaml.",
    `Follow the drafting recipe step by step: ${RECIPE_URL} (section "Draft a first map"). The schema and rules: ${SCHEMA_URL}`,
    "",
    "- Gather Srcly's facts first (uvx srcly report, explain and refs, as the recipe shows), then read the README, docs, routes and test names.",
    "- Write promises as observable behavior in the user's words. Point each node at real code and the tests that prove it; do not invent a capability to claim a file.",
    "- Validate with: uvx srcly capabilities check . --no-base",
    "- Fix every error. The check prints PASS with warnings, so name each remaining warning with a reason.",
    "- Report the claimed and unclaimed LOC (uvx srcly capabilities check . --no-base --format json: loc.claimed, loc.unclaimed, loc.claimed_pct) and the largest unclaimed files, with why you left each one.",
    "",
    "Change only docs/capabilities/. Do not commit.",
  ].join("\n");
}
