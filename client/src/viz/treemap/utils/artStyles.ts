import { createSignal } from "solid-js";
import type { HierarchyRectangularNode } from "d3";

/**
 * The treemap's look (after Marlow Moss): paint the canvas ground first and let
 * the layout's padding show through as the structural lines, so a boundary
 * between two top-level folders is thicker than one between two files: the
 * hierarchy draws the line weights. Color comes from the shared cutoffs.
 */
type Node = HierarchyRectangularNode<any>;

export type ArtStyle = {
  /** Canvas ground; the gaps between tiles show it, so it is the line color. */
  ground: string;
  /** Gap between sibling tiles (paddingInner of the parent). */
  inner: (node: Node) => number;
  /** Gap between a container's edge and its children. */
  outer: (node: Node) => number;
  /** Band above a folder's children that holds its label; 0 for none. */
  band: (node: Node) => number;
  /** Folder fill; null leaves the ground showing. */
  folderFill: string | null;
  folderText: string;
  /** Uppercase, letter-spaced folder labels. */
  folderCaps: boolean;
  /** Fills by the scope's shared signal. */
  signalFill: { red: string; yellow: string; calm: string; na: string };
  /** Fills that are color, not ground: every tile in one gets its name where it fits. */
  accents: string[];
  /** Smallest uncolored tile, in px, that gets a file name. Infinity for none. */
  fileLabelMin: { w: number; h: number };
  selection: string;
  /** Extra line drawn inside top-level folders (Marlow Moss's double line). */
  doubleLine?: string;
};

const kind = (node: Node) => {
  const type = node.data?.type;
  return type === "folder" ? "folder" : type === "file" ? "file" : "chunk";
};

/**
 * A folder (not the root) wide and tall enough to carry its name in a band.
 */
const roomForLabel = (node: Node, minW: number, minH: number) =>
  kind(node) === "folder" && node.depth > 0 && node.x1 - node.x0 >= minW && node.y1 - node.y0 >= minH;

/**
 * A function that holds others gets a name band at any depth where it has
 * room, so a zoomed-in file reads as named frames, not empty boxes.
 */
const chunkBand = (node: Node) =>
  kind(node) === "chunk" && node.depth > 0 && node.x1 - node.x0 >= 48 && node.y1 - node.y0 >= 34 ? 16 : 0;

// Screen readings of the De Stijl pigments.
const RED = "#D63A2A";
const BLUE = "#1E4FA8";
const YELLOW = "#F4CB2C";
const INK = "#121212";

/**
 * Marlow Moss: warm white field, hairline black rules, a double line inside
 * each top-level folder, and color only on a flagged unit.
 */
export const ART: ArtStyle = {
  ground: INK,
  inner: (node) => (node.depth === 0 ? 3 : 1),
  outer: (node) => (node.depth === 0 ? 0 : node.depth === 1 ? 6 : 0),
  band: (node) => chunkBand(node) || ((roomForLabel(node, 70, 50) && node.depth === 1 ? 16 : 0)),
  folderFill: "#F7F5EF",
  folderText: INK,
  folderCaps: true,
  signalFill: { red: RED, yellow: YELLOW, calm: "#F7F5EF", na: "#ECE9E1" },
  accents: [RED, YELLOW],
  // Any tile with room for a 10px name gets one, so a zoomed view reads as text.
  fileLabelMin: { w: 36, h: 18 },
  selection: BLUE,
  doubleLine: INK,
};

/** A setting read from the URL (for links and screenshots), then local storage. */
function setting<T extends string>(param: string, ids: readonly T[], fallback: T) {
  const key = `srcly.treemapArt.${param}`;
  const raw = new URLSearchParams(window.location.search).get(param) ?? window.localStorage.getItem(key);
  const [get, set] = createSignal<T>(ids.includes(raw as T) ? (raw as T) : fallback);
  return [get, (id: T) => (window.localStorage.setItem(key, id), set(() => id))] as const;
}

/**
 * A pattern drawn over a file to show a second variable, so color keeps the
 * color metric and the pattern says something orthogonal to it. Crisp marks
 * only: no blur, no noise.
 */
export type PatternId = "none" | "dots" | "density" | "pips";
export const PATTERNS: { id: PatternId; label: string }[] = [
  { id: "none", label: "No pattern" },
  { id: "dots", label: "Dots: size" },
  { id: "density", label: "Dots: density" },
  { id: "pips", label: "Dots: count" },
];
export const [patternId, setPatternId] = setting<PatternId>(
  "pat",
  PATTERNS.map((p) => p.id),
  "pips"
);

/** What the pattern shows: a metric ranked by area, or a kind of file. */
export type PatternVar = { id: string; label: string; metric?: string; unit?: string; kind?: "test" };
export const PATTERN_VARS: PatternVar[] = [
  { id: "churn", label: "Churn", metric: "churn_lines", unit: "lines changed" },
  { id: "commits", label: "Commits", metric: "commit_count", unit: "commits" },
  { id: "findings", label: "Findings", metric: "finding_count", unit: "findings" },
  { id: "todos", label: "TODOs", metric: "todo_count", unit: "TODOs" },
  { id: "tests", label: "Test files", kind: "test" },
];
export const [patternVarId, setPatternVarId] = setting<string>(
  "by",
  PATTERN_VARS.map((v) => v.id),
  "churn"
);
export const patternVar = () => PATTERN_VARS.find((v) => v.id === patternVarId()) ?? PATTERN_VARS[0];
