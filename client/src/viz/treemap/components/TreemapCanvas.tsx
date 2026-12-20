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
import { artStyle, type ArtStyle } from "../utils/artStyles";
import { getContrastingTextColor } from "../../../utils/color";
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

let grainTile: HTMLCanvasElement | null = null;
/** A small tile of paper noise, made once and repeated over the surface. */
function grainPattern(context: CanvasRenderingContext2D): CanvasPattern | null {
  if (!grainTile) {
    grainTile = document.createElement("canvas");
    grainTile.width = grainTile.height = 160;
    const g = grainTile.getContext("2d");
    if (!g) return null;
    const image = g.createImageData(160, 160);
    for (let i = 0; i < image.data.length; i += 4) {
      const v = Math.random() < 0.5 ? 0 : 255;
      image.data[i] = image.data[i + 1] = image.data[i + 2] = v;
      // Full strength; a style's texture amount scales it with globalAlpha.
      image.data[i + 3] = Math.random() * 96;
    }
    g.putImageData(image, 0, 0);
  }
  return context.createPattern(grainTile, "repeat");
}

/**
 * Paint one view in an art style: ground first (its gaps are the lines),
 * then folder bands and labels, then file planes.
 */
function paintArt(
  context: CanvasRenderingContext2D,
  nodes: TreemapTile[],
  style: ArtStyle,
  metricId: string,
  hovered: TreemapTile | null,
  width: number,
  height: number
) {
  const grain = grainPattern(context);
  const texture = (amount: number, x: number, y: number, w: number, h: number) => {
    if (!grain || amount <= 0) return;
    context.save();
    context.globalAlpha = Math.min(1, amount);
    context.fillStyle = grain;
    context.fillRect(x, y, w, h);
    context.restore();
  };
  context.fillStyle = style.ground;
  context.fillRect(0, 0, width, height);
  if (style.groundTexture) texture(style.groundTexture.amount, 0, 0, width, height);

  // Churn rank by share of area, like color: big files churn most.
  const churned = nodes
    .filter((n) => n.data?.type === "file" && Number.isFinite(Number(n.data?.metrics?.churn_lines ?? NaN)))
    .sort((a, b) => Number(a.data.metrics.churn_lines) - Number(b.data.metrics.churn_lines));
  const areaOf = (n: TreemapTile) => (n.x1 - n.x0) * (n.y1 - n.y0);
  const churnTotal = churned.reduce((sum, n) => sum + areaOf(n), 0) || 1;
  const churn = new Map<TreemapTile, number>();
  churned.reduce((sum, n) => (churn.set(n, sum / churnTotal), sum + areaOf(n)), 0);

  // Rank each file by the share of drawn area that is calmer, so a style that
  // rations color rations area: hot files are usually the big ones.
  // The raw value breaks ties among files clamped at the ramp's ends.
  const ranked = nodes
    .filter((n) => n.data?.type === "file" && !metricIsNA(metricId, n.data?.metrics))
    .map((n) => ({
      node: n,
      t: treemapRampPosition(metricId, n.data?.metrics ?? {}),
      raw: Number(n.data?.metrics?.[metricId] ?? 0),
      area: (n.x1 - n.x0) * (n.y1 - n.y0),
    }))
    .sort((a, b) => a.t - b.t || a.raw - b.raw);
  const total = ranked.reduce((sum, r) => sum + r.area, 0) || 1;
  const rank = new Map<TreemapTile, number>();
  ranked.reduce((sum, r) => (rank.set(r.node, sum / total), sum + r.area), 0);

  for (const node of nodes) {
    const x = node.x0;
    const y = node.y0;
    const w = node.x1 - node.x0;
    const h = node.y1 - node.y0;
    const type = node.data?.type;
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

    const metrics = node.data?.metrics ?? {};
    const na = metricIsNA(metricId, metrics);
    const t = na ? 0 : treemapRampPosition(metricId, metrics);
    const tone = { t, rank: rank.get(node) ?? 0, na, churn: churn.get(node) ?? null };
    const fill = type === "file" ? style.fileFill(tone) : style.chunkFill?.(tone) ?? style.fileFill(tone);
    context.save();
    if (node === hovered) context.filter = "brightness(1.08) saturate(1.1)";
    context.fillStyle = fill;
    context.fillRect(x, y, w, h);
    context.restore();
    const grainAmount = style.texture?.(tone, fill)?.amount ?? 0;
    if (grainAmount > 0) texture(grainAmount, x, y, w, h);

    if (type === "file" && w >= style.fileLabelMin.w && h >= style.fileLabelMin.h) {
      const font = `500 10.5px ${CODE_FONT}`;
      const text = truncateTextToWidth(String(node.data?.name ?? ""), w - 12, font);
      if (text) {
        context.font = font;
        context.textBaseline = "alphabetic";
        context.fillStyle = getContrastingTextColor(fill, 0.72);
        context.fillText(text, x + 6, y + h - 7);
      }
    }
  }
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
    if (art) paintArt(context, paintNodes(), style, props.metricId(), hoveredNode, width, height);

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
