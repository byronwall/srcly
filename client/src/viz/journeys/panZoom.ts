import { createSignal, onCleanup, onMount } from "solid-js";

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

// Room around what a fit frames, in screen pixels: the legend and the Fit button sit in the corners.
const PAD = 56;

/**
 * Pan, zoom and click on a drawing's stage, shared by the surface graph and the state map. The wheel zooms around the
 * pointer and a drag pans; `onClick` gets only a press that did not drag. `bounds` is what Fit frames, clear of the
 * legend's strip at the bottom.
 */
export function createPanZoom(opts: { stage: () => HTMLElement; bounds: () => Box | null; onClick: (target: Element) => void; onDragStart?: () => void }) {
  const [cam, setCam] = createSignal({ x: 0, y: 0, k: 1 });
  const [dragging, setDragging] = createSignal(false);
  const fit = () => {
    const el = opts.stage();
    const b = el && opts.bounds();
    if (!b) return;
    const w = el.clientWidth;
    const h = el.clientHeight;
    const k = Math.min(1.15, (w - PAD * 2) / b.width, (h - PAD * 2 - 24) / b.height);
    setCam({ k, x: (w - b.width * k) / 2 - b.x * k, y: (h - 24 - b.height * k) / 2 - b.y * k });
  };
  onMount(() => {
    const ro = new ResizeObserver(() => fit());
    ro.observe(opts.stage());
    onCleanup(() => ro.disconnect());
  });

  let drag: { x: number; y: number; cx: number; cy: number; moved: boolean } | null = null;
  const onWheel = (e: WheelEvent) => {
    e.preventDefault();
    const r = opts.stage().getBoundingClientRect();
    const px = e.clientX - r.left;
    const py = e.clientY - r.top;
    const c = cam();
    const k = Math.max(0.2, Math.min(3, c.k * Math.exp(-e.deltaY * 0.0015)));
    setCam({ k, x: px - ((px - c.x) * k) / c.k, y: py - ((py - c.y) * k) / c.k });
  };
  const onPointerDown = (e: PointerEvent) => {
    if (e.button !== 0) return;
    drag = { x: e.clientX, y: e.clientY, cx: cam().x, cy: cam().y, moved: false };
  };
  const onPointerMove = (e: PointerEvent) => {
    if (!drag) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    if (!drag.moved) {
      drag.moved = true;
      setDragging(true);
      opts.onDragStart?.();
      opts.stage().setPointerCapture(e.pointerId);
    }
    setCam({ ...cam(), x: drag.cx + dx, y: drag.cy + dy });
  };
  const onPointerUp = (e: PointerEvent) => {
    const was = drag;
    drag = null;
    setDragging(false);
    if (!was?.moved) opts.onClick(e.target as Element);
  };
  return { cam, dragging, fit, handlers: { onWheel, onPointerDown, onPointerMove, onPointerUp } };
}
