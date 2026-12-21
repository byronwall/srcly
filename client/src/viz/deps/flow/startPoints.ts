import type { FileExportsResult, RoutesResult } from "../../../dataflow/contract.generated";
import type { FlowMap } from "../../../symbols/contract";

/** One place to start a data-flow trace from. */
export type Start =
  | { kind: "route"; key: string; label: string; file: string }
  | { kind: "entry"; file: string; name: string; line: number; functions: number }
  | { kind: "file"; file: string; exports: number };

/** A stable identity for a start, to mark the current one. */
export function startKey(s: Start): string {
  return s.kind === "route" ? `route:${s.key}` : s.kind === "entry" ? `entry:${s.file}@${s.name}:${s.line}` : `file:${s.file}`;
}

/** The name a start is searched and shown by. */
export function startLabel(s: Start): string {
  return s.kind === "route" ? s.label : s.kind === "entry" ? s.name : s.file;
}

/**
 * The three sections of the start list. Routes and entries keep the order the
 * server gives; no rule about what an entry point is lives here. Files with at
 * least one traceable export come most-exports first.
 */
export function startPoints(
  routes: RoutesResult["routes"] | undefined,
  flows: FlowMap | undefined,
  exports: FileExportsResult | undefined,
): { routes: Start[]; entries: Start[]; files: Start[] } {
  return {
    routes: (routes ?? []).map((r): Start => ({ kind: "route", key: r.key, label: r.pathPattern, file: r.file })),
    entries: (flows?.flows ?? []).map((f): Start => ({ kind: "entry", file: f.file, name: f.name, line: f.line, functions: f.functions })),
    files: (exports?.files ?? [])
      .map((f): Start => ({ kind: "file", file: f.file, exports: f.exports.filter((e) => e.traceable).length }))
      .filter((s) => s.kind === "file" && s.exports > 0)
      .sort((a, b) => (b as { exports: number }).exports - (a as { exports: number }).exports),
  };
}

/** Starts whose name or file contains every word of the query, in the same order. */
export function filterStarts(all: Start[], query: string): Start[] {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return all;
  return all.filter((s) => {
    const text = `${startLabel(s)} ${s.file}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
}
