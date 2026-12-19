// The Flows view's layout, from the server's flow list alone: which flows are rows, which files
// are columns and in what order, and the counts the rail shows. Every count here is taken from
// `FlowItem.files`, the same list the server counted shared files and groups from.
import type { FlowItem, FlowMap, FlowRow } from "../../symbols/contract";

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

// ---- The flow reader: one flow's call tree read top to bottom ----

/** A merge that shortens a flow: files that the same flows always read together, `save` fewer files here. */
/** A row's name to show: a constructor reads as `new Class`, since every class's is named the same. */
export function label(row: { id: string; name: string }): string {
  if (row.name !== "constructor" && row.name !== "__init__") return row.name;
  const owner = row.id.slice(row.id.indexOf("#") + 1).split(".").at(-2);
  return owner ? `new ${owner}` : row.name;
}

export type Merge = { files: string[]; flows: number; save: number };

/**
 * The reader's score for one flow: the files to read (not shared), the shared ones, and par, the
 * files left once every together group with two or more of those files is merged into one file.
 * Shared and together come from `facts`, the same rule the grid and the rail use.
 */
export function score(map: FlowMap, l: Layout, flow: FlowItem) {
  const fx = facts(map, l, flow);
  const shared = new Set(fx.shared);
  const read = fx.files.filter((f) => !shared.has(f));
  const merges: Merge[] = fx.crossed
    .map((g) => {
      const files = g.files.filter((f) => fx.files.includes(f) && !shared.has(f));
      return { files, flows: g.flows, save: files.length - 1 };
    })
    .filter((m) => m.save >= 1);
  return { read, shared: fx.shared, merges, par: read.length - merges.reduce((n, m) => n + m.save, 0) };
}

/** A line of the staircase: one tree row, or a run of calls read elsewhere folded into "+N calls". */
export type Stair =
  | { kind: "row"; row: FlowRow; i: number; col: number }
  | { kind: "fold"; rows: FlowRow[]; i: number; depth: number };

/** Runs of this many calls read elsewhere, side by side, fold into one line. */
export const FOLD_AT = 3;

/**
 * The staircase of a flow tree: one column per file in first-visit order (files read here, so a
 * call that is not followed adds none), and one line per row. "Hide shared" takes rows in shared
 * files out, and their columns with them. `open` lists folds (by first row index) shown in full.
 */
export function stairs(
  rows: FlowRow[],
  shared: (file: string) => boolean,
  hideShared: boolean,
  open: ReadonlySet<number> = new Set(),
  /** File → the column it is drawn in (`joins`): a previewed merge draws its files as one column. */
  join: ReadonlyMap<string, string> = new Map(),
  /** Row indexes a search keeps: only these show, and nothing folds. */
  keep?: ReadonlySet<number>,
) {
  const kept = rows.map((row, i) => ({ row, i })).filter(({ row, i }) => !(hideShared && shared(row.file)) && (!keep || keep.has(i)));
  const key = (f: string) => join.get(f) ?? f;
  const cols: string[] = [];
  /** Column → the files drawn in it, first visit first. */
  const members = new Map<string, string[]>();
  const at = new Map<string, number>();
  for (const { row } of kept) {
    if (row.state !== "open") continue;
    const c = key(row.file);
    if (!at.has(c)) {
      at.set(c, cols.length);
      cols.push(c);
      members.set(c, []);
    }
    if (!members.get(c)!.includes(row.file)) members.get(c)!.push(row.file);
  }
  const items: Stair[] = [];
  for (let k = 0; k < kept.length; ) {
    const { row, i } = kept[k];
    let end = k;
    if (row.state !== "open") while (end + 1 < kept.length && kept[end + 1].row.state !== "open" && kept[end + 1].row.depth === row.depth) end++;
    if (!keep && end - k + 1 >= FOLD_AT && !open.has(i)) {
      items.push({ kind: "fold", rows: kept.slice(k, end + 1).map((r) => r.row), i, depth: row.depth });
      k = end + 1;
      continue;
    }
    for (; k <= end; k++) items.push({ kind: "row", row: kept[k].row, i: kept[k].i, col: at.get(key(kept[k].row.file)) ?? -1 });
  }
  return { cols, members, items };
}

export type Score = ReturnType<typeof score>;

/**
 * The header's numbers while some merges are previewed (`chosen` holds indexes into `sc.merges`):
 * the files left to read once those merges are made. Every merge chosen reaches `sc.par` exactly,
 * because both subtract the same `save`s from the same `read`.
 */
export function preview(sc: Score, chosen: ReadonlySet<number>) {
  const saved = sc.merges.reduce((n, m, k) => n + (chosen.has(k) ? m.save : 0), 0);
  return { read: sc.read.length - saved, saved, par: sc.par };
}

/** File → its column while merges are previewed: each chosen merge's first file stands for all of its files. */
export function joins(merges: Merge[], chosen: ReadonlySet<number>): Map<string, string> {
  const out = new Map<string, string>();
  merges.forEach((m, k) => {
    if (chosen.has(k)) for (const f of m.files) out.set(f, m.files[0]);
  });
  return out;
}

/** The open row each row hangs under (its caller), or -1 for the entry. */
export function parents(rows: FlowRow[]): number[] {
  const stack: number[] = [];
  return rows.map((row, i) => {
    while (stack.length && rows[stack[stack.length - 1]].depth >= row.depth) stack.pop();
    const p = stack.length ? stack[stack.length - 1] : -1;
    stack.push(i);
    return p;
  });
}

/** The call chain from the entry down to row `i` (row indexes, entry first). */
export function chain(up: number[], i: number): number[] {
  const out: number[] = [];
  for (let at = i; at >= 0; at = up[at]) out.unshift(at);
  return out;
}

/**
 * A search over a flow's rows: those whose name or file contains `q` (case aside), and every row
 * they hang under, so the kept rows still read as a tree.
 */
export function find(rows: FlowRow[], up: number[], q: string): { hits: number[]; keep: Set<number> } {
  const s = q.trim().toLowerCase();
  const hits = rows.flatMap((r, i) => (label(r).toLowerCase().includes(s) || r.file.toLowerCase().includes(s) ? [i] : []));
  const keep = new Set<number>();
  for (const h of hits) for (let at = h; at >= 0 && !keep.has(at); at = up[at]) keep.add(at);
  return { hits, keep };
}

/** A call one function makes: the callee's row and the caller's lines that make it. */
export type Call = { row: FlowRow; i: number; lines: number[] };

/** Per open row (by index): the rows it calls, in call order. */
export function callsOf(rows: FlowRow[]): Map<number, Call[]> {
  const calls = new Map<number, Call[]>();
  const stack: number[] = [];
  rows.forEach((row, i) => {
    while (stack.length && rows[stack[stack.length - 1]].depth >= row.depth) stack.pop();
    const parent = stack[stack.length - 1];
    if (parent !== undefined && rows[parent].depth === row.depth - 1) {
      const list = calls.get(parent) ?? [];
      list.push({ row, i, lines: row.at });
      calls.set(parent, list);
    }
    if (row.state === "open") stack.push(i);
  });
  return calls;
}

/**
 * The lines of a function's excerpt: its signature (`sig` lines from `head`, where it is declared),
 * and each call line with one line of context. Returns merged, sorted [from, to] ranges inside
 * `line..end`; a short function is shown whole.
 */
export function excerpt(line: number, end: number, calls: number[], sig = 1, whole = 8, head = line): [number, number][] {
  if (end - line + 1 <= whole) return [[line, end]];
  const spans: [number, number][] = [[head, Math.min(end, head + Math.max(1, sig) - 1)]];
  for (const c of calls) if (c >= line && c <= end) spans.push([Math.max(line, c - 1), Math.min(end, c + 1)]);
  spans.sort((a, b) => a[0] - b[0]);
  const out: [number, number][] = [];
  for (const s of spans) {
    const last = out[out.length - 1];
    // A gap of one line costs as much as its "…": show the line instead.
    if (last && s[0] <= last[1] + 2) last[1] = Math.max(last[1], s[1]);
    else out.push([...s]);
  }
  return out;
}
