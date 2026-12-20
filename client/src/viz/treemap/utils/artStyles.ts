import { createSignal } from "solid-js";
import type { HierarchyRectangularNode } from "d3";

/**
 * Trial looks for the treemap's main surface, after De Stijl painting.
 *
 * Each style paints the canvas ground first and lets the layout's padding
 * show through as the structural lines, so a boundary between two top-level
 * folders is thicker than one between two files: the hierarchy draws the
 * line weights. "current" is the shipped heat map, unchanged.
 */
export type ArtStyleId = "current" | "classic" | "moss" | "boogie" | "print";

type Node = HierarchyRectangularNode<any>;

/** What a file (or function) tile is, for picking its fill. */
export type TileTone = {
  /** Where the color metric sits on the attention ramp: 0 fine … 1 needs attention. */
  t: number;
  /** Share of the drawn files' area that is calmer than this one: 0 calmest … 1 hottest. */
  rank: number;
  na: boolean;
};

export type ArtStyle = {
  id: ArtStyleId;
  label: string;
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
  fileFill: (tone: TileTone) => string;
  /** Function tiles: null hides them, so a file is one flat plane. */
  chunkFill: ((tone: TileTone) => string) | null;
  /** Fills by the scope's shared signal; a style with these ignores `fileFill`'s own ranking. */
  signalFill?: { red: string; yellow: string; calm: string; na: string };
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

/**
 * Rank rations color to a view's hottest share, and the floor keeps it
 * honest: red needs the metric at its catalog midpoint (t 0.5), yellow
 * part way there, so a clean file's "worst" function stays white.
 */
const RED_FLOOR = 0.5;
const YELLOW_FLOOR = 0.3;

/** Children's mean side in px: small means a dense region, which gets thinner lines. */
const childSide = (node: Node) =>
  Math.sqrt(((node.x1 - node.x0) * (node.y1 - node.y0)) / Math.max(1, node.children?.length ?? 1));

/** A gap that thins to 1px where the tiles are small, so dense regions stay light. */
const gap = (node: Node, weight: number) => (childSide(node) < 26 ? 1 : childSide(node) < 48 ? Math.min(weight, 2) : weight);

// Screen readings of the De Stijl pigments.
const RED = "#D63A2A";
const BLUE = "#1E4FA8";
const YELLOW = "#F4CB2C";
const WHITE = "#FBFAF6";
const BONE = "#EFECE4";
const GRAY = "#D6D3CB";
const INK = "#121212";

const CURRENT: ArtStyle = {
  id: "current",
  label: "Current heat map",
  ground: "#ffffff",
  inner: () => 1,
  outer: () => 3,
  band: () => 20,
  folderFill: "#ffffff",
  folderText: "",
  folderCaps: false,
  fileFill: () => "",
  chunkFill: () => "",
  accents: [],
  fileLabelMin: { w: 40, h: 15 },
  selection: "#2563eb",
};

/**
 * Classic: thick black lines weighted by depth, black folder bands with the
 * name reversed out, white planes, and the primaries rationed by rank: the
 * hottest 7% of area red, the next 9% yellow. Blue is kept for the selection.
 */
const CLASSIC: ArtStyle = {
  id: "classic",
  label: "De Stijl classic",
  ground: INK,
  inner: (node) => gap(node, node.depth === 0 ? 7 : node.depth === 1 ? 5 : node.depth === 2 ? 3 : 2),
  outer: (node) => (node.depth === 0 ? 0 : 1),
  band: (node) => chunkBand(node) || ((roomForLabel(node, 80, 60) && node.depth <= 2 ? 16 : 0)),
  folderFill: null,
  folderText: "#F5F3EC",
  folderCaps: true,
  fileFill: ({ t, rank, na }) => {
    if (na) return GRAY;
    if (rank >= 0.93 && t >= RED_FLOOR) return RED;
    if (rank >= 0.84 && t >= YELLOW_FLOOR) return YELLOW;
    return rank >= 0.6 ? BONE : WHITE;
  },
  chunkFill: null,
  accents: [RED, YELLOW],
  fileLabelMin: { w: 90, h: 34 },
  selection: BLUE,
};

/**
 * Marlow Moss: warm white field, hairline black rules, a double line inside
 * each top-level folder, and color only for the hottest few files by rank.
 */
const MOSS: ArtStyle = {
  id: "moss",
  label: "Marlow Moss minimal",
  ground: INK,
  inner: (node) => (node.depth === 0 ? 3 : 1),
  outer: (node) => (node.depth === 0 ? 0 : node.depth === 1 ? 6 : 0),
  band: (node) => chunkBand(node) || ((roomForLabel(node, 70, 50) && node.depth === 1 ? 16 : 0)),
  folderFill: "#F7F5EF",
  folderText: INK,
  folderCaps: true,
  fileFill: ({ t, rank, na }) => {
    if (na) return "#ECE9E1";
    if (rank >= 0.97 && t >= RED_FLOOR) return RED;
    if (rank >= 0.92 && t >= YELLOW_FLOOR) return YELLOW;
    return "#F7F5EF";
  },
  signalFill: { red: RED, yellow: YELLOW, calm: "#F7F5EF", na: "#ECE9E1" },
  chunkFill: null,
  accents: [RED, YELLOW],
  // Any tile with room for a 10px name gets one, so a zoomed view reads as text.
  fileLabelMin: { w: 36, h: 18 },
  selection: BLUE,
  doubleLine: INK,
};

/**
 * Broadway Boogie Woogie: yellow streets, cream files, and each function that
 * needs a look as a small block (gray, then blue, then red), so hot code reads
 * as traffic. Calm functions stay cream.
 */
const BOOGIE: ArtStyle = {
  id: "boogie",
  label: "Broadway Boogie Woogie",
  ground: "#EFC81E",
  inner: (node) => (kind(node) === "file" ? 1 : gap(node, node.depth === 0 ? 6 : node.depth === 1 ? 4 : 2)),
  outer: (node) => (kind(node) === "file" ? 2 : 0),
  band: (node) => chunkBand(node) || ((roomForLabel(node, 90, 70) && node.depth <= 2 ? 15 : 0)),
  folderFill: null,
  folderText: "#2A2520",
  folderCaps: true,
  fileFill: ({ na }) => (na ? "#ECE7DA" : "#F6F3EA"),
  chunkFill: ({ t, na }) => {
    if (na || t < 0.45) return "#F6F3EA";
    if (t >= 0.85) return "#C9372A";
    if (t >= 0.65) return "#2B4FA0";
    return "#C8C3B8";
  },
  accents: ["#C9372A", "#2B4FA0"],
  fileLabelMin: { w: Infinity, h: Infinity },
  selection: INK,
};

/**
 * Printed modernism: charcoal lines on paper, muted pigments, and
 * the ramp kept as five steps (two grays for the calm middle, after Glarner),
 * so the map stays as readable as today's. N/A is an ultramarine plane.
 */
const PRINT: ArtStyle = {
  id: "print",
  label: "Printed modernism",
  ground: "#24211E",
  inner: (node) => gap(node, node.depth === 0 ? 5 : node.depth === 1 ? 3 : 2),
  outer: (node) => (node.depth === 0 ? 0 : 1),
  band: (node) => chunkBand(node) || ((roomForLabel(node, 80, 60) && node.depth <= 3 ? 16 : 0)),
  folderFill: null,
  folderText: "#EDE6D6",
  folderCaps: true,
  fileFill: ({ t, na }) => {
    if (na) return "#30508A";
    if (t >= 0.85) return "#BF4330";
    if (t >= 0.65) return "#DFA93A";
    if (t >= 0.45) return "#CFC7B5";
    if (t >= 0.2) return "#E3DCCB";
    return "#EFE9DB";
  },
  chunkFill: null,
  accents: ["#BF4330", "#DFA93A", "#30508A"],
  fileLabelMin: { w: 90, h: 34 },
  selection: "#30508A",
};

export const ART_STYLES: ArtStyle[] = [CURRENT, CLASSIC, MOSS, BOOGIE, PRINT];

/** A setting read from the URL (for links and screenshots), then local storage. */
function setting<T extends string>(param: string, ids: readonly T[], fallback: T) {
  const key = `srcly.treemapArt.${param}`;
  const raw = new URLSearchParams(window.location.search).get(param) ?? window.localStorage.getItem(key);
  const [get, set] = createSignal<T>(ids.includes(raw as T) ? (raw as T) : fallback);
  return [get, (id: T) => (window.localStorage.setItem(key, id), set(() => id))] as const;
}

const STYLE_IDS = ["current", "classic", "moss", "boogie", "print"] as const;
export const [artStyleId, setArtStyleId] = setting<ArtStyleId>("art", STYLE_IDS, "moss");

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

export const artStyle = () => ART_STYLES.find((s) => s.id === artStyleId()) ?? CURRENT;
