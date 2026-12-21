import { formatMetricValue, metricDef, metricDefs, naReasonFor, type MetricDef, type MetricId } from "./metricsStore";
import { nodeSignal, type Cutoffs } from "../viz/signal/cutoffs";
import { signalFill } from "../viz/signal/context";

export type ExplorerColumnNode = {
  path: string;
  type: string;
  metrics?: Record<string, unknown>;
};

/** `finding_rule` is the Findings view's picked rule, counted per file and folder (`findingRuleColumn`). */
export type ExplorerSortField = "name" | "file_count" | "gitignored" | "finding_rule" | MetricId;

export type ExplorerColumn = {
  id: Exclude<ExplorerSortField, "name">;
  header: string;
  title: string;
  /** Fixed width in px, so columns never shift as values change. */
  width: number;
  value: (node: ExplorerColumnNode) => string;
  /** The metric behind the column, when it comes from the metric registry. */
  metric?: MetricDef;
};

const numberAt = (node: ExplorerColumnNode, key: string) => {
  const value = node.metrics?.[key];
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
};

/** Shown for N/A: the metric doesn't apply here, or the file was skipped or failed. */
export const NA_TEXT = "–";

/**
 * Text for a metric cell: the value, "0" for a measured zero, and `NA_TEXT`
 * when the server reports the metric as N/A (null). The row renders 0 and
 * N/A faint, so real values stand out without hiding which is which.
 */
export function metricCellText(def: MetricDef, node: ExplorerColumnNode): string {
  const value = numberAt(node, def.id);
  if (value === undefined) return NA_TEXT;
  return `${formatMetricValue(def.id, value)}${partialReasonFor(node, def.id) ? "*" : ""}`;
}

/** Why a count is only a lower bound here (a checker failed or could not read a file), else null. */
export function partialReasonFor(node: ExplorerColumnNode, metricId: string): string | null {
  const reasons = node.metrics?.partial_reasons as Record<string, string> | null | undefined;
  return reasons?.[metricId] ?? null;
}

/** True when a cell shows nothing worth reading: N/A or a measured zero. */
export function metricCellIsFaint(def: MetricDef, node: ExplorerColumnNode): boolean {
  const value = numberAt(node, def.id);
  return value === undefined || value === 0;
}

/** Hover text for a cell: the N/A reason, or the function or component behind a max. */
export function metricCellTitle(def: MetricDef, node: ExplorerColumnNode): string {
  const value = numberAt(node, def.id);
  if (value === undefined) {
    const reason = naReasonFor(node.metrics as Parameters<typeof naReasonFor>[0], def.id);
    return `${def.label}: N/A${reason ? ` (${reason})` : ""}`;
  }
  const partial = partialReasonFor(node, def.id);
  if (partial) return `${def.label}: at least ${formatMetricValue(def.id, value)} (${partial})`;
  const witness = witnessOf(node, def.id);
  const text = `${def.label}: ${metricCellText(def, node)}`;
  return witness ? `${text} in ${witness.name}${witness.start_line > 0 ? ` (line ${witness.start_line})` : ""}; click to open it` : text;
}

export type CellWitness = { path: string; name: string; start_line: number; end_line: number };

/**
 * The function or component behind a file's or folder's max (complexity, or a
 * component metric); null for other metrics, scopes and N/A.
 */
export function witnessOf(node: ExplorerColumnNode, metricId: string = "complexity"): CellWitness | null {
  if (node.type !== "file" && node.type !== "folder") return null;
  if (!metricDef(metricId)?.witness) return null;
  const w = (
    metricId === "complexity"
      ? node.metrics?.complexity_witness
      : (node.metrics?.witnesses as Record<string, unknown> | null | undefined)?.[metricId]
  ) as CellWitness | null | undefined;
  return w && typeof w.path === "string" ? w : null;
}

/**
 * The chip for a cell: red or yellow when the scope's cutoffs flag the node
 * (a folder when it holds a flagged file), else undefined. Only the color
 * metric's column carries one.
 */
export function metricCellColor(def: MetricDef, node: ExplorerColumnNode, cutoffs: Cutoffs): string | undefined {
  if (def.id !== cutoffs.metricId || metricCellIsFaint(def, node)) return undefined;
  return signalFill(nodeSignal(cutoffs, node));
}

const metricColumn = (def: MetricDef): ExplorerColumn => ({
  id: def.id,
  header: def.short_label,
  title: def.label,
  // Line and byte totals run to five digits.
  width: def.unit === "lines" || def.unit === "bytes" ? 60 : 46,
  value: (node) => metricCellText(def, node),
  metric: def,
});

const FOLDER_COLUMNS: ExplorerColumn[] = [
  {
    id: "gitignored",
    header: "Ign",
    title: "Gitignored files",
    width: 40,
    value: (node) => String(numberAt(node, "gitignored_count") || ""),
  },
  {
    id: "file_count",
    header: "Files",
    title: "File count",
    width: 46,
    value: (node) => (node.type === "folder" ? (numberAt(node, "file_count") ?? 0).toLocaleString("en-US") : ""),
  },
];

let columnsFor: { defs: MetricDef[]; columns: ExplorerColumn[] } | null = null;

/** Every column the picker offers, in display order (left to right): folder counts, then the catalog. */
export function explorerColumns(): ExplorerColumn[] {
  const defs = metricDefs();
  if (columnsFor?.defs !== defs) columnsFor = { defs, columns: [...FOLDER_COLUMNS, ...defs.map(metricColumn)] };
  return columnsFor.columns;
}

export function explorerColumn(id: ExplorerColumn["id"]): ExplorerColumn | undefined {
  return explorerColumns().find((column) => column.id === id);
}

/**
 * The visible columns: the picked ones, then the treemap's color metric last
 * (next to the treemap), whether or not it was picked.
 */
export function visibleExplorerColumns(picked: readonly string[], colorMetric: MetricId) {
  const columns = explorerColumns().filter((column) => column.id !== colorMetric && picked.includes(column.id));
  const color = explorerColumn(colorMetric);
  // The color column's chip sits in the cell's left edge; give it room so it never covers a digit.
  return color ? [...columns, { ...color, width: color.width + CHIP_ROOM }] : columns;
}

const CHIP_ROOM = 14;

/**
 * The column for a rule picked in the Findings view: how many of its findings each file and folder holds, a
 * finding once per folder, as the view counts them. `count` is undefined until the counts arrive, and null
 * where no checker covered the node (shown as N/A, never 0).
 */
/** The picked rule's cell at a node: a count, null where N/A, and why a count is only partial. */
export type FindingCell = { n: number | null; partial: string | null };

export function findingRuleColumn(label: string, cell: (node: ExplorerColumnNode) => FindingCell | undefined): ExplorerColumn {
  return {
    id: "finding_rule",
    header: label,
    title: `${label} findings here, each counted once per folder. – : the rule did not run here. * : it ran on part of the files.`,
    width: 46,
    value: (node) => {
      const c = cell(node);
      return c === undefined ? "" : c.n === null ? NA_TEXT : `${c.n.toLocaleString("en-US")}${c.partial ? "*" : ""}`;
    },
  };
}

/** Sort value for a row under a column (or the name); null (N/A) sorts last either way. */
export function explorerSortValue(
  node: ExplorerColumnNode & { name: string },
  field: ExplorerSortField
): string | number | null {
  if (field === "name") return node.name.toLowerCase();
  if (field === "gitignored") return numberAt(node, "gitignored_count") ?? 0;
  if (field === "file_count") return numberAt(node, "file_count") ?? 0;
  return numberAt(node, field) ?? null;
}
