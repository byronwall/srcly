import type { MetricLanguage } from "./metricsStore";

/** A scope by name and lines: a marker's owner, the selected scope, a file max's witness. */
export interface ScopeSpan {
  name: string;
  line: number;
  end_line: number;
}

/** Where a metric fires in a file, from `GET /api/files/markers`. */
export interface MetricMarker {
  line: number;
  end_line: number;
  note: string;
  /** The scope the count goes to (complexity, params). */
  scope?: ScopeSpan;
  /** What the mark adds: 1 per decision, a scope's param count, a block's depth from the file root. */
  amount?: number;
}

export type MetricMarkers = Record<string, MetricMarker[]>;

/** One overlaid line: every marker that starts on it, notes merged. */
export interface MarkerHit {
  line: number;
  endLine: number;
  notes: string[];
  /** Nothing on the line counts toward the shown value: a nested function's or outside the scope. */
  context?: boolean;
}

// Metrics located by another metric's markers: the average complexity is
// made of the same decision points as the max.
const MARKER_SOURCE: Record<string, string> = {
  complexity_avg: "complexity",
};

export function markersFor(markers: MetricMarkers | null, metricId: string): MetricMarker[] {
  if (!markers) return [];
  return markers[MARKER_SOURCE[metricId] ?? metricId] ?? [];
}

export function hasMarkers(markers: MetricMarkers | null, metricId: string): boolean {
  return markersFor(markers, metricId).length > 0;
}

/** Merge markers by starting line, sorted; repeated notes collapse to "&& ×3". */
export function groupHits(markers: MetricMarker[]): MarkerHit[] {
  const byLine = new Map<number, { endLine: number; notes: string[] }>();
  for (const m of markers) {
    const hit = byLine.get(m.line) ?? { endLine: m.line, notes: [] };
    hit.endLine = Math.max(hit.endLine, m.end_line);
    if (m.note) hit.notes.push(m.note);
    byLine.set(m.line, hit);
  }
  return [...byLine.entries()]
    .sort(([a], [b]) => a - b)
    .map(([line, hit]) => ({ line, endLine: hit.endLine, notes: collapseNotes(hit.notes) }));
}

function collapseNotes(notes: string[]): string[] {
  const counts = new Map<string, number>();
  for (const n of notes) counts.set(n, (counts.get(n) ?? 0) + 1);
  return [...counts.entries()].map(([note, count]) => (count > 1 ? `${note} ×${count}` : note));
}

/** Hits that overlap the inclusive line range. */
export function hitsInRange(hits: MarkerHit[], start: number, end: number): MarkerHit[] {
  return hits.filter((h) => h.endLine >= start && h.line <= end);
}

/** The next (or previous) hit from `line`, wrapping around. */
export function stepHit(hits: MarkerHit[], line: number | null, direction: 1 | -1): MarkerHit | null {
  if (!hits.length) return null;
  if (line === null) return direction === 1 ? hits[0] : hits[hits.length - 1];
  if (direction === 1) return hits.find((h) => h.line > line) ?? hits[0];
  for (let i = hits.length - 1; i >= 0; i--) if (hits[i].line < line) return hits[i];
  return hits[hits.length - 1];
}

/** File line → note, for every displayed line covered by a hit. */
export function lineDecorations(hits: MarkerHit[]): Map<number, { note: string; first: boolean; context?: boolean }> {
  const out = new Map<number, { note: string; first: boolean; context?: boolean }>();
  for (const h of hits) {
    for (let line = h.line; line <= h.endLine; line++) {
      if (!out.has(line)) out.set(line, { note: line === h.line ? h.notes.join(" · ") : "", first: line === h.line, ...(h.context ? { context: true } : {}) });
    }
  }
  return out;
}

// The whole-file Nesting overlay marks blocks this deep and past, or the file's
// deepest when it is shallower: `MARKED_NESTING_DEPTH` in server/app/services/markers.py.
const NESTING_MARK_DEPTH = 3;

const NESTING_CONSTRUCTS: Partial<Record<MetricLanguage, string>> = {
  python: "if, for, while, try, with and match; elif keeps its if's level",
};
const TS_NESTING = "if, for, while, do, switch, try and catch; else if keeps its if's level";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
/** " Not counted: 1 in a nested function, 1 outside." for marks shown beside a scope's value. */
function notCounted(roles: string[]): string {
  const nested = roles.filter((r) => r === "nested").length;
  const outside = roles.filter((r) => r === "outside").length;
  const parts = [nested && `${nested} in ${nested === 1 ? "a nested function" : "nested functions"}`, outside && `${outside} outside`].filter(Boolean);
  return parts.length ? ` Not counted: ${parts.join(", ")}.` : "";
}
const sameSpan = (a: ScopeSpan, b: ScopeSpan) => a.line === b.line && a.end_line === b.end_line;

/** Where a mark stands against the selected scope: it counts, it is a nested function's own, or it is outside. */
function roleIn(m: MetricMarker, scope: ScopeSpan): "counts" | "nested" | "outside" {
  if (m.line < scope.line || m.line > scope.end_line) return "outside";
  const o = m.scope;
  if (o && !sameSpan(o, scope) && o.line >= scope.line && o.end_line <= scope.end_line) return "nested";
  return "counts";
}

type Part = { line: number; endLine: number; key: string; label: (notes: string, sum: number) => string; counts: boolean; note: string; amount: number };

/** Hits whose notes group a line's marks by owner: "+2: if, &&", "map(ƒ) (nested): &&". */
function hitsFromParts(parts: Part[]): MarkerHit[] {
  const byLine = new Map<number, { endLine: number; groups: Map<string, { part: Part; notes: string[]; sum: number }> }>();
  for (const p of parts) {
    const line = byLine.get(p.line) ?? { endLine: p.line, groups: new Map() };
    line.endLine = Math.max(line.endLine, p.endLine);
    const group = line.groups.get(p.key) ?? { part: p, notes: [], sum: 0 };
    group.notes.push(p.note);
    group.sum += p.amount;
    line.groups.set(p.key, group);
    byLine.set(p.line, line);
  }
  return [...byLine.entries()]
    .sort(([a], [b]) => a - b)
    .map(([line, { endLine, groups }]) => {
      const list = [...groups.values()].sort((a, b) => Number(b.part.counts) - Number(a.part.counts));
      return {
        line,
        endLine,
        notes: list.map((g) => g.part.label(collapseNotes(g.notes).join(", "), g.sum)),
        context: !list.some((g) => g.part.counts),
      };
    });
}

export interface MarkView {
  /** The selected scope when Selection shows it; null for the whole file. */
  scope: ScopeSpan | null;
  /** The function behind the File max (complexity). */
  witness: ScopeSpan | null;
  language: MetricLanguage;
  /** The lines on screen: marks outside them are left out of the hits and the summary. */
  range?: { start: number; end: number };
}

export interface MarkedMetric {
  hits: MarkerHit[];
  /** How the marks add up to the Scope or File value; null when the notes say it all. */
  summary: string | null;
}

/**
 * A metric's hits and how they reconcile with the value beside them. For
 * complexity, params and nesting each mark is attributed: in Selection to the
 * scope (counts), a nested function (its own) or the lines around (outside);
 * in the whole file to the function it counts for.
 */
export function markMetric(markers: MetricMarkers | null, metricId: string, view: MarkView): MarkedMetric {
  const all = markersFor(markers, metricId);
  const r = view.range;
  const list = r ? all.filter((m) => m.end_line >= r.start && m.line <= r.end) : all;
  if (metricId === "complexity" || metricId === "complexity_avg") return markComplexity(list, metricId === "complexity" ? view : { ...view, scope: null }, metricId);
  if (metricId === "parameter_count") return markParams(list, view);
  if (metricId === "max_nesting_depth" && list.every((m) => typeof m.amount === "number")) return markNesting(list, view);
  return { hits: groupHits(list), summary: null };
}

function markComplexity(list: MetricMarker[], view: MarkView, metricId: string): MarkedMetric {
  const scope = view.scope;
  const roles = list.map((m) => (scope ? roleIn(m, scope) : "counts"));
  const hits = hitsFromParts(
    list.map((m, i) => {
      const role = roles[i];
      const name = m.scope?.name ?? "?";
      const base = { line: m.line, endLine: m.end_line, note: m.note, amount: m.amount ?? 1, counts: role === "counts" };
      if (!scope) return { ...base, key: `${name}@${m.scope?.line}`, label: (n, sum) => `${name} +${sum}: ${n}` };
      if (role === "counts") return { ...base, key: "self", label: (n, sum) => `+${sum}: ${n}` };
      return { ...base, key: `${role}:${name}@${m.scope?.line}`, label: (n) => `${name} (${role}): ${n}` };
    })
  );
  if (metricId === "complexity_avg") {
    return { hits, summary: "Mean CCN of the file's functions: each starts at 1, and each mark adds 1 to the function it names." };
  }
  if (scope) {
    const own = roles.filter((r) => r === "counts").length;
    return { hits, summary: `CCN starts at 1: 1 + ${plural(own, "marked decision")} = ${1 + own}.${notCounted(roles)}` };
  }
  const w = view.witness;
  if (!w) return { hits, summary: "CCN starts at 1 per function; each mark adds 1 to the function it names." };
  const own = list.filter((m) => m.scope && sameSpan(m.scope, w)).length;
  return {
    hits,
    summary: `File max ${1 + own} is ${w.name}'s CCN (1 + ${own}), not a sum of the ${list.length} marks; each mark adds 1 to the function it names.`,
  };
}

function markParams(list: MetricMarker[], view: MarkView): MarkedMetric {
  const scope = view.scope;
  const roles = list.map((m) => (scope ? roleIn(m, scope) : "counts"));
  const hits = hitsFromParts(
    list.map((m, i) => {
      const role = roles[i];
      const name = m.scope?.name ?? "?";
      const base = { line: m.line, endLine: m.end_line, note: m.note, amount: m.amount ?? 0, counts: role === "counts", key: `${role}:${m.line}` };
      if (!scope) return { ...base, label: (n) => `${name}: ${n}` };
      if (role === "counts") return { ...base, label: (n) => n };
      return { ...base, label: (n) => `${name} (${role}): ${n}` };
    })
  );
  if (!scope) {
    const total = list.reduce((sum, m) => sum + (m.amount ?? 0), 0);
    return { hits, summary: `File ${total}: the sum of every function's own params, callbacks and methods included.` };
  }
  const own = list.reduce((sum, m, i) => sum + (roles[i] === "counts" ? m.amount ?? 0 : 0), 0);
  return { hits, summary: `${scope.name} declares ${plural(own, "param")}.${notCounted(roles)}` };
}

function markNesting(list: MetricMarker[], view: MarkView): MarkedMetric {
  const counted = NESTING_CONSTRUCTS[view.language] ?? TS_NESTING;
  const scope = view.scope;
  const depth = (m: MetricMarker) => m.amount ?? 0;
  if (scope) {
    // A scope's levels count from its own first block: the shallowest block
    // inside it sits one level below the scope's start.
    const inside = list.filter((m) => m.line >= scope.line && m.line <= scope.end_line);
    const base = inside.length ? Math.min(...inside.map(depth)) - 1 : 0;
    const max = inside.length ? Math.max(...inside.map(depth)) - base : 0;
    if (!max) return { hits: [], summary: `Nesting 0: ${scope.name} has no ${counted.split(";")[0]}.` };
    const cut = Math.min(NESTING_MARK_DEPTH, max);
    const hits = hitsFromParts(
      inside
        .filter((m) => depth(m) - base >= cut)
        .map((m) => ({ line: m.line, endLine: m.end_line, key: "self", note: m.note, amount: depth(m) - base, counts: true, label: (n, sum) => `level ${sum}: ${n}` }))
    );
    const which = cut === max ? `its level-${max} block${hits.length === 1 ? "" : "s"}` : `levels ${cut}–${max}`;
    return { hits, summary: `Nesting ${max}: marks ${which} (a block directly in ${scope.name} is level 1). Counts ${counted}.` };
  }
  const max = Math.max(0, ...list.map(depth));
  const cut = Math.min(NESTING_MARK_DEPTH, max);
  const hits = hitsFromParts(
    list
      .filter((m) => cut > 0 && depth(m) >= cut)
      .map((m) => ({ line: m.line, endLine: m.end_line, key: "self", note: m.note, amount: depth(m), counts: true, label: (n, sum) => `depth ${sum}: ${n}` }))
  );
  return {
    hits,
    summary: `Marks blocks at depth ${cut === max ? max : `${cut}+`} of file max ${max} (a top-level block is depth 1). Counts ${counted}.`,
  };
}
