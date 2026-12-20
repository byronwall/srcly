import * as d3 from "d3";
import { metricDef } from "../../../utils/metricsStore";

export type MetricId = string;
export type Metrics = Record<string, any>;

/**
 * Fill for a tile whose color metric is N/A (doesn't apply, skipped or
 * failed). Neutral, and drawn hatched in legends, so it
 * never reads as "fine" the way a measured 0 does.
 */
export const TREEMAP_NA_COLOR = "#f4f4f5";
export const TREEMAP_NA_HATCH = "rgba(113, 113, 122, 0.35)";
/** CSS hatch matching the canvas one, for legends and swatches. */
export const TREEMAP_NA_BACKGROUND = `repeating-linear-gradient(135deg, ${TREEMAP_NA_HATCH} 0 1px, ${TREEMAP_NA_COLOR} 1px 4px)`;

/** True when the node has no value for the metric (N/A), as opposed to a measured 0. */
export function metricIsNA(metricId: MetricId, metrics: Metrics | undefined): boolean {
  const value = metrics?.[metricId];
  return value === null || value === undefined;
}

/** The catalog's [fine, midpoint, needs attention] stops; complexity's for unknown ids. */
const domainOf = (metricId: MetricId): [number, number, number] => metricDef(metricId)?.color_domain ?? [0, 10, 50];

/**
 * Folder totals for sums like LOC and bytes would outgrow any file scale, so
 * those (`color_per_file` in the catalog) color a folder by its average per
 * file instead: "how big are files here".
 */
function scaleValue(metricId: MetricId, metrics: Metrics): number {
  const value = Number(metrics?.[metricId] ?? 0);
  const fileCount = Number(metrics?.file_count ?? 0);
  return metricDef(metricId)?.color_per_file && fileCount > 1 ? value / fileCount : value;
}

const rampPosition = (domain: [number, number, number]) =>
  d3.scaleLinear().domain(domain).range([0, 0.5, 1]).clamp(true);

/**
 * Where a value sits on the catalog's attention scale (0 fine … 1 needs
 * attention): the floor the shared cutoffs need before a unit can be colored.
 */
export function treemapRampPosition(metricId: MetricId, metrics: Metrics): number {
  const value = scaleValue(metricId, metrics);
  return rampPosition(domainOf(metricId))(Number.isFinite(value) && value > 0 ? value : 0);
}
