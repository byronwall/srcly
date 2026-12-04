// The Flows view's layout, from the server's flow list alone: which flows are rows, which files
// are columns and in what order, and the counts the rail shows. Every count here is taken from
// `FlowItem.files`, the same list the server counted shared files and groups from.
import type { FlowItem, FlowMap } from "../../symbols/contract";

/** Rows shown at first and added by each "Show more". */
export const PAGE = 28;

export type Band = { label: string; span: number };

export type Sort = "files" | "own" | "name";
/** How the grid is cut: a search over flow names and entry files, the row order, and whether shared columns show. */
export type Cut = { query?: string; sort?: Sort; hideShared?: boolean };

export type Layout = {
  rows: FlowItem[];
  /** Flows the search keeps, in the chosen order: `rows` is its first page or pages. */
  matched: FlowItem[];
  /** Files read by two or more of the shown rows (all of a lone row's files): shared first, then by folder. */
  cols: string[];
  bands: Band[];
  /** Files only one shown row reads: left out of the columns. */
  hidden: number;
  /** Shared files the shown rows read that "Hide shared" left out. */
  sharedHidden: number;
  /** Per file: how many flows of the whole group read it. */
  readers: Map<string, number>;
  /** Per file: its group in `map.together`, or -1. */
  groupOf: Map<string, number>;
  /** Per row id: file → fewest hops. */
  depth: Map<string, Map<string, number>>;
  /** All file reads of the group: the sum of each flow's file count. */
  total: number;
};

export const base = (path: string) => path.slice(path.lastIndexOf("/") + 1);
export const stem = (path: string) => base(path).replace(/\.(tsx?|jsx?|mjs|cjs|py)$/, "");
export const dirOf = (path: string) => (path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "");

/** The longest folder prefix every path shares, so band labels start where the paths differ. */
function commonDir(paths: string[]): string {
  if (!paths.length) return "";
  let parts = dirOf(paths[0]).split("/");
  for (const p of paths) {
    const q = dirOf(p).split("/");
    let i = 0;
    while (i < parts.length && i < q.length && parts[i] === q[i]) i++;
    parts = parts.slice(0, i);
  }
  return parts.filter(Boolean).join("/");
}

/** Files only this flow reads, in the whole group. */
export const own = (flow: FlowItem, readers: Map<string, number>) => flow.files.filter(([f]) => readers.get(f) === 1).length;

/** The flows a search keeps, in the chosen order. The server's order (most files first) is the default. */
export function pick(map: FlowMap, readers: Map<string, number>, cut: Cut): FlowItem[] {
  const q = cut.query?.trim().toLowerCase();
  const kept = q ? map.flows.filter((f) => f.name.toLowerCase().includes(q) || f.file.toLowerCase().includes(q)) : map.flows;
  if (cut.sort === "name") return [...kept].sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
  if (cut.sort === "own") return [...kept].sort((a, b) => own(b, readers) - own(a, readers) || b.files.length - a.files.length);
  return kept;
}

export function layout(map: FlowMap, shown: number, cut: Cut = {}): Layout {
  const readers = new Map<string, number>();
  let total = 0;
  for (const f of map.flows) {
    total += f.files.length;
    for (const [file] of f.files) readers.set(file, (readers.get(file) ?? 0) + 1);
  }
  const groupOf = new Map<string, number>();
  map.together.forEach((g, i) => g.files.forEach((f) => groupOf.set(f, i)));
  const matched = pick(map, readers, cut);
  const rows = matched.slice(0, shown);
  const depth = new Map(rows.map((f) => [f.id, new Map(f.files)]));
  const inRows = new Map<string, number>();
  for (const f of rows) for (const [file] of f.files) inRows.set(file, (inRows.get(file) ?? 0) + 1);
  const shared = (f: string) => (readers.get(f) ?? 0) >= map.sharedAt;
  const prefix = commonDir([...readers.keys()]);
  const folder = (f: string) => {
    const d = dirOf(f);
    const rel = prefix && d.startsWith(prefix) ? d.slice(prefix.length).replace(/^\//, "") : d;
    return rel || "(top)";
  };
  // A file one row reads says nothing about scattering, unless there is only one row.
  const kept = [...inRows.keys()].filter((f) => inRows.get(f)! >= Math.min(2, rows.length));
  const cols = kept
    .filter((f) => !(cut.hideShared && shared(f)))
    .sort((a, b) => {
      const sa = shared(a) ? 0 : 1;
      const sb = shared(b) ? 0 : 1;
      if (sa !== sb) return sa - sb;
      if (sa === 0) return readers.get(b)! - readers.get(a)! || a.localeCompare(b);
      return folder(a).localeCompare(folder(b)) || readers.get(b)! - readers.get(a)! || a.localeCompare(b);
    });
  const bands: Band[] = [];
  for (const c of cols) {
    const label = shared(c) ? "shared" : folder(c);
    const last = bands[bands.length - 1];
    if (last && last.label === label) last.span++;
    else bands.push({ label, span: 1 });
  }
  return { rows, matched, cols, bands, hidden: inRows.size - kept.length, sharedHidden: kept.length - cols.length, readers, groupOf, depth, total };
}

/** What the rail says about one flow, counted against the whole group. */
export function facts(map: FlowMap, l: Layout, flow: FlowItem) {
  const files = flow.files.map(([f]) => f);
  const shared = files.filter((f) => (l.readers.get(f) ?? 0) >= map.sharedAt);
  const only = files.filter((f) => l.readers.get(f) === 1);
  const deepest = Math.max(...flow.files.map(([, d]) => d));
  const crossed = map.together
    .map((g, i) => ({ ...g, index: i, here: g.files.filter((f) => files.includes(f)).length }))
    .filter((g) => g.here >= 2);
  return { files, shared, only, deepest, crossed };
}

/** What the rail says about one file: every flow of the group that reads it, nearest first. */
export function fileFacts(map: FlowMap, l: Layout, file: string) {
  const flows = map.flows
    .map((f) => ({ flow: f, hops: f.files.find(([x]) => x === file)?.[1] }))
    .filter((r): r is { flow: FlowItem; hops: number } => r.hops !== undefined)
    .sort((a, b) => a.hops - b.hops || b.flow.files.length - a.flow.files.length || a.flow.name.localeCompare(b.flow.name));
  const g = l.groupOf.get(file);
  return { flows, shared: flows.length >= map.sharedAt, together: g === undefined ? undefined : map.together[g] };
}
