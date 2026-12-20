// How a chunk is drawn under a lens. The fill comes from a value; the state
// says why there is no value, or what happened to the chunk. A missing value
// is never drawn as 0.

import { TREEMAP_NA_BACKGROUND } from "../viz/treemap/utils/colors";
import { buildCutoffs, signalOf, type Cutoffs } from "../viz/signal/cutoffs";
import { signalFill } from "../viz/signal/context";
import type { LensChunk } from "./types";
import type { ColorMode } from "./urlState";

export interface Lens {
  metric: string;
  color: ColorMode;
}

export type TileState =
  | "value" // a modified chunk with a value on the lens's scale
  | "added"
  | "deleted"
  | "moved"
  | "reverted"
  | "not-measured";

export interface TileLook {
  state: TileState;
  /** A CSS background. */
  fill: string;
  /** The number behind the fill; null when the state has none. */
  value: number | null;
}

/** Marks an added chunk: its fill is its value, so "new" is the outline. */
export const ADDED_OUTLINE = "1.5px solid #2f9e5b";
export const DELETED_FILL = "repeating-linear-gradient(135deg, rgba(190, 60, 60, 0.42) 0 1px, #fbecec 1px 5px)";
/** Dots on white: work that came and went. It must not read as an empty part of the map. */
export const REVERTED_FILL = "radial-gradient(rgba(100, 116, 139, 0.34) 0.8px, transparent 1.1px) 0 0 / 6px 6px, #fbfcfd";
export const NOT_MEASURED_FILL = TREEMAP_NA_BACKGROUND;
/** A measured tile with nothing worth a look: the calm field, its value as text. */
export const CALM_FILL = "#F7F5EF";

/** A chunk's state and the number the lens reads from it (the value now, or its change). */
function lensValue(chunk: LensChunk, lens: Lens): { state: TileState; value: number | null } {
  if (chunk.status === "deleted") return { state: "deleted", value: null };
  if (chunk.status === "reverted") return { state: "reverted", value: null };
  const pair = chunk.measured ? chunk.metrics[lens.metric] : undefined;
  if (!pair || pair.after === null) return { state: "not-measured", value: null };
  const state: TileState = chunk.status === "added" ? "added" : chunk.status === "moved" ? "moved" : "value";
  if (lens.color === "now") return { state, value: pair.after };
  // New code adds all of its value: a delta lens reads it as a rise from nothing, so a hard new function can flag.
  if (chunk.status === "added") return { state, value: pair.after };
  // A chunk that exists at base without a base value has no delta to read.
  if (pair.before === null) return { state: "not-measured", value: null };
  return { state, value: pair.after - pair.before };
}

/**
 * The selection's cutoffs, by the same rule as the treemap: each measured
 * chunk is one vote, ranked by the lens's number. In a delta lens only the
 * largest rises can pass the rank and the floor, so a fall is never colored;
 * its size stays in the tile's text.
 */
export function lensCutoffs(chunks: LensChunk[], lens: Lens): Cutoffs {
  const children = chunks.flatMap((chunk) => {
    const { value } = lensValue(chunk, lens);
    return value === null ? [] : [{ type: "function", name: chunk.id, metrics: { [lens.metric]: value } }];
  });
  return buildCutoffs({ type: "file", children }, lens.metric);
}

export function tileLook(chunk: LensChunk, lens: Lens, cutoffs?: Cutoffs): TileLook {
  const { state, value } = lensValue(chunk, lens);
  if (state === "deleted") return { state, fill: DELETED_FILL, value };
  if (state === "reverted") return { state, fill: REVERTED_FILL, value };
  if (state === "not-measured") return { state, fill: NOT_MEASURED_FILL, value };
  const signal = cutoffs && cutoffs.metricId === lens.metric ? signalOf(cutoffs, { [lens.metric]: value }) : null;
  return { state, fill: signalFill(signal) ?? CALM_FILL, value };
}

export const STATE_LABEL: Record<Exclude<TileState, "value">, string> = {
  added: "Added",
  deleted: "Deleted",
  moved: "Moved",
  reverted: "Reverted",
  "not-measured": "Not measured",
};

/** The mark in a tile's corner. */
export const STATE_GLYPH: Record<TileState, string> = {
  value: "",
  added: "+",
  deleted: "−",
  moved: "→",
  reverted: "↺",
  "not-measured": "",
};
