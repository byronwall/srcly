import { createSignal } from "solid-js";
import * as d3 from "d3";
import { pinnedMetrics } from "../../../state/pinnedMetrics";
import { formatMetricValue, metricDef, naReasonFor, type MetricId } from "../../../utils/metricsStore";
import { applicableMetrics, languageForPath } from "../../../utils/metricApplicability";
import { witnessOf } from "../../../utils/explorerColumns";
import { metricIsNA } from "../utils/colors";
import { nodeSignal, type Cutoffs } from "../../signal/cutoffs";
import { signalFill } from "../../signal/context";

export type TooltipLine = {
  label: string;
  value: string;
};

/** The metric the treemap is colored by, for the hovered tile. */
export type TooltipPrimary = {
  label: string;
  value: string;
  /** The tile's mention under the scope's cutoffs; undefined when calm. */
  color?: string;
  /** e.g. "#3 of 14 in components"; for N/A, why it is missing. */
  rank: string;
  /** For max complexity on a file or folder: the function that sets it, e.g. "parseArgs · L12". */
  witness: string;
};

export type TooltipContent = {
  title: string;
  /** Kind and extent, e.g. "file · 12 scopes" or "function · L10–40". */
  subtitle: string;
  loc: number;
  /** Where it lives, relative to the treemap's root. */
  path: string;
  /** Last edit, e.g. "edited 3d ago"; empty when unknown. */
  edited: string;
  primary: TooltipPrimary | null;
  lines: TooltipLine[];
};

export type TreemapTooltipModel =
  | { visible: false }
  | ({ visible: true; x: number; y: number } & TooltipContent);

// Files whose analyzer timed out or failed, or that are over the size cap, stay
// in the tree with a plain line count; say so, since their other metrics are
// N/A rather than measured.
export function notAnalyzedLines(metrics: any): TooltipLine[] {
  const status = metrics?.analysis_status;
  if (status === "too_large") {
    const mb = Number(metrics?.file_size ?? 0) / 1e6;
    return [{ label: "Not analyzed", value: `too large (${mb.toFixed(1)} MB); LOC is a line count` }];
  }
  if (status && status !== "ok") {
    return [{ label: "Not analyzed", value: `${status}; LOC is a line count` }];
  }
  if (metrics?.analysis_error) return [{ label: "Not listed", value: String(metrics.analysis_error).split(":")[0] }];
  const failed = Number(metrics?.analysis_failed_count ?? 0);
  if (failed <= 0) return [];
  return [{ label: "Not analyzed", value: `${failed} file${failed === 1 ? "" : "s"}` }];
}

const isSynthetic = (n: d3.HierarchyNode<any>) =>
  n.data?.type === "function_body" || n.data?.name === "(body)" || n.data?.name === "(imports)";

const fmt = (n: number) => n.toLocaleString("en-US");

const nodeLoc = (n: d3.HierarchyNode<any>) => n.value ?? Number(n.data?.metrics?.loc ?? 0);

/** A node's value for a metric; LOC comes from the layout so it matches the tile. */
const hasValue = (n: d3.HierarchyNode<any>, id: string) => id === "loc" || !metricIsNA(id, n.data?.metrics);

function metricValue(n: d3.HierarchyNode<any>, id: string): number {
  if (id === "loc") return nodeLoc(n);
  const v = Number(n.data?.metrics?.[id] ?? 0);
  return Number.isFinite(v) ? v : 0;
}

const formatValue = formatMetricValue;

/** "3d ago" from an epoch-seconds timestamp; empty when unknown. */
export function formatAge(epochSeconds: number, nowMs = Date.now()): string {
  if (!epochSeconds) return "";
  const s = Math.max(0, nowMs / 1000 - epochSeconds);
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 60) return `${Math.round(s / 86400)}d ago`;
  if (s < 86400 * 730) return `${Math.round(s / 86400 / 30)}mo ago`;
  return `${Math.round(s / 86400 / 365)}y ago`;
}

const nodePath = (n: d3.HierarchyNode<any>) => String(n.data?.path ?? n.data?.name ?? "");

/** Whether a metric means anything for this node's language and kind. Folders roll everything up. */
function metricApplies(n: d3.HierarchyNode<any>, id: MetricId): boolean {
  const type = n.data?.type;
  if (type === "folder") return true;
  return applicableMetrics(nodePath(n), type !== "file").some((m) => m.id === id);
}

/** What a scope is, from the analyzers' naming: "Node (interface)", "<div>", "map(ƒ)". */
export function scopeKind(name: string, language: string): string {
  if (name === "(imports)") return "imports";
  if (language === "markdown") return name.startsWith("data-url") ? "data URL" : "section";
  if (language === "css") return "rule";
  if (/^<.*>\(ƒ\)$/.test(name)) return "JSX callback";
  if (/^<.*>$/.test(name)) return "JSX element";
  if (name.endsWith(" (interface)")) return "interface";
  if (name.endsWith(" (type)")) return "type";
  if (name.endsWith(" (obj)")) return "object";
  if (name.startsWith("(class) ") || name.endsWith(" (class)")) return "class";
  if (name.endsWith("(ƒ)")) return "callback";
  return "function";
}

/** What a file's top-level scopes are called: Markdown sections, CSS rules, code scopes. */
function scopeNoun(language: string): string {
  return language === "markdown" ? "section" : language === "css" ? "rule" : "scope";
}

/** Where the node sits among its siblings by the coloring metric, worst first. */
export function siblingRank(d: d3.HierarchyNode<any>, id: MetricId): string {
  const parent = d.parent;
  if (!parent || isSynthetic(d) || !hasValue(d, id)) return "";
  // N/A siblings aren't ranked: they have no value to compare.
  const siblings = (parent.children ?? []).filter((c) => !isSynthetic(c) && hasValue(c, id));
  if (siblings.length < 2) return "";
  const mine = metricValue(d, id);
  // Every sibling tied (all zero, say): a rank would be noise.
  if (siblings.every((s) => metricValue(s, id) === mine)) return "";
  // Ties share the better rank.
  const rank = 1 + siblings.filter((s) => metricValue(s, id) > mine).length;
  return `#${rank} of ${siblings.length} in ${parent.data?.name ?? ""}`;
}

/**
 * Ancestors below the treemap root, joined like a path. The root folder is
 * already in the breadcrumb; a root file (zoomed into one) is kept.
 */
export function pathWithin(d: d3.HierarchyNode<any>): string {
  const ancestors = d.ancestors().slice(1);
  if (ancestors.at(-1)?.data?.type === "folder") ancestors.pop();
  // Folders and the file join with "/"; scopes inside a file with " › ".
  let out = "";
  for (const a of ancestors.reverse()) {
    const name = String(a.data?.name ?? "");
    const inFile = a.data?.type !== "folder" && a.data?.type !== "file";
    out = out ? `${out}${inFile ? " › " : "/"}${name}` : name;
  }
  return out;
}

/** The pinned metrics that mean something for this node (folders roll everything up), but the color metric. */
function metricLines(d: d3.HierarchyNode<any>, primaryMetricId: MetricId): TooltipLine[] {
  const type = String(d.data?.type ?? "");
  const metrics = d.data?.metrics ?? {};
  const isScope = type !== "folder" && type !== "file";
  const path = String(d.data?.path ?? d.data?.name ?? "");
  const applicable = type === "folder" ? null : new Set(applicableMetrics(path, isScope).map((m) => m.id));

  const lines: TooltipLine[] = [];
  for (const id of pinnedMetrics()) {
    if (id === "loc" || id === primaryMetricId || (applicable && !applicable.has(id))) continue;
    const value = metrics[id];
    if (typeof value !== "number" || !Number.isFinite(value)) continue;
    let label = metricDef(id)?.label ?? id;
    if (id === "complexity" && isScope) label = "CCN";
    lines.push({ label, value: formatValue(id, value) });
  }
  return lines;
}

const plural = (n: number, word: string) => `${fmt(n)} ${word}${n === 1 ? "" : "s"}`;

/** A node's mention for a swatch: only under cutoffs for the metric shown. */
const mention = (cutoffs: Cutoffs | undefined, metricId: MetricId, node: unknown) =>
  cutoffs && cutoffs.metricId === metricId ? signalFill(nodeSignal(cutoffs, node)) : undefined;

export function buildTooltipContent(d: d3.HierarchyNode<any>, primaryMetricId: MetricId, cutoffs?: Cutoffs): TooltipContent {
  const title = String(d.data?.name ?? "");
  const type = String(d.data?.type ?? "");
  const metrics = d.data?.metrics ?? {};
  const def = metricDef(primaryMetricId);
  const isScope = type !== "folder" && type !== "file";
  const language = languageForPath(nodePath(d));
  // Coloring a CSS file by complexity paints every tile "fine"; don't repeat that as data.
  const primaryApplies = metricApplies(d, primaryMetricId);
  const noun = scopeNoun(language);

  let subtitle: string;
  if (type === "folder") {
    const descendants = d.descendants();
    const folders = descendants.filter((n) => n.data?.type === "folder" && n !== d).length;
    const files = descendants.filter((n) => n.data?.type === "file").length;
    subtitle = `folder · ${plural(files, "file")}${folders ? ` in ${plural(folders, "folder")}` : ""}`;
  } else if (type === "file") {
    const scopeCount = (d.children ?? []).filter((c) => !isSynthetic(c)).length;
    subtitle = `file${scopeCount ? ` · ${plural(scopeCount, noun)}` : ""}`;
  } else {
    const start = Number(d.data?.start_line ?? 0);
    const end = Number(d.data?.end_line ?? 0);
    subtitle = `${scopeKind(title, language)}${start > 0 && end >= start ? ` · L${start}–${end}` : ""}`;
  }

  let primaryLabel = def?.label ?? primaryMetricId;
  if (primaryMetricId === "complexity" && isScope) primaryLabel = "Complexity";

  const primaryNA = !hasValue(d, primaryMetricId);
  const witness = isScope ? null : witnessOf(d.data, primaryMetricId);
  const primary: TooltipPrimary | null =
    !primaryApplies || (primaryMetricId === "loc" && !d.parent)
      ? null
      : {
          label: primaryLabel,
          // The header already shows LOC.
          value: primaryMetricId === "loc" ? "" : primaryNA ? "N/A" : formatValue(primaryMetricId, metricValue(d, primaryMetricId)),
          color: primaryNA ? undefined : mention(cutoffs, primaryMetricId, d.data),
          rank: primaryNA ? naReasonFor(metrics, primaryMetricId) : siblingRank(d, primaryMetricId),
          witness: witness ? `${witness.name}${witness.start_line > 0 ? ` · L${witness.start_line}` : ""}` : "",
        };

  return {
    title,
    subtitle,
    loc: nodeLoc(d),
    path: pathWithin(d),
    edited: type === "folder" || type === "file" ? formatAge(Number(metrics.last_modified ?? 0)) : "",
    primary,
    lines: [...metricLines(d, primaryMetricId), ...notAnalyzedLines(metrics)],
  };
}

/**
 * Where a floating card goes: below-right of the pointer, flipped to the
 * other side of the pointer near the right or bottom edge, and kept inside
 * the viewport.
 */
export function placeFloating(
  pointer: { x: number; y: number },
  size: { width: number; height: number },
  viewport: { width: number; height: number },
  offset = 12,
  margin = 4
): { left: number; top: number } {
  let left = pointer.x + offset;
  let top = pointer.y + offset;
  if (left + size.width > viewport.width - margin) left = pointer.x - offset - size.width;
  if (top + size.height > viewport.height - margin) top = pointer.y - offset - size.height;
  left = Math.max(margin, Math.min(left, viewport.width - margin - size.width));
  top = Math.max(margin, Math.min(top, viewport.height - margin - size.height));
  return { left, top };
}

export function useTreemapTooltip(opts: { primaryMetricId: () => MetricId; cutoffs: () => Cutoffs }) {
  const [tooltip, setTooltip] = createSignal<TreemapTooltipModel>({ visible: false });

  function hide() {
    setTooltip({ visible: false });
  }

  // Hover fires on every pointer move; rebuild only when the tile or metric changes.
  let cached: { node: d3.HierarchyNode<any>; metric: MetricId; cutoffs: Cutoffs; content: TooltipContent } | null = null;

  function show(e: MouseEvent, d: d3.HierarchyNode<any>) {
    const metric = opts.primaryMetricId();
    const cutoffs = opts.cutoffs();
    if (cached?.node !== d || cached.metric !== metric || cached.cutoffs !== cutoffs) {
      cached = { node: d, metric, cutoffs, content: buildTooltipContent(d, metric, cutoffs) };
    }
    setTooltip({ visible: true, x: e.clientX, y: e.clientY, ...cached.content });
  }

  return { tooltip, show, hide };
}
