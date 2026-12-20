import {
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  onMount,
} from "solid-js";
import type { HierarchyRectangularNode } from "d3";
import { zoomTransforms } from "../utils/zoom";
import { truncateTextToWidth } from "../../../utils/svgText";
import {
  TREEMAP_NA_HATCH,
  metricIsNA,
  treemapFillColor,
  treemapLabelColor,
  treemapRampPosition,
} from "../utils/colors";
import * as d3 from "d3";
import { artStyle, patternId, type ArtStyle, type PatternId } from "../utils/artStyles";
import { holdsFunctions, type ArtModel, type PatternLevel } from "../utils/artModel";
import {
  buildTileHitIndex,
  findTileAt,
  getVisibleTiles,
  type TreemapTile,
} from "../utils/hitTest";
import { nearestLinked } from "../../../utils/hoverLink";

export type ActivationModifiers = Pick<MouseEvent, "metaKey" | "ctrlKey" | "altKey">;

type TreemapCanvasProps = {
  nodes: () => HierarchyRectangularNode<any>[];
  width: () => number;
  height: () => number;
  minNodeSize: () => number;
  metricId: () => string;
  altPressed: () => boolean;
  isolateMode: () => boolean;
  /** A click (and the arrow keys): selects; with ⌘/Ctrl it acts, with Alt it hides the tile. */
  onPick: (node: TreemapTile, modifiers: ActivationModifiers) => void;
  /** A double-click or Enter: zoom into the tile, or open the code of one with nothing inside. */
  onAct: (node: TreemapTile) => void;
  /** The selected node's scan path: ringed on the map. */
  selectedPath?: () => string | null;
  onHover: (event: MouseEvent | null, node: TreemapTile | null) => void;
  /** Right-click on a tile (the browser menu is suppressed only over a tile). */
  onContextMenu?: (event: MouseEvent, node: TreemapTile) => void;
  /** Called after each paint, once the tiles are on the canvas. */
  onPaint?: () => void;
  /** A path hovered elsewhere (the explorer); its tile, or nearest drawn ancestor, is outlined. */
  linkedPath?: () => string | null;
  /** Fills, patterns and legend numbers for the art styles. */
  artModel?: () => ArtModel;
};

const FOLDER_STROKE = "#cbd5e1";
const LEAF_STROKE = "#ffffff";
const ACTIVE_STROKE = "#2563eb";
const HIT_KEYS = new Set(["ArrowDown", "ArrowLeft", "ArrowRight", "ArrowUp"]);
// Folder headers stay in the UI face; file and scope names are code, so mono.
const FOLDER_FONT = '"Inter Variable", Inter, ui-sans-serif, system-ui, sans-serif';
const CODE_FONT = '"IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, monospace';
const FALLBACK_FOLDER_LABEL = "#0f172a";

/** The design token for strong text, read once (canvas can't use CSS vars). */
function folderLabelColor(): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue("--plc-on-surface").trim();
  return value || FALLBACK_FOLDER_LABEL;
}

function tileKey(node: TreemapTile | null): string | null {
  if (!node) return null;
  if (typeof node.data?.path === "string" && node.data.path) return node.data.path;
  const segments: string[] = [];
  let current: TreemapTile | null = node;
  while (current) {
    segments.push(
      `${current.data?.type ?? "node"}:${current.data?.name ?? ""}:${current.data?.start_line ?? ""}:${current.data?.end_line ?? ""}`
    );
    current = current.parent as TreemapTile | null;
  }
  return segments.reverse().join("/");
}

/** Diagonal hatch over an N/A tile, clipped to it, so N/A never looks like a measured value. */
function drawNAHatch(context: CanvasRenderingContext2D, x: number, y: number, w: number, h: number) {
  context.save();
  context.beginPath();
  context.rect(x, y, w, h);
  context.clip();
  context.strokeStyle = TREEMAP_NA_HATCH;
  context.lineWidth = 1;
  context.beginPath();
  for (let d = -h; d < w; d += 5) {
    context.moveTo(x + d, y + h);
    context.lineTo(x + d + h, y);
  }
  context.stroke();
  context.restore();
}

function relativeDepth(node: TreemapTile): number {
  let current: TreemapTile | null = node;
  while (current) {
    if (current.data?.type === "file") return node.depth - current.depth;
    current = current.parent as TreemapTile | null;
  }
  return node.depth;
}

function labelStyle(node: TreemapTile) {
  const width = Math.max(0, node.x1 - node.x0);
  const height = Math.max(0, node.y1 - node.y0);
  const type = node.data?.type;
  const kind = type === "folder" ? "folder" : type === "file" ? "file" : "chunk";
  const minDim = Math.min(width, height);
  const fontSize = kind === "folder"
    ? Math.min(14, Math.max(9, minDim / 6))
    : kind === "file"
      ? Math.min(12, Math.max(8, minDim / 7))
      : Math.min(13, Math.max(8, minDim / 6));
  const roundedFontSize = Math.round(fontSize * 2) / 2;
  const weight = kind === "folder" ? "650" : kind === "file" ? "500" : "400";
  const x = kind === "chunk" ? 2 : 4;
  const y = kind === "chunk" ? 10 : 13;
  const maxWidth = width - x - 4;
  return {
    kind,
    x,
    y,
    maxWidth,
    fontSize: roundedFontSize,
    font: `${weight} ${roundedFontSize}px ${kind === "folder" ? FOLDER_FONT : CODE_FONT}`,
  };
}

/** Its file's depth when the tile is a function inside a file; -1 otherwise. */
function fileDepthOf(node: TreemapTile): number {
  if (node.data?.type === "folder" || node.data?.type === "file") return -1;
  let current = node.parent as TreemapTile | null;
  while (current) {
    if (current.data?.type === "file") return current.depth;
    current = current.parent as TreemapTile | null;
  }
  return -1;
}

/** The field a file's functions sit on: code outside any function. */
const CODE_FIELD = "#E6E2D8";

/** Ink for marks and text on a fill: white on dark fills, near-black on light ones. */
function inkFor(fill: string): string {
  const c = d3.rgb(fill);
  const lin = (v: number) => {
    const s = v / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  const luminance = 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  return luminance < 0.3 ? "#FFFFFF" : "#121212";
}

/** Pip side and gap for the "count" dots, capped to the tile. */
const PIP = 4;
const pipsWidth = (level: PatternLevel) => (level ? level * PIP + (level - 1) * 2 + 3 : 0);

/**
 * The second variable as dots, in the fill's ink. "dots" grows each dot,
 * "density" packs a fixed dot closer, and "pips" counts 1–3 squares in the
 * top-right corner.
 */
function drawPattern(
  context: CanvasRenderingContext2D,
  pattern: PatternId,
  level: PatternLevel,
  x: number,
  y: number,
  w: number,
  h: number,
  ink: string
) {
  if (!level || pattern === "none" || w < 6 || h < 6) return;
  context.save();
  context.fillStyle = ink;
  const grid = (step: number, side: number) => {
    // Center the grid in the tile so the margins match on both sides.
    const cols = Math.max(1, Math.floor((w - side) / step));
    const rows = Math.max(1, Math.floor((h - side) / step));
    const ox = x + Math.round((w - (cols - 1) * step - side) / 2);
    const oy = y + Math.round((h - (rows - 1) * step - side) / 2);
    for (let r = 0; r < rows; r++)
      for (let c = 0; c < cols; c++) context.fillRect(ox + c * step, oy + r * step, side, side);
  };
  if (pattern === "dots") grid(8, [0, 1.5, 2.5, 4][level]);
  else if (pattern === "density") grid([0, 11, 7, 4.5][level], 2);
  else if (pattern === "pips") {
    const top = y + 3;
    for (let i = 0; i < level; i++) {
      const left = x + w - 3 - (i + 1) * PIP - i * 2;
      if (left >= x + 2 && top + PIP <= y + h - 2) context.fillRect(left, top, PIP, PIP);
    }
  }
  context.restore();
}

/** Longest readable form of a file name in `max` px: the name, then its stem, cut with an ellipsis. */
function fitName(name: string, max: number, font: string): string {
  const stem = name.replace(/\.[^.]+$/, "");
  for (const candidate of [name, stem]) {
    const text = truncateTextToWidth(candidate, max, font);
    if (text === candidate) return text;
  }
  const cut = truncateTextToWidth(stem, max, font);
  return cut.replace(/…$|\.\.\.$/, "").length >= 2 ? cut : "";
}

const shown = (text: string) => text.replace(/…$|\.\.\.$/, "").length;

/**
 * A tile's name, across or up its side, at the largest size (11 down to 8px)
 * that shows the most of it. With `plate`, the text sits on a patch of the
 * fill so a pattern under it stays out of the way. Returns false when the
 * tile is too small for any readable label.
 */
function drawTileLabel(
  context: CanvasRenderingContext2D,
  name: string,
  x: number,
  y: number,
  w: number,
  h: number,
  fill: string,
  reserve: number,
  plate: boolean
): boolean {
  let best: { text: string; size: number; across: boolean } | null = null;
  for (const across of [true, false]) {
    const long = (across ? w : h) - 6 - reserve;
    const short = across ? h : w;
    for (const size of [11, 10, 9, 8]) {
      if (short < size + 3 || (size === 11 && (short < 26 || long < 64))) continue;
      const text = fitName(name, long, `600 ${size}px ${FOLDER_FONT}`);
      if (!text) continue;
      if (!best || shown(text) > shown(best.text) || (shown(text) === shown(best.text) && size > best.size))
        best = { text, size, across };
      if (text === name) break;
    }
  }
  if (!best) return false;
  const { text, size, across } = best;
  context.save();
  // The UI face: narrower than mono, so more of each name fits.
  context.font = `600 ${size}px ${FOLDER_FONT}`;
  context.textBaseline = "top";
  if (!across) {
    context.translate(x, y + h);
    context.rotate(-Math.PI / 2);
  } else context.translate(x, y);
  if (plate) {
    context.fillStyle = fill;
    context.fillRect(1, 1, context.measureText(text).width + 5, size + 4);
  }
  context.fillStyle = inkFor(fill);
  context.fillText(text, 3, 3);
  context.restore();
  return true;
}

/**
 * Paint one view in an art style: ground first (its gaps are the lines),
 * then folder bands and labels, then file planes with their patterns and
 * names. Every colored or patterned tile gets a name where one can fit.
 * Returns how many such tiles were too small to name.
 */
function paintArt(
  context: CanvasRenderingContext2D,
  nodes: TreemapTile[],
  style: ArtStyle,
  model: ArtModel,
  pattern: PatternId,
  metricId: string,
  hovered: TreemapTile | null,
  width: number,
  height: number
): number {
  context.fillStyle = style.ground;
  context.fillRect(0, 0, width, height);
  let unnamed = 0;
  const value = (node: TreemapTile) => {
    const v = Number(node.data?.metrics?.[metricId]);
    return metricIsNA(metricId, node.data?.metrics) || !Number.isFinite(v) ? "" : Math.round(v).toLocaleString();
  };

  for (const node of nodes) {
    const x = node.x0;
    const y = node.y0;
    const w = node.x1 - node.x0;
    const h = node.y1 - node.y0;
    const type = node.data?.type;
    // Inside one file: the file itself is the field (code outside any function),
    // and a function that holds others is a frame with its name in a band.
    const chunk = type !== "folder" && type !== "file";
    if (!style.chunkFill && node.depth === 0 && type === "file") {
      context.fillStyle = CODE_FIELD;
      context.fillRect(x, y, w, h);
      continue;
    }
    if (!style.chunkFill && chunk && holdsFunctions(node)) {
      const outer = style.outer(node);
      const band = style.band(node);
      // A hot frame shows its color in its name band; with no band, in its whole field.
      const fill = model.tiles.get(node)?.fill;
      const accent = fill && style.accents.includes(fill) ? fill : null;
      context.fillStyle = accent && !band ? accent : CODE_FIELD;
      context.fillRect(x, y, w, h);
      if (accent && band) {
        context.fillStyle = accent;
        context.fillRect(x + outer, y + outer, Math.max(0, w - 2 * outer), band);
      }
      if (accent && !band) unnamed += 1;
      context.strokeStyle = style.ground;
      context.lineWidth = 1;
      context.strokeRect(x + 0.5, y + 0.5, Math.max(0, w - 1), Math.max(0, h - 1));
      if (band > 0) {
        const v = value(node);
        context.save();
        context.beginPath();
        context.rect(x + outer, y + outer, Math.max(0, w - 2 * outer - 4), band);
        context.clip();
        context.textBaseline = "middle";
        context.fillStyle = inkFor(accent ?? CODE_FIELD);
        context.font = `650 10.5px ${FOLDER_FONT}`;
        const vw = v ? context.measureText(v).width + 8 : 0;
        context.fillText(truncateTextToWidth(String(node.data?.name ?? ""), w - 2 * outer - 12 - vw, context.font), x + outer + 4, y + outer + band / 2 + 0.5);
        if (v) {
          context.font = `500 10px ${CODE_FONT}`;
          context.textAlign = "right";
          context.fillText(v, x + w - outer - 5, y + outer + band / 2 + 0.5);
        }
        context.restore();
      }
      continue;
    }
    if (type === "folder") {
      if (node.depth === 0) continue;
      const outer = style.outer(node);
      const band = style.band(node);
      if (style.doubleLine && node.depth === 1) {
        context.fillStyle = style.folderFill ?? style.ground;
        context.fillRect(x, y, w, h);
        if (w >= 100 && h >= 100) {
          context.strokeStyle = style.doubleLine;
          context.lineWidth = 1;
          context.strokeRect(x + 2.5, y + 2.5, Math.max(0, w - 5), Math.max(0, h - 5));
        }
        context.fillStyle = style.ground;
        context.fillRect(x + outer, y + outer + band, Math.max(0, w - 2 * outer), Math.max(0, h - 2 * outer - band));
      } else if (style.folderFill && !style.doubleLine) {
        context.fillStyle = style.folderFill;
        context.fillRect(x, y, w, h);
      }
      if (band > 0) {
        const size = band >= 17 ? 10.5 : 10;
        const font = `650 ${size}px ${FOLDER_FONT}`;
        const name = String(node.data?.name ?? "");
        const label = style.folderCaps ? name.toUpperCase() : name;
        context.save();
        context.beginPath();
        context.rect(x + outer, y + outer, Math.max(0, w - 2 * outer - 4), band);
        context.clip();
        context.font = font;
        if (style.folderCaps) context.letterSpacing = "0.08em";
        context.fillStyle = style.folderText;
        context.textBaseline = "middle";
        context.fillText(label, x + outer + 4, y + outer + band / 2 + 0.5);
        context.restore();
      }
      continue;
    }

    const tile = model.tiles.get(node);
    let fill: string;
    let level: PatternLevel = 0;
    if (tile) {
      fill = tile.fill;
      level = tile.level;
    } else {
      const metrics = node.data?.metrics ?? {};
      const na = metricIsNA(metricId, metrics);
      const tone = { t: na ? 0 : treemapRampPosition(metricId, metrics), rank: 0, na };
      fill = type === "file" ? style.fileFill(tone) : style.chunkFill?.(tone) ?? style.fileFill(tone);
    }
    context.save();
    if (node === hovered) context.filter = "brightness(1.08) saturate(1.1)";
    context.fillStyle = fill;
    context.fillRect(x, y, w, h);
    context.restore();
    // Functions drawn on the code field need their own edge; files use the ground's gaps.
    if (tile && chunk) {
      context.strokeStyle = style.ground;
      context.lineWidth = 1;
      context.strokeRect(x + 0.5, y + 0.5, Math.max(0, w - 1), Math.max(0, h - 1));
    }
    const ink = inkFor(fill);
    drawPattern(context, pattern, level, x, y, w, h, ink);

    const accent = style.accents.includes(fill);
    const marked = level > 0 && pattern !== "none";
    const big = w >= style.fileLabelMin.w && h >= style.fileLabelMin.h;
    if (accent || marked || (tile && big)) {
      const reserve = pattern === "pips" && marked ? pipsWidth(level) : 0;
      const named = drawTileLabel(context, String(node.data?.name ?? ""), x, y, w, h, fill, reserve, marked && pattern !== "pips");
      if (!named && accent) unnamed += 1;
      // The color metric's value in the far corner, where the tile has room for both.
      const v = named && w >= 44 && h >= 30 ? value(node) : "";
      if (v) {
        context.save();
        context.font = `500 10px ${CODE_FONT}`;
        context.textAlign = "right";
        context.textBaseline = "alphabetic";
        context.fillStyle = ink;
        context.globalAlpha = 0.75;
        context.fillText(v, x + w - 5, y + h - 5);
        context.restore();
      }
    }
  }
  return unnamed;
}

export default function TreemapCanvas(props: TreemapCanvasProps) {
  let canvas: HTMLCanvasElement | undefined;
  let snapshot: HTMLCanvasElement | undefined;
  let paintedNodes: TreemapTile[] = [];
  let paintedWidth = 0;
  let paintedHeight = 0;
  let paintedMetric = "";
  let animations: Animation[] = [];
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const folderLabel = folderLabelColor();

  function finishMotion() {
    for (const animation of animations) animation.cancel();
    animations = [];
    if (snapshot) {
      snapshot.hidden = true;
      // Release the second pixel buffer between navigations.
      snapshot.width = snapshot.height = 0;
    }
  }
  const [hovered, setHovered] = createSignal<TreemapTile | null>(null);
  const [activeKey, setActiveKey] = createSignal<string | null>(null);

  const visibleNodes = createMemo(() => {
    const tiles = getVisibleTiles(props.nodes(), props.width(), props.height(), props.minNodeSize());
    // Styles that paint a file as one plane drop its functions, unless the view is that file.
    if (artStyle().id === "current" || artStyle().chunkFill) return tiles;
    return tiles.filter((node) => fileDepthOf(node) <= 0);
  });
  // Art styles paint every tile down to 1px, so a dense region reads as texture, not a hole.
  const paintNodes = createMemo(() => {
    const tiles = getVisibleTiles(props.nodes(), props.width(), props.height(), 1);
    return artStyle().chunkFill ? tiles : tiles.filter((node) => fileDepthOf(node) <= 0);
  });
  const hitIndex = createMemo(() =>
    buildTileHitIndex(visibleNodes(), props.width(), props.height())
  );
  const active = createMemo(
    () => visibleNodes().find((node) => tileKey(node) === activeKey()) ?? null
  );
  const activeName = () => String(active()?.data?.name ?? "No tile selected");
  // The selection, or the nearest drawn tile that holds it (a scope too small to draw).
  const selectedTile = createMemo(() =>
    nearestLinked(
      visibleNodes().filter((node) => node.depth > 0),
      props.selectedPath?.() ?? null,
      (node) => node.data?.path
    )
  );
  const linked = createMemo(() =>
    nearestLinked(
      visibleNodes().filter((node) => node.depth > 0),
      props.linkedPath?.() ?? null,
      (node) => node.data?.path
    )
  );

  function paint() {
    if (!canvas) return;
    const width = props.width();
    const height = props.height();
    // Modifier release must not cut an isolation zoom short.
    if (animations.length && paintedNodes === props.nodes() &&
        paintedWidth === width && paintedHeight === height &&
        paintedMetric === props.metricId()) return;
    finishMotion();
    const transforms = !reducedMotion.matches && width === paintedWidth && height === paintedHeight
      ? zoomTransforms(paintedNodes, props.nodes(), width, height)
      : null;
    if (transforms && snapshot) {
      snapshot.width = canvas.width;
      snapshot.height = canvas.height;
      snapshot.getContext("2d")?.drawImage(canvas, 0, 0);
      snapshot.hidden = false;
    }
    const dpr = window.devicePixelRatio || 1;
    const backingWidth = Math.round(width * dpr);
    const backingHeight = Math.round(height * dpr);
    if (canvas.width !== backingWidth) canvas.width = backingWidth;
    if (canvas.height !== backingHeight) canvas.height = backingHeight;

    const context = canvas.getContext("2d");
    if (!context) return;
    context.setTransform(dpr, 0, 0, dpr, 0, 0);
    context.clearRect(0, 0, width, height);
    const nodes = visibleNodes();
    const hoveredNode = hovered();
    const style = artStyle();
    const art = style.id !== "current";
    const model = props.artModel?.();
    if (art && model) {
      const unnamed = paintArt(context, paintNodes(), style, model, patternId(), props.metricId(), hoveredNode, width, height);
      canvas.dataset.unnamedTiles = String(unnamed);
    }

    for (const node of art ? [] : nodes) {
      const data = node.data;
      const isFolder = data?.type === "folder";
      const isHovered = hoveredNode === node;
      context.save();
      if (isHovered && !props.altPressed() && !props.isolateMode()) {
        context.filter = "brightness(1.1)";
      }
      context.fillStyle = isFolder
        ? "#ffffff"
        : treemapFillColor(props.metricId(), data?.metrics ?? {}, relativeDepth(node));
      context.fillRect(node.x0, node.y0, node.x1 - node.x0, node.y1 - node.y0);
      if (!isFolder && metricIsNA(props.metricId(), data?.metrics)) {
        drawNAHatch(context, node.x0, node.y0, node.x1 - node.x0, node.y1 - node.y0);
      }
      context.restore();

      context.lineWidth = isHovered
        ? props.altPressed() || props.isolateMode() ? 2 : 1.5
        : isFolder ? 1 : 0.5;
      context.strokeStyle = isHovered && props.altPressed()
        ? "#ef4444"
        : isHovered && props.isolateMode()
          ? "#ffffff"
          : isFolder ? FOLDER_STROKE : LEAF_STROKE;
      const halfPixel = context.lineWidth / 2;
      context.strokeRect(
        node.x0 + halfPixel,
        node.y0 + halfPixel,
        Math.max(0, node.x1 - node.x0 - context.lineWidth),
        Math.max(0, node.y1 - node.y0 - context.lineWidth)
      );

      const widthPx = node.x1 - node.x0;
      const heightPx = node.y1 - node.y0;
      const label = labelStyle(node);
      if (
        (label.kind === "folder" && widthPx > 30 && heightPx > 20) ||
        (label.kind === "file" && widthPx > 40 && heightPx > 15) ||
        (label.kind === "chunk" && widthPx > 50 && heightPx > 20)
      ) {
        const name = String(data?.name ?? "");
        const text = truncateTextToWidth(name, label.maxWidth, label.font);
        if (text) {
          context.font = label.font;
          context.textBaseline = "alphabetic";
          const textColor = label.kind === "folder"
            ? folderLabel
            : treemapLabelColor(props.metricId(), data?.metrics ?? {}, relativeDepth(node));
          context.fillStyle = textColor;
          context.fillText(text, node.x0 + label.x, node.y0 + label.y);
        }
      }
    }

    const activeNode = active();
    // The keyboard's place, when it is not the selection (arrow keys select as they move).
    if (activeNode && activeNode.depth > 0 && nodes.includes(activeNode) && activeNode !== selectedTile()) {
      context.lineWidth = 2.5;
      context.strokeStyle = art ? style.selection : ACTIVE_STROKE;
      context.strokeRect(
        activeNode.x0 + 1.25,
        activeNode.y0 + 1.25,
        Math.max(0, activeNode.x1 - activeNode.x0 - 2.5),
        Math.max(0, activeNode.y1 - activeNode.y0 - 2.5)
      );
    }
    const sel = selectedTile();
    if (sel) {
      // The selection: a solid accent frame, inset, with a white inner edge so it reads on any fill.
      const w = sel.x1 - sel.x0;
      const h = sel.y1 - sel.y0;
      context.lineWidth = 3;
      context.strokeStyle = art ? style.selection : ACTIVE_STROKE;
      context.strokeRect(sel.x0 + 1.5, sel.y0 + 1.5, Math.max(0, w - 3), Math.max(0, h - 3));
      if (w > 10 && h > 10) {
        context.lineWidth = 1;
        context.strokeStyle = "#ffffff";
        context.strokeRect(sel.x0 + 3.5, sel.y0 + 3.5, Math.max(0, w - 7), Math.max(0, h - 7));
      }
    }
    const linkedNode = linked();
    if (linkedNode && linkedNode !== sel) {
      // Accent ring with a white inner edge, so it reads on red, amber and blue fills alike.
      const w = linkedNode.x1 - linkedNode.x0;
      const h = linkedNode.y1 - linkedNode.y0;
      // Same weight as the keyboard-active ring.
      context.lineWidth = 2.5;
      context.strokeStyle = ACTIVE_STROKE;
      context.strokeRect(linkedNode.x0 + 1.25, linkedNode.y0 + 1.25, Math.max(0, w - 2.5), Math.max(0, h - 2.5));
      if (w > 8 && h > 8) {
        context.lineWidth = 1;
        context.strokeStyle = "#ffffff";
        context.strokeRect(linkedNode.x0 + 3, linkedNode.y0 + 3, Math.max(0, w - 6), Math.max(0, h - 6));
      }
    }
    paintedNodes = props.nodes();
    paintedWidth = width;
    paintedHeight = height;
    paintedMetric = props.metricId();
    props.onPaint?.();

    // Paint once per view. The compositor moves two images; no tile work runs per frame.
    if (transforms && snapshot) {
      const timing = { duration: 320, easing: "cubic-bezier(0.16, 1, 0.3, 1)" };
      const incoming = canvas.animate([
        { transform: transforms.incoming, opacity: 0.25 },
        { transform: "none", opacity: 1 },
      ], timing);
      const outgoing = snapshot.animate([
        { transform: "none", opacity: 1 },
        { transform: transforms.outgoing, opacity: 0 },
      ], timing);
      animations = [incoming, outgoing];
      incoming.onfinish = finishMotion;
    }
  }

  let drawFrame = 0;
  function schedulePaint() {
    if (drawFrame) cancelAnimationFrame(drawFrame);
    drawFrame = requestAnimationFrame(() => {
      drawFrame = 0;
      paint();
    });
  }

  function nodeAtEvent(event: Pick<MouseEvent, "clientX" | "clientY">): TreemapTile | null {
    if (!canvas) return null;
    const bounds = canvas.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    return findTileAt(hitIndex(), x, y, props.width());
  }

  function updateHover(event: PointerEvent) {
    if (animations.length) return;
    const node = nodeAtEvent(event);
    if (canvas) {
      canvas.style.cursor = !node
        ? "default"
        : props.altPressed()
          ? "not-allowed"
          : props.isolateMode()
            ? "zoom-in"
            : "pointer";
    }
    if (node === hovered()) {
      // Same tile: only the tooltip follows the pointer; no repaint.
      if (node) props.onHover(event, node);
      return;
    }
    setHovered(() => node);
    props.onHover(event, node);
    schedulePaint();
  }

  function handleKeyDown(event: KeyboardEvent) {
    finishMotion();
    if (HIT_KEYS.has(event.key)) {
      event.preventDefault();
      const selectable = visibleNodes().filter((node) => node.depth > 0);
      if (!selectable.length) return;
      const current = selectable.findIndex(
        (node) => tileKey(node) === activeKey()
      );
      const direction = event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 1;
      const next = current < 0
        ? 0
        : (current + direction + selectable.length) % selectable.length;
      setActiveKey(tileKey(selectable[next]));
      props.onPick(selectable[next], { metaKey: false, ctrlKey: false, altKey: false });
      schedulePaint();
      return;
    }

    if (event.key === "Enter" || event.key === " ") {
      const node = active() ?? selectedTile() ?? hovered();
      if (!node) return;
      event.preventDefault();
      props.onAct(node);
    }
  }

  createEffect(() => {
    visibleNodes();
    hitIndex();
    hovered();
    activeKey();
    active();
    linked();
    selectedTile();
    const currentHovered = hovered();
    if (currentHovered && !visibleNodes().includes(currentHovered)) {
      setHovered(null);
      props.onHover(null, null);
    }
    props.metricId();
    artStyle();
    patternId();
    props.artModel?.();
    props.altPressed();
    props.isolateMode();
    schedulePaint();
  });

  onMount(() => {
    // Canvas text doesn't wait for web fonts: load the label faces, then repaint.
    void Promise.all(
      ["650 12px " + FOLDER_FONT, "500 12px " + CODE_FONT, "400 12px " + CODE_FONT].map((font) =>
        document.fonts?.load(font)
      )
    )
      .then(() => schedulePaint())
      .catch(() => {});
    const onWindowResize = () => schedulePaint();
    reducedMotion.addEventListener("change", finishMotion);
    window.addEventListener("resize", onWindowResize);
    onCleanup(() => {
      window.removeEventListener("resize", onWindowResize);
      reducedMotion.removeEventListener("change", finishMotion);
    });
  });

  onCleanup(() => {
    if (drawFrame) cancelAnimationFrame(drawFrame);
    finishMotion();
    props.onHover(null, null);
  });

  return (
    <>
      <canvas
        ref={canvas}
        class="absolute inset-0 block h-full w-full outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--plc-border-focus)]"
        role="group"
        aria-label="Treemap. Click or use the arrow keys to select a tile; double-click or press Enter to zoom into it or open its code."
        aria-describedby="treemap-active-tile"
        tabIndex={0}
        style={{ "transform-origin": "0 0" }}
        onPointerMove={updateHover}
        onPointerLeave={(event) => {
          if (animations.length) return;
          setHovered(null);
          props.onHover(event, null);
          schedulePaint();
        }}
        onClick={(event) => {
          // Moving pixels do not match the final hit index. Settle before accepting another click.
          if (animations.length) {
            finishMotion();
            return;
          }
          const node = nodeAtEvent(event);
          if (!node) return;
          setActiveKey(tileKey(node));
          props.onPick(node, event);
        }}
        onDblClick={(event) => {
          if (event.altKey || event.metaKey || event.ctrlKey) return;
          finishMotion();
          const node = nodeAtEvent(event);
          if (node) props.onAct(node);
        }}
        onContextMenu={(event) => {
          if (!props.onContextMenu || animations.length) return;
          const node = nodeAtEvent(event);
          if (!node) return;
          event.preventDefault();
          props.onContextMenu(event, node);
        }}
        onKeyDown={handleKeyDown}
      >
        Treemap view
      </canvas>
      <canvas
        ref={snapshot}
        width={0}
        height={0}
        hidden
        aria-hidden="true"
        class="pointer-events-none absolute inset-0 h-full w-full"
        style={{ "transform-origin": "0 0" }}
      />
      <span id="treemap-active-tile" class="sr-only" aria-live="polite">
        {activeName()}
      </span>
    </>
  );
}
