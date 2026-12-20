import { formatAxisValue, type QuadrantAxis, type QuadrantId } from "./quadrants";

/**
 * Only both-high gets a hue: it is the one quadrant worth a look. One high
 * axis is ink, both low recedes to gray; the plot position says which axis.
 */
export const QUADRANT_COLORS: Record<QuadrantId, string> = {
  high_both: "#D63A2A",
  high_x: "#57534e",
  high_y: "#57534e",
  low_both: "#b8b2aa",
};

/** Where each quadrant sits on the plot (and in the summary grid): x grows right, y grows up. */
export const QUADRANT_GRID: QuadrantId[] = ["high_y", "high_both", "low_both", "high_x"];

/** "40 CCN", "1 commit", "0.16 cmt/LOC". */
export function withUnit(axis: QuadrantAxis, v: number): string {
  if (axis.id === "comment_ratio") return `${v.toFixed(2)} cmt/LOC`;
  return `${formatAxisValue(axis, v)} ${v === 1 ? axis.unit_one : axis.unit}`;
}
